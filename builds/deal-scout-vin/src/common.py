"""Shared stdlib-only HTTP, provenance, and normalization utilities."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional

USER_AGENT = "PineappleIntelligence/1.0 (read-only public-data collector; contact: owner-local)"

PROVENANCE_VERIFIED = "VERIFIED"
PROVENANCE_REPORTED = "REPORTED"
PROVENANCE_UNKNOWN = "UNKNOWN"

NULL_SENTINELS = {"", "null", "none", "n/a", "na", "not applicable", "-", "—"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def clean_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in NULL_SENTINELS:
        return None
    return text


def clean_float(value: Any) -> Optional[float]:
    text = clean_str(value)
    if text is None:
        return None
    text = text.replace(",", "").replace("$", "").replace("%", "").strip()
    try:
        return float(text)
    except ValueError:
        return None


def clean_int(value: Any) -> Optional[int]:
    num = clean_float(value)
    if num is None:
        return None
    return int(round(num))


def http_request(
    url: str,
    *,
    method: str = "GET",
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 30,
    retries: int = 2,
    backoff_sec: float = 1.0,
    allow_http_400: bool = False,
) -> Dict[str, Any]:
    """Stdlib HTTP request with bounded retry/backoff and explicit error capture."""
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)

    last_error: Optional[str] = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return {
                    "ok": True,
                    "status": resp.status,
                    "url": url,
                    "body": raw,
                    "retrieved_at_utc": utc_now_iso(),
                }
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            if allow_http_400 and exc.code == 400:
                return {
                    "ok": True,
                    "status": 400,
                    "url": url,
                    "body": body,
                    "retrieved_at_utc": utc_now_iso(),
                }
            last_error = f"HTTP {exc.code}: {exc.reason}"
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(backoff_sec * (2 ** attempt))
                continue
            return {
                "ok": False,
                "status": exc.code,
                "url": url,
                "body": body,
                "error": last_error,
                "retrieved_at_utc": utc_now_iso(),
            }
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                time.sleep(backoff_sec * (2 ** attempt))
                continue
            return {
                "ok": False,
                "status": None,
                "url": url,
                "body": "",
                "error": last_error,
                "retrieved_at_utc": utc_now_iso(),
            }
    return {
        "ok": False,
        "status": None,
        "url": url,
        "body": "",
        "error": last_error or "Unknown transport error",
        "retrieved_at_utc": utc_now_iso(),
    }


def make_envelope(
    *,
    sensor_id: str,
    sensor_name: str,
    source_url: str,
    provenance: str,
    records: Any,
    retrieved_at_utc: Optional[str] = None,
    caveats: Optional[list[str]] = None,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "sensor_id": sensor_id,
        "sensor_name": sensor_name,
        "source_url": source_url,
        "provenance": provenance,
        "retrieved_at_utc": retrieved_at_utc or utc_now_iso(),
        "record_count": len(records) if isinstance(records, list) else (1 if records else 0),
        "records": records,
        "caveats": caveats or [],
        "error": error,
    }
