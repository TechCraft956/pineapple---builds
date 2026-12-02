"""Sensor #71 — Municipal Bond & Texas Local Government Debt (TX BRB via data.texas.gov SODA).

Keyless Socrata SODA JSON endpoints on Texas Open Data Portal (verified 2026-11-26):
- Debt Outstanding By Local Government (63.3K rows, 15 cols):
    https://data.texas.gov/resource/dyv5-3bjd.json
- Debt Outstanding By Issuance Local (17.7K rows, 13 cols, daily updates):
    https://data.texas.gov/resource/5qgg-ex6n.json

Default regional filter targets Starr County + local ISDs/cities (Starr, Rio Grande City, Roma, La Grulla, San Isidro).

Pagination: each dataset is fetched with $limit/$offset pages until the
filtered set is complete; the $select=count(*) total for the filter is
recorded alongside fetched counts in the output summary (`complete` is True
only when fetched rows reach the known total for both datasets).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Sequence

from .common import (
    PROVENANCE_REPORTED,
    PROVENANCE_UNKNOWN,
    PROVENANCE_VERIFIED,
    clean_float,
    clean_int,
    clean_str,
    http_request,
    make_envelope,
)

BRB_LOCAL_GOV_URL = "https://data.texas.gov/resource/dyv5-3bjd.json"
BRB_ISSUANCE_URL = "https://data.texas.gov/resource/5qgg-ex6n.json"

DEFAULT_STARR_KEYWORDS = ("STARR", "RIO GRANDE CITY", "ROMA", "LA GRULLA", "SAN ISIDRO")


def build_soql_where(keywords: Sequence[str], field: str = "governmentname") -> str:
    clauses = []
    for kw in keywords:
        safe = kw.strip().upper().replace("'", "''")
        if safe:
            clauses.append(f"upper({field}) like '%{safe}%'")
    return " OR ".join(clauses)


def parse_local_gov_row(raw: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "record_type": "local_government_summary",
        "government_type": clean_str(raw.get("governmenttype")),
        "government_name": clean_str(raw.get("governmentname")),
        "fiscal_year": clean_int(raw.get("fiscalyear")),
        "tax_rate_mo": clean_float(raw.get("taxratemo")),
        "tax_rate_is": clean_float(raw.get("taxrateis")),
        "tax_rate_total": clean_float(raw.get("taxratetotal")),
        "taxable_value_usd": clean_float(raw.get("taxablevalue")),
        "population": clean_int(raw.get("population")),
        "pledge_type": clean_str(raw.get("pledgetype")),
        "total_principal_outstanding_usd": clean_float(raw.get("totalprincipaloutstanding")),
        "total_interest_outstanding_usd": clean_float(raw.get("totalinterestoutstanding")),
        "total_debt_service_outstanding_usd": clean_float(raw.get("totaldebtserviceoutstanding")),
        "go_debt_to_taxable_value": clean_float(raw.get("godebttotaxablevalue")),
        "go_debt_service_to_taxable_value": clean_float(raw.get("godebtservicetotaxablevalue")),
        "debt_per_capita_usd": clean_float(raw.get("debtpercapitapledgetype")),
    }


def parse_issuance_row(raw: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "record_type": "local_issuance",
        "government_type": clean_str(raw.get("governmenttype")),
        "government_name": clean_str(raw.get("governmentname")),
        "issuer_name": clean_str(raw.get("issuername")),
        "issuance_name": clean_str(raw.get("issuancename")),
        "issue_purpose": clean_str(raw.get("issuepurpose")),
        "closing_date": clean_str(raw.get("closingdate")),
        "last_principal_payment": clean_str(raw.get("lastprincipalpayment")),
        "maturity_date": clean_str(raw.get("maturitydate")),
        "fiscal_year": clean_int(raw.get("fiscalyear")),
        "pledge_type": clean_str(raw.get("pledgetype")),
        "total_principal_outstanding_usd": clean_float(raw.get("totalprincipaloutstanding")),
        "total_interest_outstanding_usd": clean_float(raw.get("totalinterestoutstanding")),
        "total_debt_service_outstanding_usd": clean_float(raw.get("totaldebtserviceoutstanding")),
    }


def _fetch_socrata_count(url: str, where: str, fetcher: Callable[..., Dict[str, Any]]) -> Optional[int]:
    """Total row count for the filter via Socrata $select=count(*).

    Returns None when the count query fails or is unparsable — the caller
    then treats completeness as unverified rather than assuming a total.
    """
    params: Dict[str, str] = {"$select": "count(*)"}
    if where:
        params["$where"] = where
    resp = fetcher(f"{url}?{urllib.parse.urlencode(params)}")
    if not resp.get("ok"):
        return None
    try:
        data = json.loads(resp["body"])
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return int(data[0].get("count"))
    except (ValueError, TypeError, KeyError, IndexError):
        return None
    return None


def _fetch_dataset_paginated(
    url: str,
    where: str,
    page_size: int,
    fetcher: Callable[..., Dict[str, Any]],
    *,
    order: str = "fiscalyear DESC",
    max_pages: int = 100,
) -> tuple[List[Dict[str, Any]], Optional[int], int, Optional[str]]:
    """Fetch a Socrata dataset with $limit/$offset pagination until complete.

    Returns (rows, total, pages_fetched, error, last_retrieved). `total` is the
    $select=count(*) result for the filter (None when the count query fails).
    The loop ends when a page comes back short, when fetched rows reach the
    known total, or when max_pages is hit (guarded, reported as an error).
    """
    total = _fetch_socrata_count(url, where, fetcher)
    rows: List[Dict[str, Any]] = []
    pages = 0
    error: Optional[str] = None
    last_retrieved: Optional[str] = None
    offset = 0
    while pages < max_pages:
        params: Dict[str, str] = {
            "$limit": str(int(page_size)),
            "$offset": str(offset),
            "$order": order,
        }
        if where:
            params["$where"] = where
        resp = fetcher(f"{url}?{urllib.parse.urlencode(params)}")
        last_retrieved = resp.get("retrieved_at_utc") or last_retrieved
        if not resp.get("ok"):
            error = f"page offset {offset}: {resp.get('error')}"
            break
        try:
            page = json.loads(resp["body"])
        except ValueError:
            error = f"page offset {offset}: unparsable JSON"
            break
        if not isinstance(page, list):
            error = f"page offset {offset}: expected a JSON array"
            break
        rows.extend(r for r in page if isinstance(r, dict))
        pages += 1
        if len(page) < page_size:
            break
        offset += page_size
        if total is not None and len(rows) >= total:
            break
    else:
        error = f"stopped after {max_pages} pages ({len(rows)} rows); raise max_pages"
    return rows, total, pages, error, last_retrieved


def collect_tx_brb_debt(
    *,
    keywords: Sequence[str] = DEFAULT_STARR_KEYWORDS,
    limit: int = 500,
    fetcher: Callable[..., Dict[str, Any]] = http_request,
) -> Dict[str, Any]:
    """Query both TX BRB Socrata datasets for matching Texas local governments.

    `limit` is the page size for $limit/$offset pagination (default 500);
    fetching continues until the filtered set is complete. The summary
    records total vs fetched counts per dataset so completeness is verifiable.
    """
    where = build_soql_where(keywords)
    page_size = max(int(limit), 1)

    errors: List[str] = []
    gov_raw, gov_total, gov_pages, gov_err, gov_retrieved = _fetch_dataset_paginated(
        BRB_LOCAL_GOV_URL, where, page_size, fetcher
    )
    if gov_err:
        errors.append(f"dyv5-3bjd: {gov_err}")
    iss_raw, iss_total, iss_pages, iss_err, iss_retrieved = _fetch_dataset_paginated(
        BRB_ISSUANCE_URL, where, page_size, fetcher
    )
    if iss_err:
        errors.append(f"5qgg-ex6n: {iss_err}")

    gov_rows = [parse_local_gov_row(r) for r in gov_raw]
    iss_rows = [parse_issuance_row(r) for r in iss_raw]
    last_retrieved: Optional[str] = iss_retrieved or gov_retrieved

    combined = gov_rows + iss_rows
    provenance = PROVENANCE_VERIFIED if combined and not errors else (PROVENANCE_REPORTED if combined else PROVENANCE_UNKNOWN)
    caveats = [
        "TX BRB excludes obligations <1-year maturity, conduit debt, and special obligations not requiring TX AG approval.",
        "dyv5-3bjd (by local government) updates less frequently than 5qgg-ex6n (by issuance, daily).",
        f"Pagination: $limit/$offset pages of {page_size}; dyv5-3bjd total={gov_total} fetched={len(gov_rows)} pages={gov_pages}; "
        f"5qgg-ex6n total={iss_total} fetched={len(iss_rows)} pages={iss_pages}.",
    ]
    if gov_total is None:
        caveats.append(
            "dyv5-3bjd count query failed — completeness of the filtered set is unverified "
            f"(fetched {len(gov_rows)} rows across {gov_pages} pages)."
        )
    if iss_total is None:
        caveats.append(
            "5qgg-ex6n count query failed — completeness of the filtered set is unverified "
            f"(fetched {len(iss_rows)} rows across {iss_pages} pages)."
        )
    if gov_total is not None and len(gov_rows) < gov_total:
        caveats.append(f"dyv5-3bjd INCOMPLETE: fetched {len(gov_rows)} of {gov_total} rows.")
    if iss_total is not None and len(iss_rows) < iss_total:
        caveats.append(f"5qgg-ex6n INCOMPLETE: fetched {len(iss_rows)} of {iss_total} rows.")
    env = make_envelope(
        sensor_id="SENSOR-71",
        sensor_name="Texas BRB Local Government Debt (Socrata SODA)",
        source_url=BRB_LOCAL_GOV_URL,
        provenance=provenance,
        records=combined,
        retrieved_at_utc=last_retrieved,
        caveats=caveats,
        error="; ".join(errors) if errors else None,
    )
    env["summary"] = {
        "local_gov_rows": len(gov_rows),
        "issuance_rows": len(iss_rows),
        "local_gov_total": gov_total,
        "issuance_total": iss_total,
        "local_gov_pages": gov_pages,
        "issuance_pages": iss_pages,
        "complete": (
            (gov_total is not None and len(gov_rows) >= gov_total)
            and (iss_total is not None and len(iss_rows) >= iss_total)
        ),
        "distinct_governments": sorted({r["government_name"] for r in combined if r.get("government_name")}),
    }
    return env


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch Texas BRB local debt records via data.texas.gov SODA.")
    parser.add_argument("--keywords", default=",".join(DEFAULT_STARR_KEYWORDS), help="Comma-separated issuer substrings")
    parser.add_argument("--limit", type=int, default=500, help="Page size for $limit/$offset pagination (default 500)")
    parser.add_argument("--out", type=Path, help="Write JSON output to file")
    args = parser.parse_args(argv)
    kws = [k.strip() for k in args.keywords.split(",") if k.strip()]
    res = collect_tx_brb_debt(keywords=kws, limit=args.limit)
    out_text = json.dumps(res, indent=2)
    if args.out:
        args.out.write_text(out_text, encoding="utf-8")
    else:
        print(out_text)
    return 0 if not res.get("error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
