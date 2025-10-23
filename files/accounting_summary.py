# files/accounting_summary.py
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Dict, Optional
import requests

BASE = "https://services.production.spothero.com/control-panel-service/v1/accounting/summary/"

# ---------- token + headers ----------
def _normalize_bearer(token: str) -> str:
    t = (token or "").strip()
    if t.lower().startswith("bearer "):
        t = t.split(" ", 1)[1].strip()
    return f"Bearer {t}"

def build_headers(token: str) -> Dict[str, str]:
    return {
        "Authorization": _normalize_bearer(token),
        "Accept": "application/json, text/plain, */*",
        "User-Agent": "spothero-control-panel/py-client",
        "X-Requested-With": "XMLHttpRequest",
    }

# ---------- helpers ----------
def _to_str(d: date | datetime | str) -> str:
    if isinstance(d, str):
        return d[:10]
    if isinstance(d, datetime):
        return d.date().isoformat()
    return d.isoformat()

def _get(d: Dict[str, Any], *keys: str, default: Any = None) -> Any:
    cur = d
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur

def _cents_to_dollars(x: Any) -> float:
    try:
        return float(x) / 100.0
    except Exception:
        return 0.0

def _fmt_money(x: float) -> str:
    return f"${x:,.2f}"

def _fmt_money_signed(x: float) -> str:
    s = f"${abs(x):,.2f}"
    return f"-{s}" if x < 0 else s

# ---------- core call ----------
def fetch_summary(token: str, facility_id: int | str, from_date: date | datetime | str,
                  to_date: date | datetime | str, *, timeout: int = 30, debug: bool = False) -> Dict[str, Any]:
    params = {
        "from_date": _to_str(from_date),
        "to_date": _to_str(to_date),
        "facility_ids": str(int(facility_id)),
    }
    headers = build_headers(token)

    if debug:
        print("=== REQUEST ===")
        print("GET", BASE)
        print("params:", params)

    r = requests.get(BASE, params=params, headers=headers, timeout=timeout)

    if debug:
        print("\n=== RESPONSE ===")
        print("status:", r.status_code, r.reason)
        print("url   :", r.url)
        print("ctype :", r.headers.get("Content-Type"))

    if r.status_code == 401:
        raise requests.HTTPError("401 Unauthorized — bad/expired token.", response=r)
    if r.status_code == 403:
        raise requests.HTTPError("403 Forbidden — token lacks permission.", response=r)
    r.raise_for_status()

    try:
        return r.json()
    except json.JSONDecodeError:
        raise RuntimeError("Non-JSON response from API.")

# ---------- simple nets (3 lines) ----------
def pull_numbers(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Uses net_revenue_after_adj_and_tax ('net remit') for total/transient/monthly.
    Keeps reservation_count for each section.
    If monthly net remit is zero, include 'monthly_note' instead of monthly block.
    """
    total = _get(payload, "data", "total", default={}) or {}
    trans = _get(payload, "data", "transient", default={}) or {}
    month = _get(payload, "data", "monthly", default={}) or {}

    total_nr = _cents_to_dollars(total.get("net_revenue_after_adj_and_tax"))
    trans_nr = _cents_to_dollars(trans.get("net_revenue_after_adj_and_tax"))
    month_nr = _cents_to_dollars(month.get("net_revenue_after_adj_and_tax"))

    out = {
        "total": {"net_remit": total_nr, "reservation_count": int(total.get("reservation_count") or 0)},
        "transient": {"net_remit": trans_nr, "reservation_count": int(trans.get("reservation_count") or 0)},
        "monthly": None,
        "monthly_note": None,
    }
    if month_nr != 0.0:
        out["monthly"] = {
            "net_remit": month_nr,
            "reservation_count": int(month.get("reservation_count") or 0),
        }
    else:
        out["monthly_note"] = "No monthly sales during this period."

    return out

def net_lines(summary: Dict[str, Any]) -> str:
    lines = [
        f"total net remit = ${summary['total']['net_remit']:,.2f}",
        f"net transient = ${summary['transient']['net_remit']:,.2f}",
    ]
    if summary["monthly"]:
        lines.append(f"net monthly = ${summary['monthly']['net_remit']:,.2f}")
    else:
        lines.append("net monthly = No sales during this period.")
    return "\n".join(lines)

# ---------- detailed breakdown (for UI-style output) ----------
def _section_numbers(section: dict) -> dict:
    """One section (total/transient/monthly) with dollars + counts."""
    return {
        "gross_sales": _cents_to_dollars(section.get("gross_sales")),
        "gross_remit": _cents_to_dollars(section.get("remit_before_adj")),
        "refunds": _cents_to_dollars(section.get("refunds")),
        "refund_count": int(section.get("refund_count") or 0),
        "manual_adj": _cents_to_dollars(section.get("manual_adjustments")),
        "net_remit": _cents_to_dollars(section.get("net_revenue_after_adj_and_tax")),
        "reservation_count": int(section.get("reservation_count") or 0),
    }

def pull_breakdown(payload: dict) -> dict:
    """Return structured numbers for total/transient/monthly."""
    data = (payload or {}).get("data", {}) or {}
    total = _section_numbers(data.get("total", {}) or {})
    trans = _section_numbers(data.get("transient", {}) or {})
    month = _section_numbers(data.get("monthly", {}) or {})

    out = {"total": total, "transient": trans, "monthly": None, "monthly_note": None}
    if month.get("net_remit", 0.0) != 0.0:
        out["monthly"] = month
    else:
        out["monthly_note"] = "No monthly sales during this period."
    return out

def headings_text(bd: dict) -> str:
    """Top three headline blocks (like the cards)."""
    t, tr, m = bd["total"], bd["transient"], bd.get("monthly")
    lines = []
    lines.append(
        f"TOTAL NET REMIT\n{_fmt_money_signed(t['net_remit'])}\n{t['reservation_count']} total reservations"
    )
    lines.append(
        f"\nNET TRANSIENT\n{_fmt_money_signed(tr['net_remit'])}\n{tr['reservation_count']} transient reservations"
    )
    if m:
        lines.append(
            f"\nNET MONTHLY\n{_fmt_money_signed(m['net_remit'])}\n{m['reservation_count']} monthly reservations"
        )
    else:
        lines.append("\nNET MONTHLY\nNo monthly sales during this period.")
    return "\n".join(lines)

def breakdown_text(bd: dict) -> str:
    """
    Pretty multi-section string for Total / Transient / Monthly,
    including Gross Sales, Gross Remit, Refunds (N), Manual Adj., Net.
    """
    def block(name: str, b: dict) -> str:
        label_net = {"total": "Net Remit", "transient": "Net Transient", "monthly": "Net Monthly"}[name]
        return "\n".join([
            f"Gross Sales: {_fmt_money_signed(b['gross_sales'])}",
            f"Gross Remit: {_fmt_money_signed(b['gross_remit'])}",
            f"Refunds ({b['refund_count']}): {_fmt_money_signed(b['refunds'])}",
            f"Manual Adj.: {_fmt_money_signed(b['manual_adj'])}",
            f"{label_net}: {_fmt_money_signed(b['net_remit'])}",
            f"Reservations: {b['reservation_count']}",
        ])

    parts = [
        "TOTAL\n" + block("total", bd["total"]),
        "\nTRANSIENT\n" + block("transient", bd["transient"]),
    ]
    if bd["monthly"]:
        parts.append("\nMONTHLY\n" + block("monthly", bd["monthly"]))
    else:
        parts.append("\nMONTHLY\nNo monthly sales during this period.")
    return "\n".join(parts)

__all__ = [
    "fetch_summary",
    "pull_numbers",
    "net_lines",
    "pull_breakdown",
    "headings_text",
    "breakdown_text",
    "build_headers",
]
