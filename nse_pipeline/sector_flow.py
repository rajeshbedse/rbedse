"""Daily NSE sector breadth and directional-turnover proxy snapshot.

The proxy is turnover multiplied by the daily close-to-close return. It is a
price/turnover pressure indicator, not an observed buyer/seller cash-flow measure.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = ROOT / "output"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36")
BHAVCOPY_URL = ("https://nsearchives.nseindia.com/content/cm/"
                "BhavCopy_NSE_CM_0_0_0_{date}_F_0000.csv.zip")

# Official NSE Indices constituent files. These are index baskets, not mutually
# exclusive industry classifications; a stock can therefore appear in >1 tile.
SECTORS = [
    {"id": "auto", "name": "Auto", "index": "Nifty Auto", "file": "ind_niftyautolist.csv"},
    {"id": "bank", "name": "Banking", "index": "Nifty Bank", "file": "ind_niftybanklist.csv"},
    {"id": "fmcg", "name": "FMCG", "index": "Nifty FMCG", "file": "ind_niftyfmcglist.csv"},
    {"id": "it", "name": "IT", "index": "Nifty IT", "file": "ind_niftyitlist.csv"},
    {"id": "media", "name": "Media", "index": "Nifty Media", "file": "ind_niftymedialist.csv"},
    {"id": "metal", "name": "Metal", "index": "Nifty Metal", "file": "ind_niftymetallist.csv"},
    {"id": "pharma", "name": "Pharma", "index": "Nifty Pharma", "file": "ind_niftypharmalist.csv"},
    {"id": "private-bank", "name": "Private Bank", "index": "Nifty Private Bank", "file": "ind_nifty_privatebanklist.csv"},
    {"id": "psu-bank", "name": "PSU Bank", "index": "Nifty PSU Bank", "file": "ind_niftypsubanklist.csv"},
    {"id": "realty", "name": "Realty", "index": "Nifty Realty", "file": "ind_niftyrealtylist.csv"},
    {"id": "consumer-durables", "name": "Consumer Durables", "index": "Nifty Consumer Durables", "file": "ind_niftyconsumerdurableslist.csv"},
    {"id": "oil-gas", "name": "Oil & Gas", "index": "Nifty Oil & Gas", "file": "ind_niftyoilgaslist.csv"},
    {"id": "healthcare", "name": "Healthcare", "index": "Nifty Healthcare", "file": "ind_niftyhealthcarelist.csv"},
]
INDEX_ROOT = "https://www.niftyindices.com/IndexConstituent/"

def _num(row: dict, names: tuple[str, ...]) -> float | None:
    for name in names:
        raw = row.get(name)
        if raw is None:
            continue
        value = str(raw).strip().replace(",", "").replace("%", "")
        if not value or value.lower() in {"na", "n/a", "-", "null"}:
            continue
        try:
            return float(value)
        except ValueError:
            continue
    return None

def calculate_stock_metrics(row: dict) -> dict | None:
    """Normalise one NSE equity bhavcopy row into portal metrics."""
    symbol = str(row.get("TckrSymb") or row.get("SYMBOL") or row.get("Symbol") or "").strip().upper()
    series = str(row.get("SctySrs") or row.get("SERIES") or row.get("Series") or "").strip().upper()
    if not symbol or series not in {"EQ", "BE", "BZ"}:
        return None
    close = _num(row, ("ClsPric", "CLOSE", "Close"))
    previous = _num(row, ("PrvsClsgPric", "PrevClose", "PREVCLOSE", "Previous Close"))
    turnover = _num(row, ("TtlTrfVal", "TtlTrdVal", "TotTrdVal", "TOTTRDVAL", "Turnover"))
    if close is None or previous is None or previous <= 0 or turnover is None or turnover < 0:
        return None
    change_pct = (close / previous - 1.0) * 100.0
    turnover_cr = turnover / 10_000_000.0
    flow_proxy_cr = turnover_cr * change_pct / 100.0
    delivery_qty = _num(row, ("DlvryQty", "DeliverableQty", "DelivQty", "DELIV_QTY"))
    delivery_pct = _num(row, ("%DlyQttoTradedQty", "DelivPer", "DeliveryPct", "DELIV_PER"))
    return {
        "symbol": symbol,
        "close": round(close, 2),
        "previous_close": round(previous, 2),
        "change_pct": round(change_pct, 3),
        "turnover_cr": round(turnover_cr, 3),
        "delivery_qty": int(delivery_qty) if delivery_qty is not None else None,
        "delivery_pct": round(delivery_pct, 2) if delivery_pct is not None else None,
        "flow_proxy_cr": round(flow_proxy_cr, 3),
    }

def _headers() -> dict:
    return {"User-Agent": USER_AGENT, "Accept": "text/csv,*/*", "Referer": "https://www.niftyindices.com/"}

def _fetch_constituents(sector: dict) -> tuple[dict, set[str]]:
    url = INDEX_ROOT + sector["file"]
    response = requests.get(url, headers=_headers(), timeout=25)
    response.raise_for_status()
    text = response.content.decode("utf-8-sig", errors="replace")
    rows = csv.DictReader(io.StringIO(text))
    symbols = set()
    for row in rows:
        symbol = str(row.get("Symbol") or row.get("SYMBOL") or "").strip().upper()
        if symbol and re.fullmatch(r"[A-Z0-9&_-]{1,30}", symbol):
            symbols.add(symbol)
    if not symbols:
        raise ValueError(f"No constituent symbols parsed from {url}")
    return sector, symbols

def _fetch_bhavcopy(as_of: date, lookback_days: int = 7) -> tuple[date, dict[str, dict]]:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "*/*", "Referer": "https://www.nseindia.com/"})
    for offset in range(lookback_days + 1):
        day = as_of - timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        stamp = day.strftime("%Y%m%d")
        try:
            response = session.get(BHAVCOPY_URL.format(date=stamp), timeout=30)
            if response.status_code != 200 or response.content[:2] != b"PK":
                continue
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                csv_name = next((n for n in archive.namelist() if n.lower().endswith(".csv")), None)
                if not csv_name:
                    continue
                raw = archive.read(csv_name).decode("utf-8-sig", errors="replace")
            stocks: dict[str, dict] = {}
            for row in csv.DictReader(io.StringIO(raw)):
                metric = calculate_stock_metrics(row)
                if not metric:
                    continue
                old = stocks.get(metric["symbol"])
                # Prefer EQ when the same symbol has multiple series.
                if old is None or str(row.get("SctySrs", "")).upper() == "EQ":
                    stocks[metric["symbol"]] = metric
            if stocks:
                logging.info("NSE bhavcopy %s: %d equity symbols", day.isoformat(), len(stocks))
                return day, stocks
        except Exception as exc:
            logging.warning("Bhavcopy fetch failed for %s: %s", stamp, exc)
        time.sleep(0.2)
    raise RuntimeError(f"No usable NSE CM bhavcopy found within {lookback_days} calendar days of {as_of}")

def build_snapshot(as_of: date) -> dict:
    market_date, market = _fetch_bhavcopy(as_of)
    constituent_sets: dict[str, set[str]] = {}
    failures = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(_fetch_constituents, sector): sector for sector in SECTORS}
        for future in as_completed(futures):
            sector = futures[future]
            try:
                _, symbols = future.result()
                constituent_sets[sector["id"]] = symbols
            except Exception as exc:
                failures.append({"sector": sector["name"], "error": str(exc)})
                logging.warning("Constituents unavailable for %s: %s", sector["name"], exc)
    if len(constituent_sets) < 8:
        raise RuntimeError(f"Only {len(constituent_sets)} of {len(SECTORS)} sector constituent files loaded; refusing partial snapshot")
    sectors = []
    for sector in SECTORS:
        symbols = constituent_sets.get(sector["id"])
        if not symbols:
            continue
        rows = [market[s] for s in symbols if s in market]
        rows.sort(key=lambda x: x["flow_proxy_cr"], reverse=True)
        positive = sum(1 for r in rows if r["flow_proxy_cr"] > 0)
        negative = sum(1 for r in rows if r["flow_proxy_cr"] < 0)
        unchanged = len(rows) - positive - negative
        flow = sum(r["flow_proxy_cr"] for r in rows)
        turnover = sum(r["turnover_cr"] for r in rows)
        delivery_value = sum((r["delivery_qty"] or 0) * r["close"] for r in rows) / 10_000_000.0
        sectors.append({
            **sector,
            "constituent_count": len(symbols),
            "covered_count": len(rows),
            "coverage_pct": round(len(rows) / len(symbols) * 100.0, 1),
            "flow_proxy_cr": round(flow, 2),
            "turnover_cr": round(turnover, 2),
            "delivery_value_cr": round(delivery_value, 2),
            "positive_stocks": positive,
            "negative_stocks": negative,
            "unchanged_stocks": unchanged,
            "stocks": rows,
        })
    sectors.sort(key=lambda x: x["flow_proxy_cr"], reverse=True)
    return {
        "schema_version": 1,
        "run_date": as_of.isoformat(),
        "market_date": market_date.isoformat(),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "NSE CM Bhavcopy (official close and traded value) + NSE Indices constituent CSVs",
        "methodology": {
            "name": "Directional Turnover Proxy",
            "formula": "Traded value (₹ Cr) × daily close-to-close return (%) ÷ 100",
            "limitation": "A directional turnover proxy, not observed net buying/selling or institutional flow. Bhavcopy does not identify aggressor-side transactions.",
            "delivery_note": "Delivery value is deliverable quantity × closing price; it is a participation indicator, not net buying.",
            "overlap_note": "Nifty sector index baskets can overlap. Sector values must not be summed as a market-wide total.",
        },
        "constituent_failures": failures,
        "sectors": sectors,
    }

def main() -> None:
    parser = argparse.ArgumentParser(description="Build an NSE sector directional-turnover snapshot")
    parser.add_argument("--date", default=None, help="As-of date YYYY-MM-DD (default: today)")
    parser.add_argument("--output-root", default=str(OUTPUT_ROOT))
    args = parser.parse_args()
    as_of = date.fromisoformat(args.date) if args.date else date.today()
    snapshot = build_snapshot(as_of)
    target = Path(args.output_root) / snapshot["market_date"] / "sector_flow.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    logging.info("Sector snapshot written: %s (%d sectors)", target, len(snapshot["sectors"]))
    print(json.dumps({"path": str(target), "market_date": snapshot["market_date"], "sectors": len(snapshot["sectors"]), "stocks": sum(s["covered_count"] for s in snapshot["sectors"])}))

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    main()
