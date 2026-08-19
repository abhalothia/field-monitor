"""Sentinel-2 NDVI (crop vigor from space) per farmer field, savvy-cached.

NDVI costs Sentinel Hub processing units and the satellite only revisits every
~5 days, so we cache one value per field (``field_ndvi``) and refresh at most
weekly. Values are fetched on demand from the farmer's GPS point, never on every
message. Uses the free Copernicus Data Space (CDSE) OAuth credentials
(``SENTINEL_HUB_CLIENT_ID`` / ``SENTINEL_HUB_CLIENT_SECRET``,
``SENTINEL_HUB_ENDPOINT=cdse``).
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx


CDSE_TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
CDSE_STATS_URL = "https://sh.dataspace.copernicus.eu/api/v1/statistics"
SH_TOKEN_URL = "https://services.sentinel-hub.com/auth/realms/main/protocol/openid-connect/token"
SH_STATS_URL = "https://services.sentinel-hub.com/api/v1/statistics"
REFRESH_DAYS = 7
_HALF_BOX = 0.0009  # ~100 m box around the point

_EVALSCRIPT = (
    "//VERSION=3\n"
    "function setup(){return{input:[{bands:[\"B04\",\"B08\",\"dataMask\"]}],"
    "output:[{id:\"ndvi\",bands:1},{id:\"dataMask\",bands:1}]}}\n"
    "function evaluatePixel(s){let n=(s.B08-s.B04)/(s.B08+s.B04);"
    "return{ndvi:[n],dataMask:[s.dataMask]}}"
)

# module-level token cache (reused within a warm instance)
_token_cache: dict = {"value": None, "expires": 0.0}


def configured() -> bool:
    return bool(os.environ.get("SENTINEL_HUB_CLIENT_ID") and os.environ.get("SENTINEL_HUB_CLIENT_SECRET"))


def _urls() -> tuple:
    return (CDSE_TOKEN_URL, CDSE_STATS_URL) if os.environ.get("SENTINEL_HUB_ENDPOINT") == "cdse" else (SH_TOKEN_URL, SH_STATS_URL)


def _token(timeout: float = 20.0) -> Optional[str]:
    if _token_cache["value"] and _token_cache["expires"] > time.time() + 30:
        return _token_cache["value"]
    if not configured():
        return None
    token_url, _ = _urls()
    try:
        r = httpx.post(
            token_url,
            data={"grant_type": "client_credentials",
                  "client_id": os.environ["SENTINEL_HUB_CLIENT_ID"],
                  "client_secret": os.environ["SENTINEL_HUB_CLIENT_SECRET"]},
            headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "AgroCEO/1.0"},
            timeout=timeout,
        )
        if r.status_code != 200:
            return None
        body = r.json()
    except Exception:
        return None
    _token_cache["value"] = body.get("access_token")
    _token_cache["expires"] = time.time() + int(body.get("expires_in", 600))
    return _token_cache["value"]


def _classify(ndvi: float) -> str:
    if ndvi < 0.2:
        return "bare/stressed"
    if ndvi < 0.4:
        return "moderate vigor"
    if ndvi < 0.6:
        return "healthy"
    return "dense/vigorous"


def ndvi_for_point(latitude: float, longitude: float, timeout: float = 45.0) -> Optional[dict]:
    token = _token()
    if token is None:
        return None
    _, stats_url = _urls()
    to = datetime.now(timezone.utc)
    frm = to - timedelta(days=40)
    body = {
        "input": {
            "bounds": {"bbox": [longitude - _HALF_BOX, latitude - _HALF_BOX, longitude + _HALF_BOX, latitude + _HALF_BOX],
                       "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}},
            "data": [{"type": "sentinel-2-l2a", "dataFilter": {"mosaickingOrder": "leastCC"}}],
        },
        "aggregation": {
            "timeRange": {"from": frm.strftime("%Y-%m-%dT00:00:00Z"), "to": to.strftime("%Y-%m-%dT00:00:00Z")},
            "aggregationInterval": {"of": "P40D"}, "evalscript": _EVALSCRIPT, "resx": 10, "resy": 10,
        },
        "calculations": {"ndvi": {"statistics": {"default": {}}}},
    }
    try:
        r = httpx.post(stats_url, json=body,
                       headers={"Authorization": "Bearer " + token, "Content-Type": "application/json", "User-Agent": "AgroCEO/1.0"},
                       timeout=timeout)
        if r.status_code != 200:
            return None
        stats = r.json()["data"][0]["outputs"]["ndvi"]["bands"]["B0"]["stats"]
        mean = stats.get("mean")
    except Exception:
        return None
    if mean is None:
        return None
    return {"ndvi_mean": round(float(mean), 3), "ndvi_class": _classify(float(mean)), "window_to": to.date().isoformat()}


def _field_point(conn, party_id: str) -> Optional[tuple]:
    try:
        row = conn.execute(
            "SELECT latitude, longitude FROM trackwick_location_observations "
            "WHERE party_id = ? AND latitude IS NOT NULL ORDER BY observed_at DESC LIMIT 1",
            (party_id,),
        ).fetchone()
        if row is None:
            row = conn.execute(
                "SELECT l.latitude, l.longitude FROM trackwick_location_observations l "
                "JOIN trackwick_registrations r ON r.id = l.registration_id "
                "WHERE r.farmer_party_id = ? AND l.latitude IS NOT NULL LIMIT 1",
                (party_id,),
            ).fetchone()
        return (row["latitude"], row["longitude"]) if row else None
    except Exception:
        return None


def _cache_row(conn, party_id: str):
    try:
        return conn.execute(
            "SELECT ndvi_mean, ndvi_class, window_to, fetched_at FROM field_ndvi WHERE party_id = ?",
            (party_id,),
        ).fetchone()
    except Exception:
        return None


def _attempted_recently(row) -> bool:
    if not row or not row["fetched_at"]:
        return False
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(row["fetched_at"])) < timedelta(days=REFRESH_DAYS)
    except Exception:
        return False


def _format(row) -> Optional[str]:
    if not row or row["ndvi_mean"] is None:
        return None
    return f"Satellite crop vigor (NDVI) {row['ndvi_mean']} — {row['ndvi_class']} (Sentinel-2, ~{row['window_to']})."


def _record_attempt(conn, party_id: str, point: tuple, result: Optional[dict]) -> None:
    """Cache the result, or — on failure/no imagery — just defer the next attempt
    for a week while preserving any prior good value. Prevents hammering CDSE."""
    now = datetime.now(timezone.utc).isoformat()
    try:
        if result:
            conn.execute(
                "INSERT INTO field_ndvi (party_id, latitude, longitude, ndvi_mean, ndvi_class, window_to, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (party_id) DO UPDATE SET "
                "latitude = excluded.latitude, longitude = excluded.longitude, ndvi_mean = excluded.ndvi_mean, "
                "ndvi_class = excluded.ndvi_class, window_to = excluded.window_to, fetched_at = excluded.fetched_at",
                (party_id, point[0], point[1], result["ndvi_mean"], result["ndvi_class"], result["window_to"], now),
            )
        else:
            # Negative cache: bump fetched_at (defer retry), keep any old ndvi_mean.
            conn.execute(
                "INSERT INTO field_ndvi (party_id, latitude, longitude, ndvi_mean, ndvi_class, window_to, fetched_at) "
                "VALUES (?, ?, ?, NULL, NULL, NULL, ?) ON CONFLICT (party_id) DO UPDATE SET fetched_at = excluded.fetched_at",
                (party_id, point[0], point[1], now),
            )
        conn.commit()
    except Exception:
        pass


def field_ndvi_summary(conn, party_id: str, allow_fetch: bool = False) -> Optional[str]:
    """Cached NDVI for a farmer's field.

    Hot path (webhook) calls with allow_fetch=False — it only READS the cache and
    never touches Copernicus. A fresh reading appears once the field has been
    warmed (by the crop_satellite tool on explicit ask, or the batch warmer).
    """
    if not party_id:
        return None
    row = _cache_row(conn, party_id)
    if _attempted_recently(row) or not allow_fetch:
        return _format(row)
    point = _field_point(conn, party_id)
    if point is None:
        return _format(row)
    result = ndvi_for_point(point[0], point[1])
    _record_attempt(conn, party_id, point, result)
    return _format(result if result else row)


def refresh_stale_fields(conn, limit: int = 25, delay_seconds: Optional[float] = None) -> int:
    """Controlled batch warmer (for a weekly cron), hard-capped and SPACED OUT.

    Warms up to `limit` farmer fields whose NDVI cache is missing or older than a
    week, sleeping between each fetch so we never burst Copernicus (all calls in
    the same second). Delay is configurable via FFL_SENTINEL_FETCH_DELAY_SECONDS
    (default 2s). Returns the number fetched.
    """
    limit = max(1, min(int(limit), 200))
    if delay_seconds is None:
        try:
            delay_seconds = float(os.environ.get("FFL_SENTINEL_FETCH_DELAY_SECONDS", "2"))
        except Exception:
            delay_seconds = 2.0
    cutoff = (datetime.now(timezone.utc) - timedelta(days=REFRESH_DAYS)).isoformat()
    try:
        rows = conn.execute(
            "SELECT DISTINCT l.party_id AS pid FROM trackwick_location_observations l "
            "LEFT JOIN field_ndvi f ON f.party_id = l.party_id "
            "WHERE l.party_id IS NOT NULL AND l.latitude IS NOT NULL "
            "AND (f.party_id IS NULL OR f.fetched_at < ?) LIMIT ?",
            (cutoff, limit),
        ).fetchall()
    except Exception:
        return 0
    done = 0
    for index, r in enumerate(rows):
        pid = r["pid"]
        point = _field_point(conn, pid)
        if point is None:
            continue
        _record_attempt(conn, pid, point, ndvi_for_point(point[0], point[1]))
        done += 1
        # Space the calls: never fire the whole batch in one instant.
        if delay_seconds > 0 and index < len(rows) - 1:
            time.sleep(delay_seconds)
    return done
