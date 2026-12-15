from app.config import load_settings


def test_placeholder_credentials_count_as_missing(monkeypatch):
    monkeypatch.setenv("CTRADER_CLIENT_ID", "BURAYA_YAPISTIR")
    monkeypatch.setenv("CTRADER_CLIENT_SECRET", " BURAYA_YAPISTIR ")
    s = load_settings()
    assert s.client_id == "" and s.client_secret == "" and not s.ctrader_ready
    assert any("cTrader" in p for p in s.problems() if "ENGINE" in p)


def test_real_credentials_are_kept(monkeypatch):
    monkeypatch.setenv("CTRADER_CLIENT_ID", "12345_abcDEF")
    monkeypatch.setenv("CTRADER_CLIENT_SECRET", "s3cr3t")
    s = load_settings()
    assert s.client_id == "12345_abcDEF" and s.ctrader_ready
