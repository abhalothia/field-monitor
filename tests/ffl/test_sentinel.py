from ffl.communications import sentinel
from ffl.communications.persistence import create_communications_schema
from ffl.persistence.database import open_connection
from ffl.persistence.schema import create_schema


def _conn(tmp_path):
    conn = open_connection(str(tmp_path / "ndvi.db"))
    create_schema(conn)
    create_communications_schema(conn)
    return conn


def test_classify_bands():
    assert sentinel._classify(0.1) == "bare/stressed"
    assert sentinel._classify(0.3) == "moderate vigor"
    assert sentinel._classify(0.5) == "healthy"
    assert sentinel._classify(0.7) == "dense/vigorous"


def test_cdse_endpoint_selection(monkeypatch):
    monkeypatch.setenv("SENTINEL_HUB_ENDPOINT", "cdse")
    assert "dataspace.copernicus" in sentinel._urls()[0]
    monkeypatch.setenv("SENTINEL_HUB_ENDPOINT", "sentinel-hub")
    assert "services.sentinel-hub" in sentinel._urls()[0]


def test_hot_path_never_fetches(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    calls = []
    monkeypatch.setattr(sentinel, "ndvi_for_point", lambda *a, **k: calls.append(1) or None)
    # allow_fetch=False (the webhook default) must never hit Copernicus.
    assert sentinel.field_ndvi_summary(conn, "p1", allow_fetch=False) is None
    assert calls == []
    conn.close()


def test_cache_and_negative_cache(tmp_path):
    conn = _conn(tmp_path)
    sentinel._record_attempt(conn, "p1", (28.0, 78.0), {"ndvi_mean": 0.42, "ndvi_class": "healthy", "window_to": "2026-08-19"})
    s = sentinel.field_ndvi_summary(conn, "p1", allow_fetch=False)
    assert s and "0.42" in s and "healthy" in s
    # A later failed attempt defers retry but PRESERVES the last good value.
    sentinel._record_attempt(conn, "p1", (28.0, 78.0), None)
    row = sentinel._cache_row(conn, "p1")
    assert row["ndvi_mean"] == 0.42
    assert sentinel._attempted_recently(row) is True
    conn.close()
