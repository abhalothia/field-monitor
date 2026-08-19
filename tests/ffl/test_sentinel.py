from ffl.communications import sentinel


def test_classify_bands():
    assert sentinel._classify(0.1) == "bare/stressed"
    assert sentinel._classify(0.3) == "moderate vigor"
    assert sentinel._classify(0.5) == "healthy"
    assert sentinel._classify(0.7) == "dense/vigorous"


def test_not_configured_returns_none(monkeypatch):
    monkeypatch.delenv("SENTINEL_HUB_CLIENT_ID", raising=False)
    monkeypatch.delenv("SENTINEL_HUB_CLIENT_SECRET", raising=False)
    sentinel._token_cache["value"] = None
    assert sentinel.configured() is False
    assert sentinel.ndvi_for_point(28.0, 78.0) is None


def test_cdse_endpoint_selection(monkeypatch):
    monkeypatch.setenv("SENTINEL_HUB_ENDPOINT", "cdse")
    assert "dataspace.copernicus" in sentinel._urls()[0]
    monkeypatch.setenv("SENTINEL_HUB_ENDPOINT", "sentinel-hub")
    assert "services.sentinel-hub" in sentinel._urls()[0]
