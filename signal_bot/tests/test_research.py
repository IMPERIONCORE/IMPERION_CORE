import os

from app.engine.indicator import Params, run
from app.signals import parse_alert
from research.backtest import Trade, metrics
from research.data import htfs_from, load_csv, save_csv
from research.parity import compare
from research.stats import bootstrap_decision, folds, weekly
from tests.golden import FIX

T0 = 1767225600  # 2026-01-01 UTC


def tr(t, r):
    return Trade(t, t + 3600, 1, r, "", 1, 1 if r > 0 else 0)


def test_folds_12_3_3():
    end = T0 + 400 * 86400 * 2
    fs = folds(T0, end)
    assert fs and all(t1 > t0 > d0 for d0, t0, t1 in fs)
    assert fs[1][0] > fs[0][0] and (fs[0][1] - fs[0][0]) > 330 * 86400


def test_weekly_and_bootstrap_rules():
    ref = [tr(T0 + k * 7 * 86400, 1.0) for k in range(20)]
    same = bootstrap_decision(ref, ref, T0, T0 + 20 * 7 * 86400, iters=500)
    assert same.lo == same.hi == 0 and same.verdict.startswith("ERTELE")
    better = [tr(t.plan_t, 2.0) for t in ref]
    assert bootstrap_decision(ref, better, T0, T0 + 20 * 7 * 86400, iters=500).verdict.startswith("KABUL")
    worse_dd = [tr(t.plan_t, 3.0 if k % 2 else -1.5) for k, t in enumerate(ref)]
    dec = bootstrap_decision(ref, worse_dd, T0, T0 + 20 * 7 * 86400, iters=500)
    assert dec.verdict.startswith(("REDDET", "ERTELE"))
    assert sum(weekly(ref, T0, T0 + 20 * 7 * 86400)) == 20


def test_metrics_drawdown_and_streak():
    m = metrics([tr(T0, 3), tr(T0 + 1, -1), tr(T0 + 2, -1), tr(T0 + 3, 3)])
    assert m.total == 4 and m.max_dd == 2 and m.loss_streak == 2 and m.pf == 3.0


def test_parity_tool_against_itself():
    bars = load_csv(os.path.join(FIX, "btc_h1.csv.gz"))[:3000]
    res = run(bars, [], htfs_from(bars), 0.01, "crypto", Params())
    tv = {e.t: e.dir for e in res.events if e.kind == "entry"}
    r = compare(bars, tv, "crypto", 0.01, warmup=0)
    assert r["rate"] == 1.0 and r["match"] == len(tv) > 0


def test_csv_roundtrip(tmp_path):
    bars = load_csv(os.path.join(FIX, "xau_h1.csv.gz"))[:50]
    p = str(tmp_path / "x.csv")
    save_csv(p, bars)
    assert [(b.t, b.c) for b in load_csv(p)] == [(b.t, b.c) for b in bars]


def test_v34_alert_fields_parse():
    s = parse_alert('{"v":"3.4","id":"BTCUSDT-60-1797343200","seq":12,"plan_time":1797343200000,"event":"exit",'
                    '"stage":"-","symbol":"BINANCE:BTCUSDT","tf":"60","time":1797350400000,"dir":"SHORT",'
                    '"model":"E • Uç takip 25/25/50","entry":45500.5,"sl":46100.5,"tp1":44900.5,"tp2":44300.5,'
                    '"tp3":43700.5,"remaining":0.00,"reached":3,"hits":"tp2,tp3","reason":"TP3 tamamlandı",'
                    '"gap_fill":false,"ambiguous":false,"tags":"wick,fvg_touch,bad","trend_age":18,"trend_med":26.5,'
                    '"dvol":-0.41,"cand_n":3,"src_bar":"fp","src_20":"sub","src_prof":"fp","delta_bypass":false,'
                    '"r_gross":1.9,"r_net":null}')
    assert s.model_code == "E" and s.hit_list == ["tp2", "tp3"] and s.tags == "wick,fvg_touch"
    assert s.plan_time == 1797343200000 and s.trend_med == 26.5 and s.src_20 == "sub" and s.cand_n == 3
    assert s.key == "BTCUSDT-60-1797343200|exit|1797350400000"
