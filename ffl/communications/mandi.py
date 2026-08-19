"""Daily mandi (market) prices from data.gov.in (Agmarknet), served without noise.

One clean line per farmer — their district's paddy rate today. Prices are cached
in ``mandi_prices`` and refreshed at most once/day per district, so the webhook
path stays fast and the flaky upstream never blocks a reply.

Config: ``FFL_DATAGOV_API_KEY`` (free key from data.gov.in). Falls back to the
public sample key, which is rate-limited — fine for a demo, not production.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx


RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"
SAMPLE_KEY = "579b464db66ec23bdd000001cdd3946e44ce4aad7209ff7b23ac571b"
STATE = "Uttar Pradesh"
# Fortune grows basmati (PB1/1718); keep common as a fallback reference.
COMMODITIES = ("Paddy(Dhan)(Basmati)", "Paddy(Dhan)(Common)")


def _api_key() -> str:
    return (os.environ.get("FFL_DATAGOV_API_KEY") or "").strip() or SAMPLE_KEY


def _to_int(value: Any) -> Optional[int]:
    try:
        return int(round(float(value)))
    except Exception:
        return None


def _fetch(district: str, commodity: str, timeout: float = 8.0) -> List[Dict[str, Any]]:
    params = {
        "api-key": _api_key(), "format": "json", "limit": "50",
        "filters[state]": STATE, "filters[district]": district, "filters[commodity]": commodity,
    }
    try:
        # data.gov.in hangs on requests without a User-Agent header.
        r = httpx.get(
            f"https://api.data.gov.in/resource/{RESOURCE_ID}", params=params,
            headers={"User-Agent": "AgroCEO/1.0"}, timeout=timeout,
        )
        if r.status_code != 200:
            return []
        return r.json().get("records", []) or []
    except Exception:
        return []


def refresh_district(conn, district: str) -> int:
    """Fetch + cache today's prices for one district. Returns rows stored."""
    stored = 0
    now = datetime.now(timezone.utc).isoformat()
    for commodity in COMMODITIES:
        for rec in _fetch(district, commodity):
            try:
                conn.execute(
                    "INSERT INTO mandi_prices "
                    "(id, state, district, market, commodity, variety, min_price, max_price, modal_price, arrival_date, fetched_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (state, district, market, commodity, arrival_date) DO UPDATE SET "
                    "min_price = excluded.min_price, max_price = excluded.max_price, "
                    "modal_price = excluded.modal_price, fetched_at = excluded.fetched_at",
                    (str(uuid.uuid4()), STATE, district, rec.get("market") or "?", commodity,
                     rec.get("variety"), _to_int(rec.get("min_price")), _to_int(rec.get("max_price")),
                     _to_int(rec.get("modal_price")), rec.get("arrival_date") or now[:10], now),
                )
                stored += 1
            except Exception:
                continue
    if stored:
        conn.commit()
    return stored


def _cached_today(conn, district: str) -> List[Dict[str, Any]]:
    try:
        rows = conn.execute(
            "SELECT market, commodity, variety, min_price, max_price, modal_price, arrival_date "
            "FROM mandi_prices WHERE district = ? ORDER BY fetched_at DESC LIMIT 20",
            (district,),
        ).fetchall()
    except Exception:
        return []
    return [dict(r) for r in rows]


def price_summary_for_district(conn, district: str) -> Optional[str]:
    """One clean line: today's basmati paddy rate at the district's mandi(s)."""
    if not district:
        return None
    today = datetime.now(timezone.utc).date().isoformat()
    rows = _cached_today(conn, district)
    fresh = [r for r in rows if str(r.get("fetched_at", ""))[:10] == today] if rows else []
    if not any(str(r.get("arrival_date", ""))[:10] == today for r in rows):
        # Stale or empty for today — refresh once, then re-read.
        refresh_district(conn, district)
        rows = _cached_today(conn, district)
    if not rows:
        return None

    def best(commodity_key: str) -> Optional[Dict[str, Any]]:
        cands = [r for r in rows if commodity_key in (r.get("commodity") or "")]
        cands = [r for r in cands if r.get("modal_price")]
        return sorted(cands, key=lambda r: r.get("modal_price") or 0, reverse=True)[0] if cands else None

    row = best("Basmati") or best("Common")
    if row is None:
        return None
    kind = "Basmati" if "Basmati" in (row.get("commodity") or "") else "paddy"
    date = str(row.get("arrival_date", ""))[:10]
    lo, hi, modal = row.get("min_price"), row.get("max_price"), row.get("modal_price")
    span = f" (₹{lo}–₹{hi})" if lo and hi else ""
    return f"{district} mandi — {kind} paddy modal ₹{modal}/quintal{span} at {row.get('market')} ({date})."


def owner_price_table(conn, districts: List[str]) -> str:
    lines = ["Today's mandi paddy rates (₹/quintal, modal):"]
    got = 0
    for d in districts:
        summary = price_summary_for_district(conn, d)
        if summary:
            lines.append("- " + summary)
            got += 1
    if not got:
        return "No mandi paddy prices available right now (paddy may be out of season, or the data source is unavailable)."
    return "\n".join(lines)
