"""Daily mandi (market) prices from data.gov.in (Agmarknet), served without noise.

One clean line per farmer — their district's paddy rate today. Prices are cached
in ``mandi_prices`` and refreshed at most once/day per district, so the webhook
path stays fast and the flaky upstream never blocks a reply.

Config: ``FFL_DATAGOV_API_KEY`` (free key from data.gov.in). Falls back to the
public sample key, which is rate-limited — fine for a demo, not production.
"""

from __future__ import annotations

import os
import re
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


def _grounded_summary(district: str, timeout: float = 25.0) -> Optional[Dict[str, str]]:
    """Web-grounded mandi price via Gemini Google Search (no data.gov.in key needed).

    Asks for only the price figure and parses it ourselves, so the reply carries a
    clean, sanity-checked number — never the model's rough/garbled prose or date.
    """
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    model = os.environ.get("FFL_AUTO_REPLY_AI_MODEL") or "gemini-2.5-flash"
    question = (
        f"What is the current mandi (market) price of Basmati paddy (dhan) in {district} "
        "district, Uttar Pradesh, India, in rupees per quintal? Reply with ONLY the single most "
        "representative modal price as a plain number of rupees per quintal (for example '3200'), "
        "and nothing else. If you cannot find a price, reply exactly 'NO DATA'."
    )
    body = {
        "contents": [{"role": "user", "parts": [{"text": question}]}],
        "tools": [{"google_search": {}}],
        # gemini-2.5-flash spends output tokens on reasoning; a small cap truncates the answer.
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 1200},
    }
    try:
        r = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
            json=body, headers={"User-Agent": "AgroCEO/1.0"}, timeout=timeout,
        )
        if r.status_code != 200:
            return None
        cand = r.json()["candidates"][0]
        text = "".join(p.get("text", "") for p in cand["content"]["parts"]).strip()
        meta = cand.get("groundingMetadata", {})
        source = None
        for c in (meta.get("groundingChunks", []) or []):
            web = c.get("web", {})
            source = web.get("title") or web.get("uri")
            if source:
                break
    except Exception:
        return None
    if not text or "no data" in text.lower():
        return None
    # Parse a plausible paddy price (₹1,000–₹9,000/quintal); ignore years/ids.
    candidates = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]{2,}", text)]
    prices = [n for n in candidates if 1000 <= n <= 9000]
    if not prices:
        return None
    return {"summary": f"basmati paddy ≈ ₹{prices[0]:,}/quintal", "source": source or "public web"}


def _web_cached(conn, district: str) -> Optional[str]:
    today = datetime.now(timezone.utc).date().isoformat()
    try:
        row = conn.execute(
            "SELECT summary, source, fetched_date FROM mandi_web_cache WHERE district = ?",
            (district,),
        ).fetchone()
    except Exception:
        return None
    if row and str(row["fetched_date"]) == today:
        src = f" (via {row['source']}, approximate — confirm at your mandi)" if row["source"] else " (approximate)"
        return f"{district}: {row['summary']}{src}"
    return None


def _refresh_web(conn, district: str) -> Optional[str]:
    grounded = _grounded_summary(district)
    if not grounded:
        return None
    today = datetime.now(timezone.utc).date().isoformat()
    try:
        conn.execute(
            "INSERT INTO mandi_web_cache (district, summary, source, fetched_date) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (district) DO UPDATE SET summary = excluded.summary, source = excluded.source, fetched_date = excluded.fetched_date",
            (district, grounded["summary"], grounded["source"], today),
        )
        conn.commit()
    except Exception:
        pass
    src = f" (via {grounded['source']}, approximate — confirm at your mandi)" if grounded["source"] else " (approximate)"
    return f"{district}: {grounded['summary']}{src}"


def price_summary_for_district(conn, district: str) -> Optional[str]:
    """One clean line: today's basmati paddy rate at the district's mandi(s).

    Prefers the official data.gov.in feed (when FFL_DATAGOV_API_KEY is set);
    falls back to a Gemini web-grounded, clearly-approximate summary.
    """
    if not district:
        return None
    today = datetime.now(timezone.utc).date().isoformat()
    have_key = bool((os.environ.get("FFL_DATAGOV_API_KEY") or "").strip())
    rows = _cached_today(conn, district)
    if have_key and not any(str(r.get("arrival_date", ""))[:10] == today for r in rows):
        # Stale or empty for today — refresh the official feed once, then re-read.
        refresh_district(conn, district)
        rows = _cached_today(conn, district)
    if not rows:
        # No official data (or no key) — use the web-grounded fallback, cached daily.
        return _web_cached(conn, district) or _refresh_web(conn, district)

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
