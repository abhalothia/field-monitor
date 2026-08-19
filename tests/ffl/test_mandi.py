from ffl.communications import business_tools, mandi
from ffl.communications.persistence import create_communications_schema
from ffl.persistence.database import open_connection
from ffl.persistence.schema import create_schema


def _conn(tmp_path):
    conn = open_connection(str(tmp_path / "mandi.db"))
    create_schema(conn)
    create_communications_schema(conn)
    return conn


def test_mandi_degrades_gracefully_when_source_empty(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    monkeypatch.setattr(mandi, "_fetch", lambda district, commodity, timeout=8.0: [])
    assert mandi.price_summary_for_district(conn, "Aligarh") is None
    table = business_tools.mandi_price(conn, {})
    assert "No mandi paddy prices available" in table
    conn.close()


def test_mandi_caches_and_summarises(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    monkeypatch.setenv("FFL_DATAGOV_API_KEY", "test-key")  # enable the official feed path

    def fake_fetch(district, commodity, timeout=8.0):
        if "Basmati" not in commodity:
            return []
        from datetime import datetime, timezone
        today = datetime.now(timezone.utc).date().isoformat()
        return [{"market": "Khair", "variety": "1121", "min_price": "3800",
                 "max_price": "4200", "modal_price": "4000", "arrival_date": today}]

    monkeypatch.setattr(mandi, "_fetch", fake_fetch)
    summary = mandi.price_summary_for_district(conn, "Aligarh")
    assert summary and "4000" in summary and "Aligarh" in summary and "Khair" in summary
    # cached: a second call still returns it
    assert "4000" in (business_tools.mandi_price(conn, {"district": "Aligarh"}) or "")
    conn.close()
