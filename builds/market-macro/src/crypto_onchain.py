"""Sensor #68 — Crypto On-Chain, Stablecoins & Spot Prices (DeFiLlama + CoinGecko Keyless).

Keyless endpoints (verified 2026-11-26):
- DeFiLlama Chains TVL:  GET https://api.llama.fi/v2/chains
- DeFiLlama Stablecoins: GET https://stablecoins.llama.fi/stablecoins?includePrices=true
- DeFiLlama DEX Volumes: GET https://api.llama.fi/overview/dexs?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true
- CoinGecko Spot Price:  GET https://api.coingecko.com/api/v3/simple/price?ids=...&vs_currencies=usd&include_market_cap=true&include_24hr_vol=true&include_24hr_change=true&include_last_updated_at=true

Guardrails:
- Market intelligence ONLY — no trading, no brokerage/exchange accounts.
- Never calls DeFiLlama yields (/pools), which moved behind the paid API on Nov 13, 2026.
- Never sends CoinGecko auth headers on keyless calls (~5 calls/min IP pool).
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
    clean_str,
    http_request,
    make_envelope,
)

DEFILLAMA_CHAINS_URL = "https://api.llama.fi/v2/chains"
DEFILLAMA_STABLECOINS_URL = "https://stablecoins.llama.fi/stablecoins?includePrices=true"
DEFILLAMA_DEXS_URL = (
    "https://api.llama.fi/overview/dexs"
    "?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true"
)
COINGECKO_SIMPLE_PRICE_URL = "https://api.coingecko.com/api/v3/simple/price"

DEFAULT_COINS = ("bitcoin", "ethereum", "solana")


def parse_chains_tvl(raw_chains: Sequence[Dict[str, Any]], top_n: int = 15) -> Dict[str, Any]:
    """Parse DeFiLlama /v2/chains array, dropping legacy zero-TVL duplicates."""
    cleaned: List[Dict[str, Any]] = []
    total_tvl = 0.0
    for item in raw_chains:
        if not isinstance(item, dict):
            continue
        tvl = clean_float(item.get("tvl"))
        name = clean_str(item.get("name"))
        if not name or tvl is None or tvl <= 0:
            continue
        total_tvl += tvl
        cleaned.append({
            "name": name,
            "token_symbol": clean_str(item.get("tokenSymbol")),
            "gecko_id": clean_str(item.get("gecko_id")),
            "tvl_usd": round(tvl, 2),
        })
    cleaned.sort(key=lambda r: r["tvl_usd"], reverse=True)
    return {
        "total_tvl_usd": round(total_tvl, 2),
        "active_chain_count": len(cleaned),
        "top_chains": cleaned[:top_n],
    }


def parse_stablecoins(raw_payload: Dict[str, Any], top_n: int = 10) -> Dict[str, Any]:
    """Parse DeFiLlama stablecoins payload and detect USD peg deviations (>1%)."""
    assets = raw_payload.get("peggedAssets") or []
    rows: List[Dict[str, Any]] = []
    total_usd_mcap = 0.0
    depeg_alerts: List[Dict[str, Any]] = []

    for item in assets:
        if not isinstance(item, dict):
            continue
        circ = item.get("circulating") or {}
        prev_day = item.get("circulatingPrevDay") or {}
        prev_week = item.get("circulatingPrevWeek") or {}
        mcap = clean_float(circ.get("peggedUSD"))
        if mcap is None or mcap <= 0:
            continue
        total_usd_mcap += mcap
        price = clean_float(item.get("price"))
        prev_7d = clean_float(prev_week.get("peggedUSD"))
        chg_7d_pct = round(((mcap - prev_7d) / prev_7d) * 100.0, 3) if prev_7d and prev_7d > 0 else None

        rec = {
            "id": clean_str(item.get("id")),
            "name": clean_str(item.get("name")),
            "symbol": clean_str(item.get("symbol")),
            "peg_type": clean_str(item.get("pegType")),
            "peg_mechanism": clean_str(item.get("pegMechanism")),
            "circulating_usd": round(mcap, 2),
            "prev_day_usd": round(clean_float(prev_day.get("peggedUSD")) or 0.0, 2) if prev_day.get("peggedUSD") is not None else None,
            "change_7d_pct": chg_7d_pct,
            "price_usd": price,
        }
        rows.append(rec)
        if rec["peg_type"] == "peggedUSD" and price is not None and abs(price - 1.0) >= 0.01 and mcap >= 50_000_000:
            depeg_alerts.append({"symbol": rec["symbol"], "price_usd": price, "circulating_usd": rec["circulating_usd"]})

    rows.sort(key=lambda r: r["circulating_usd"], reverse=True)
    return {
        "total_stablecoin_usd": round(total_usd_mcap, 2),
        "tracked_count": len(rows),
        "depeg_alerts": depeg_alerts,
        "top_stablecoins": rows[:top_n],
    }


def parse_dex_volumes(raw_payload: Dict[str, Any], top_n: int = 10) -> Dict[str, Any]:
    """Parse DeFiLlama /overview/dexs payload."""
    protocols = raw_payload.get("protocols") or []
    rows: List[Dict[str, Any]] = []
    for p in protocols:
        if not isinstance(p, dict):
            continue
        vol_24h = clean_float(p.get("total24h"))
        if vol_24h is None:
            continue
        rows.append({
            "name": clean_str(p.get("name")),
            "total_24h_usd": round(vol_24h, 2),
            "total_7d_usd": round(clean_float(p.get("total7d")) or 0.0, 2) if p.get("total7d") is not None else None,
            "change_1d_pct": clean_float(p.get("change_1d")),
            "chains": p.get("chains") or [],
        })
    rows.sort(key=lambda r: r["total_24h_usd"], reverse=True)
    return {
        "total_24h_usd": clean_float(raw_payload.get("total24h")),
        "total_7d_usd": clean_float(raw_payload.get("total7d")),
        "change_1d_pct": clean_float(raw_payload.get("change_1d")),
        "top_dexs": rows[:top_n],
    }


def parse_coingecko_prices(raw_payload: Dict[str, Any], vs_currency: str = "usd") -> List[Dict[str, Any]]:
    """Parse CoinGecko /api/v3/simple/price response."""
    cur = vs_currency.lower()
    rows: List[Dict[str, Any]] = []
    for coin_id, data in sorted(raw_payload.items()):
        if not isinstance(data, dict):
            continue
        rows.append({
            "coin_id": coin_id,
            "vs_currency": cur,
            "price": clean_float(data.get(cur)),
            "market_cap": clean_float(data.get(f"{cur}_market_cap")),
            "volume_24h": clean_float(data.get(f"{cur}_24h_vol")),
            "change_24h_pct": clean_float(data.get(f"{cur}_24h_change")),
            "last_updated_at": data.get("last_updated_at"),
        })
    return rows


def collect_crypto_onchain(
    *,
    coins: Sequence[str] = DEFAULT_COINS,
    fetcher: Callable[..., Dict[str, Any]] = http_request,
) -> Dict[str, Any]:
    """Collect DeFiLlama TVL, stablecoins, DEX volumes, and CoinGecko keyless spot prices."""
    errors: List[str] = []
    snapshot: Dict[str, Any] = {}
    last_retrieved: Optional[str] = None

    # 1. Chains TVL
    r_chains = fetcher(DEFILLAMA_CHAINS_URL)
    last_retrieved = r_chains.get("retrieved_at_utc") or last_retrieved
    if r_chains.get("ok"):
        snapshot["chains"] = parse_chains_tvl(json.loads(r_chains["body"]))
    else:
        errors.append(f"chains: {r_chains.get('error')}")

    # 2. Stablecoins
    r_stables = fetcher(DEFILLAMA_STABLECOINS_URL)
    last_retrieved = r_stables.get("retrieved_at_utc") or last_retrieved
    if r_stables.get("ok"):
        snapshot["stablecoins"] = parse_stablecoins(json.loads(r_stables["body"]))
    else:
        errors.append(f"stablecoins: {r_stables.get('error')}")

    # 3. DEX Volumes
    r_dexs = fetcher(DEFILLAMA_DEXS_URL)
    last_retrieved = r_dexs.get("retrieved_at_utc") or last_retrieved
    if r_dexs.get("ok"):
        snapshot["dexs"] = parse_dex_volumes(json.loads(r_dexs["body"]))
    else:
        errors.append(f"dexs: {r_dexs.get('error')}")

    # 4. CoinGecko Spot (single batched call to stay well under ~5/min keyless limit)
    qs = urllib.parse.urlencode({
        "ids": ",".join(coins),
        "vs_currencies": "usd",
        "include_market_cap": "true",
        "include_24hr_vol": "true",
        "include_24hr_change": "true",
        "include_last_updated_at": "true",
    })
    r_cg = fetcher(f"{COINGECKO_SIMPLE_PRICE_URL}?{qs}")
    last_retrieved = r_cg.get("retrieved_at_utc") or last_retrieved
    if r_cg.get("ok"):
        snapshot["spot_prices"] = parse_coingecko_prices(json.loads(r_cg["body"]))
    else:
        errors.append(f"coingecko: {r_cg.get('error')}")

    provenance = PROVENANCE_VERIFIED if snapshot and not errors else (PROVENANCE_REPORTED if snapshot else PROVENANCE_UNKNOWN)
    return make_envelope(
        sensor_id="SENSOR-68",
        sensor_name="Crypto On-Chain & Stablecoins (DeFiLlama + CoinGecko)",
        source_url=DEFILLAMA_CHAINS_URL,
        provenance=provenance,
        records=[snapshot] if snapshot else [],
        retrieved_at_utc=last_retrieved,
        caveats=[
            "Market intelligence only; no crypto trading or exchange accounts authorized.",
            "DeFiLlama /v2/chains caches ~30 min; CoinGecko keyless shares ~5 calls/min IP pool.",
            "DeFiLlama yield pools (/pools) excluded (moved behind paid API Nov 13, 2026).",
        ],
        error="; ".join(errors) if errors else None,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Collect keyless DeFiLlama + CoinGecko crypto on-chain metrics.")
    parser.add_argument("--coins", default=",".join(DEFAULT_COINS), help="Comma-separated CoinGecko IDs")
    parser.add_argument("--out", type=Path, help="Write JSON output to file")
    args = parser.parse_args(argv)
    coins = [c.strip() for c in args.coins.split(",") if c.strip()]
    res = collect_crypto_onchain(coins=coins)
    out_text = json.dumps(res, indent=2)
    if args.out:
        args.out.write_text(out_text, encoding="utf-8")
    else:
        print(out_text)
    return 0 if not res.get("error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
