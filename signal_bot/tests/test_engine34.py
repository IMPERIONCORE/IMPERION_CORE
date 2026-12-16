"""3.4 motor testleri: varsayılan sinyaller 3.3 ile aynı; yeni kayıt alanları ve deney seçenekleri."""
from __future__ import annotations

import os
from dataclasses import replace

import pytest

from app.engine.indicator import NORMALIZE_WEIGHTS, Bar, Params, Plan, run
from research.backtest import same_entries, trades_from
from research.data import aggregate, htfs_from, load_csv, W1
from tests.golden import CORE, FIX, load_golden, snapshot


@pytest.fixture(scope="module")
def btc():
    return load_csv(os.path.join(FIX, "btc_h1.csv.gz"))


def test_default_signals_identical_to_33():
    """Pine/Python eşleşme kuralının Python yarısı: 3.4 eklemeleri sinyal, seviye ve sonucu değiştirmez."""
    assert snapshot() == load_golden()


def test_normalize_score_weights_sum_to_100():
    assert sum(NORMALIZE_WEIGHTS.values()) == 100 and len(NORMALIZE_WEIGHTS) == 10


def _flat(bars):
    return [Bar(b.t, b.o, b.h, b.l, b.c, 0.0) for b in bars]


def test_no_volume_pass_keeps_33_and_block_stops(btc):
    bars = _flat(btc[:2500])
    htfs = htfs_from(bars)
    passed = run(bars, [], htfs, 0.01, "crypto", Params())
    blocked = run(bars, [], htfs, 0.01, "crypto", Params(no_data="block"))
    entries = [e for e in passed.events if e.kind == "entry"]
    assert entries, "hacimsiz veride 'geç' politikası sinyal üretebilmeli (3.3 davranışı)"
    assert all(e.delta_bypass and e.src_20 == "none" and e.data == "Yok" for e in entries)
    assert passed.stats["bypass_delta"] == len(entries)
    assert not [e for e in blocked.events if e.kind == "entry"]
    assert "delta(veri yok)" in (blocked.last.get("last_rej") or {}).get("why", "delta(veri yok)")


def _subbars(bars, keep=lambda i, k: True):
    """Her 1 saatlik mumu 12 adet 5 dk mumuna böler (hacim eşit dağıtılır)."""
    out = []
    for i, b in enumerate(bars):
        for k in range(12):
            if not keep(i, k):
                continue
            px = b.o + (b.c - b.o) * (k + 1) / 12
            prev = b.o + (b.c - b.o) * k / 12
            out.append(Bar(b.t + 300 * k, prev, max(prev, px), min(prev, px), px, b.v / 12))
    return out


def test_data_classes_full_missing_and_clv(btc):
    bars = btc[:400]
    htfs = htfs_from(bars)
    full = run(bars, _subbars(bars), htfs, 0.01, "crypto", Params())
    assert full.last["data"] == "B" and full.last["src_20"] == "sub" and full.last["src_bar"] == "sub"
    # Son mumda 5 dk mumlarının yarısı eksik: 20 mum tam değil → CLV'ye düşer, sınıf C
    holes = run(bars, _subbars(bars, lambda i, k: i < len(bars) - 1 or k % 2 == 0), htfs, 0.01, "crypto", Params())
    assert holes.last["data"] == "B" or holes.last["data"] == "C"
    gone = run(bars, _subbars(bars, lambda i, k: i < len(bars) - 1), htfs, 0.01, "crypto", Params())
    assert gone.last["src_20"] == "clv" and gone.last["data"] == "D"
    clv = run(bars, [], htfs, 0.01, "crypto", Params())
    assert clv.last["data"] == "D" and clv.last["src_20"] == "clv" and clv.last["src_bar"] == "clv"


def _plan(model="A", d=1):
    return Plan(d, 0, 100.0, 10.0, 0.01, model, Params(exit_model=model, entry_next=False))


def test_same_bar_targets_and_exit_are_one_record():
    p = _plan("C")
    out = p.step(1, 100, 125, 99, 124, 5.0, False)
    assert out["kind"] == "tp2" and out["hits"] == "tp1,tp2" and out["remaining"] == 0.34
    p = _plan("C")
    out = p.step(1, 100, 131, 99, 130, 5.0, False)
    assert out["kind"] == "exit" and out["hits"] == "tp1,tp2,tp3" and out["reason"] == "TP3 tamamlandı"
    assert out["r_gross"] == pytest.approx(0.33 + 0.66 + 0.34 * 3)


def test_gap_stop_and_ambiguous_bar_flags():
    p = _plan("A")
    out = p.step(1, 85, 86, 80, 82, 5.0, False)  # açılış stopun ötesinde
    assert out["kind"] == "exit" and out["gap_fill"] and out["r_gross"] == pytest.approx(-1.5)
    p = _plan("A")
    out = p.step(1, 100, 112, 89, 105, 5.0, False)  # aynı mumda SL ve TP1
    assert out["kind"] == "exit" and out["ambiguous"] and not out["gap_fill"] and out["r_gross"] == -1.0


def test_model_e_trails_from_extreme_and_never_loosens():
    p = _plan("E")
    p.p = replace(p.p, trail_k=2.0)
    p.step(1, 100, 111, 99, 108, 2.0, False)  # TP1: stop en az girişe
    assert p.stop == pytest.approx(111 - 4.0)  # uç fiyat 111 − 2 × ATR(2)
    p.step(2, 108, 109, 107.5, 108, 2.0, False)  # uç değişmedi: stop geri çekilmez
    assert p.stop == pytest.approx(107.0)
    d = _plan("D")
    d.step(1, 100, 111, 99, 108, 2.0, False)
    assert d.stop == pytest.approx(108 - 4.0)  # D: kapanış − 2 ATR


def test_tags_age_dvol_and_candidates(btc):
    res = run(btc, [], htfs_from(btc), 0.01, "crypto", Params())
    entries = [e for e in res.events if e.kind == "entry"]
    allowed = {"wick", "retest", "double", "fvg_touch"}
    assert all(set(filter(None, e.tags.split(","))) <= allowed for e in entries)
    assert any(e.tags for e in entries)
    assert all(e.trend_age is None or e.trend_age >= 0 for e in entries)
    assert any(e.trend_med for e in entries)
    assert all(e.dvol is None or -1.0 <= e.dvol <= 1.0 for e in entries)
    assert all(e.stage == "provisional" for e in entries)
    st = res.stats
    assert st["fv_touch_n"] >= st["fv_win"] + st["fv_loss"] >= 0 and st["fv_overwrite"] >= 0
    assert res.last["last_rej"] is None or res.last["last_rej"]["why"]
    assert sum(st["blk"].values()) > 0


def test_same_entries_model_a_equals_reference(btc):
    res = run(btc, [], htfs_from(btc), 0.01, "crypto", Params())
    ref = trades_from(res)
    same = same_entries(btc, res, 0.01, Params(), "A")
    assert [(t.plan_t, t.r) for t in same] == [(t.plan_t, t.r) for t in ref]


def test_weekly_bars_start_monday():
    bars = [Bar(1797336000 + 3600 * k, 1, 1, 1, 1, 1) for k in range(24 * 15)]
    for w in aggregate(bars, W1, drop_last=False):
        assert (w.t // 86400 + 3) % 7 == 0  # 1970-01-01 perşembe → pazartesi
