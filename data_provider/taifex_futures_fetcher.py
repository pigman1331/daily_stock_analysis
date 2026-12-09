# -*- coding: utf-8 -*-
"""TAIFEX 台指期 (TX) near-month daily quotes for the Taiwan market review.

Source: 臺灣期貨交易所 OpenAPI (政府開放資料, no key)
    https://openapi.taifex.com.tw/v1/DailyMarketReportFut

The feed returns every futures contract of the latest trading date, with one row
per contract month and trading session (``一般`` = day session, ``盤後`` = night
session). Spread rows (``202612/202701``) and weekly contracts (``202612W2``) are
ignored; the earliest plain ``YYYYMM`` month is treated as the near month.

Fail-open: any error returns an empty list so the market review never breaks.
Output dicts use the same shape as ``get_main_indices`` items.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Optional

import requests

logger = logging.getLogger(__name__)

_URL = "https://openapi.taifex.com.tw/v1/DailyMarketReportFut"
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
_MONTH_RE = re.compile(r"^\d{6}$")

# contract code -> display name
_CONTRACTS = {
    "TX": "台指期",
    "MTX": "小台指",
}


def _num(value: Any) -> Optional[float]:
    if value is None:
        return None
    text = str(value).replace(",", "").replace("%", "").strip()
    if not text or text in {"-", "NULL"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _build_item(row: Dict[str, Any], code: str, name: str) -> Optional[Dict[str, Any]]:
    last = _num(row.get("Last"))
    if last is None:
        return None
    change = _num(row.get("Change")) or 0.0
    prev_close = last - change
    high = _num(row.get("High")) or last
    low = _num(row.get("Low")) or last
    open_ = _num(row.get("Open")) or last
    change_pct = _num(row.get("%"))
    if change_pct is None:
        change_pct = (change / prev_close * 100) if prev_close else 0.0
    amplitude = ((high - low) / prev_close * 100) if prev_close else 0.0
    return {
        "code": code,
        "name": name,
        "current": last,
        "change": change,
        "change_pct": change_pct,
        "open": open_,
        "high": high,
        "low": low,
        "prev_close": prev_close,
        "volume": _num(row.get("Volume")) or 0.0,
        "amount": 0.0,
        "amplitude": amplitude,
        "market": "tw",
    }


def get_tw_futures_quotes(timeout: int = 15) -> List[Dict[str, Any]]:
    """Return 台指期 / 小台指 near-month day + night session quotes (fail-open)."""
    try:
        # Cache-busting: the OpenAPI CDN has been observed serving stale trading days.
        resp = requests.get(
            _URL,
            params={"_": int(time.time())},
            headers={
                "User-Agent": _UA,
                "Accept": "application/json",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        rows = resp.json()
    except Exception as exc:  # network / JSON / HTTP errors
        logger.warning("[TAIFEX] failed to fetch futures daily report: %s", exc)
        return []
    if not isinstance(rows, list):
        logger.warning("[TAIFEX] unexpected payload type: %s", type(rows).__name__)
        return []

    results: List[Dict[str, Any]] = []
    for contract, label in _CONTRACTS.items():
        months = sorted({
            str(r.get("ContractMonth(Week)", "")).strip()
            for r in rows
            if r.get("Contract") == contract and _MONTH_RE.match(str(r.get("ContractMonth(Week)", "")).strip())
        })
        if not months:
            continue
        near = months[0]
        trade_date = ""
        for session, suffix, session_label in (("一般", "", "日盘"), ("盤後", "_N", "夜盘")):
            row = next(
                (
                    r for r in rows
                    if r.get("Contract") == contract
                    and str(r.get("ContractMonth(Week)", "")).strip() == near
                    and str(r.get("TradingSession", "")).strip() == session
                ),
                None,
            )
            if not row:
                continue
            trade_date = str(row.get("Date", trade_date)).strip()
            date_tag = f" {trade_date[4:6]}/{trade_date[6:8]}" if len(trade_date) == 8 else ""
            item = _build_item(row, f"{contract}F{suffix}", f"{label}近月{near[-2:]}月({session_label}{date_tag})")
            if item:
                item["trade_date"] = trade_date
                results.append(item)
    if results:
        logger.info("[TAIFEX] fetched %d futures quotes", len(results))
    return results
