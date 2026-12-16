from app.audit import audit, check_plans, match_sources
from app.journal import Journal, read, record
from app.signals import parse_alert

BASE = 1797300000


def ev(src, pid, event, t, **kw):
    return {"src": src, "id": pid, "event": event, "time": t, "ts": BASE, **kw}


def full_plan(src, pid, t, stage="provisional"):
    return [ev(src, pid, "entry", t, stage=stage, plan_time=t, direction=1, symbol="X:BTCUSDT"),
            ev(src, pid, "open", t + 1, stage="final"), ev(src, pid, "tp1", t + 2, hits="tp1"),
            ev(src, pid, "exit", t + 3, reason="TP3 tamamlandı", hits="tp2,tp3")]


def test_clean_plans_pass_after_30():
    recs = [r for k in range(30) for r in full_plan("paper", f"P{k}", BASE * 1000 + k * 10)]
    rep = audit(recs, min_plans=30)
    assert rep["verdict"] == "GEÇTİ" and rep["plans"]["complete"] == {"paper": 30}
    assert audit(recs[:-4], min_plans=30)["verdict"].startswith("BEKLE")


def test_problems_stop_release():
    t = BASE * 1000
    dup_exit = full_plan("tv", "A", t) + [ev("tv", "A", "exit", t + 9, reason="Stop")]
    twice_tp = full_plan("tv", "B", t + 100) + [ev("tv", "B", "tp1", t + 102, hits="tp1")]
    no_open = [r for r in full_plan("tv", "C", t + 200) if r["event"] != "open"]
    orphan = [ev("tv", "D", "exit", t + 300, plan_time=t + 300)]
    rep = check_plans(dup_exit + twice_tp + no_open + orphan, journal_start=BASE)
    kinds = {(i["id"], i["issue"]) for i in rep["issues"]}
    assert ("A", "çift çıkış") in kinds and ("A", "çıkıştan sonra olay") in kinds
    assert ("B", "TP1 iki kez") in kinds
    assert ("C", "geçici girişin açılış kaydı yok") in kinds
    assert ("D", "girişi olmayan kayıt") in kinds
    assert audit(dup_exit)["verdict"] == "DURDUR"


def test_plans_started_before_journal_are_not_issues():
    rep = check_plans([ev("engine", "E", "exit", BASE * 1000, plan_time=(BASE - 7200) * 1000)], journal_start=BASE)
    assert rep["issues"] == [] and rep["before_journal"] == 1


def test_tv_and_engine_match_by_signal_bar_and_direction():
    t = BASE * 1000
    recs = [ev("paper", "BTCUSDT-60-1", "entry", t, plan_time=t, direction=1, symbol="BINANCE:BTCUSDT"),
            ev("engine", "BITCOIN-60-1", "entry", t, plan_time=t, direction=1, symbol="CTRADER:BITCOIN"),
            ev("paper", "BTCUSDT-60-1", "exit", t + 5, reason="Stop oldu"),
            ev("engine", "BITCOIN-60-1", "exit", t + 5, reason="TP3 tamamlandı"),
            ev("paper", "BTCUSDT-60-2", "entry", t + 3600_000, plan_time=t + 3600_000, direction=-1,
               symbol="BINANCE:BTCUSDT"),
            ev("engine", "BITCOIN-60-2", "entry", t + 3600_000, plan_time=t + 3600_000, direction=1,
               symbol="CTRADER:BITCOIN")]
    m = match_sources(recs, {"BTCUSDT": "BITCOIN"})
    assert m["compared"] and m["matched"] == 1 and len(m["tv_only"]) == 1 and len(m["engine_only"]) == 1
    assert m["exit_reason_diff"][0]["tv"] == "Stop oldu"


def test_journal_roundtrip(tmp_path):
    j = Journal(str(tmp_path))
    sig = parse_alert('{"v":"3.4","id":"BTCUSDT-60-1797343200","event":"open","stage":"final","symbol":"BINANCE:BTCUSDT",'
                      '"tf":"60","time":1797346800000,"plan_time":1797343200000,"dir":"LONG","entry":100,"sl":90,'
                      '"tp1":110,"tp2":120,"tp3":130}')
    j.add(sig, "paper")
    j.add(parse_alert('{"event":"test"}'), "paper")
    recs = read(j.path)
    assert len(recs) == 1 and recs[0]["src"] == "paper" and recs[0]["event"] == "open"
    assert recs[0]["plan_time"] == 1797343200000 and record(sig, "tv")["direction"] == 1
