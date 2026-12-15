"""TradingView'siz motor: gösterge hesapları, plan akışı ve cTrader döngüsü."""
import asyncio
import math
import random

from app.engine import ta
from app.engine.indicator import Bar, Params, run
from app.engine.runner import Engine, SymbolCfg, parse_symbols

H = 3600
T0 = 1_780_000_000 - 1_780_000_000 % (7 * 86400)  # hafta başına hizalı


def make_bars(n=2600, seed=7, step=H, t0=T0):
    """Rejim değiştiren rastgele yürüyüş: trendler, yataylar, hacim."""
    rnd = random.Random(seed)
    bars, px, drift = [], 100.0, 0.0
    for i in range(n):
        if i % 150 == 0:
            drift = rnd.choice([-0.25, -0.12, 0.0, 0.12, 0.25])
        o = px
        c = max(1.0, o + drift + rnd.gauss(0, 0.6))
        h = max(o, c) + abs(rnd.gauss(0, 0.35))
        l = min(o, c) - abs(rnd.gauss(0, 0.35))
        bars.append(Bar(t0 + i * step, o, h, l, c, 1000 + rnd.random() * 900 + (400 if abs(c - o) > 0.8 else 0)))
        px = c
    return bars


def agg(bars, size):
    out = []
    for b in bars:
        k = b.t - b.t % size
        if out and out[-1].t == k:
            x = out[-1]
            x.h, x.l, x.c, x.v = max(x.h, b.h), min(x.l, b.l), b.c, x.v + b.v
        else:
            out.append(Bar(k, b.o, b.h, b.l, b.c, b.v))
    return out


def htfs(bars):
    return [agg(bars, 4 * H)[:-1], agg(bars, 86400)[:-1], agg(bars, 7 * 86400)[:-1]]


# ── ta ──────────────────────────────────────────────────────────────────────
def test_ta_basics():
    assert ta.sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]
    r = ta.rma([1.0] * 5, 3)
    assert r[:2] == [None, None] and r[2:] == [1.0, 1.0, 1.0]
    assert ta.highest([1, 5, 2, 3], 2)[-1] == 3 and ta.lowest([4, 1, 2, 3], 3)[-1] == 1
    assert ta.pine_round(2.5) == 3 and ta.pine_round(-2.5) == -2


def test_pivots_reported_on_confirmation_bar():
    src = [1, 2, 5, 2, 1, 1, 1]
    ph = ta.pivots(src, 2, 2, True)
    assert ph[4] == 5  # tepe 2. mumda, 2 mum sonra onaylanır
    assert all(x is None for k, x in enumerate(ph) if k != 4)


# ── gösterge ───────────────────────────────────────────────────────────────
def test_run_emits_alternating_plans():
    bars = make_bars()
    res = run(bars, [], htfs(bars), 0.01, "crypto", Params(session=False))
    kinds = [e.kind for e in res.events if e.kind in ("entry", "exit")]
    assert kinds.count("entry") >= 3, "sentetik veride sinyal üretilmeli"
    # Plan açıkken yeni sinyal yok: giriş ve çıkış sırayla gelir
    for a, b in zip(kinds, kinds[1:]):
        assert a != b
    for e in res.events:
        if e.kind == "entry":
            assert e.dir in (1, -1)
            risk = (e.entry - e.sl) * e.dir
            assert risk > 0
            assert (e.tp1 - e.entry) * e.dir > 0 and (e.tp3 - e.tp2) * e.dir > 0
    assert res.last and "close" in res.last


def test_run_is_deterministic_and_causal():
    """Sonraki mumlar eklenince geçmiş olaylar değişmez (gelecek veriye bakmaz)."""
    bars = make_bars()
    full = run(bars, [], htfs(bars), 0.01, "crypto", Params(session=False))
    cut = bars[:2000]
    part = run(cut, [], htfs(cut), 0.01, "crypto", Params(session=False))
    key = lambda e: (e.kind, e.t, e.dir, round(e.entry or 0, 6))
    early = [key(e) for e in full.events if e.t <= cut[-1].t]
    assert early == [key(e) for e in part.events]


def test_session_filter_blocks_off_hours():
    bars = make_bars()
    p_on = run(bars, [], htfs(bars), 0.01, "nas", Params(session=True))
    for e in p_on.events:
        if e.kind == "entry":
            from app.engine.indicator import session_ok
            assert session_ok(e.t, "nas")


# ── döngü ──────────────────────────────────────────────────────────────────
class Info:
    id, digits = 1310, 2


class FakeTrader:
    def __init__(self, bars):
        self.ready = asyncio.Event()
        self.ready.set()
        self.src = {"H1": bars, "M5": [], "H4": agg(bars, 4 * H), "D1": agg(bars, 86400), "W1": agg(bars, 7 * 86400)}
        self.calls = 0

    async def symbol(self, name):
        return Info()

    async def trendbars(self, sid, period, frm, to):
        self.calls += 1
        return [(b.t, b.o, b.h, b.l, b.c, b.v) for b in self.src[period] if frm // 1000 <= b.t < to // 1000]


def test_parse_symbols():
    s = parse_symbols("BITCOIN:crypto, XAUUSD:other,#USNDAQ100:nas,")
    assert [(x.name, x.asset) for x in s] == [("BITCOIN", "crypto"), ("XAUUSD", "other"), ("#USNDAQ100", "nas")]


def test_engine_emits_only_fresh_last_bar_events():
    bars = make_bars()
    full = run(bars, [], htfs(bars), 0.01, "crypto", Params(session=False))
    ev = next(e for e in reversed(full.events) if e.kind == "entry" and e.t > bars[0].t + 1200 * H)
    k = next(i for i, b in enumerate(bars) if b.t == ev.t)
    visible = bars[:k + 2]  # sinyal mumu kapandı, bir sonraki mum açık
    got = []

    async def enqueue(sig):
        got.append(sig)

    async def go():
        eng = Engine(FakeTrader(visible), [SymbolCfg("BITCOIN", "crypto")], enqueue,
                     params=Params(session=False), window=5000)
        eng.pause = 0
        now = ev.t + H + 30
        first = await eng.check(eng.symbols[0], now)
        again = await eng.check(eng.symbols[0], now + 20)
        return eng, first, again

    eng, first, again = asyncio.run(go())
    assert again == []  # aynı mum iki kez işlenmez
    entries = [s for s in first if s.event == "entry"]
    assert len(entries) == 1 and got == first
    s = entries[0]
    assert s.native and s.ticker == "BITCOIN" and s.tf == "60"
    assert s.direction == ev.dir and math.isclose(s.entry, ev.entry) and math.isclose(s.sl, ev.sl)
    assert s.id == f"BITCOIN-60-{ev.plan_t}"
    assert "BITCOIN" in eng.status


def test_engine_skips_stale_signal_after_restart():
    bars = make_bars()
    full = run(bars, [], htfs(bars), 0.01, "crypto", Params(session=False))
    ev = next(e for e in reversed(full.events) if e.kind == "entry" and e.t > bars[0].t + 1200 * H)
    k = next(i for i, b in enumerate(bars) if b.t == ev.t)
    got = []

    async def enqueue(sig):
        got.append(sig)

    async def go():
        eng = Engine(FakeTrader(bars[:k + 2]), [SymbolCfg("BITCOIN", "crypto")], enqueue,
                     params=Params(session=False), window=5000, max_age=900)
        eng.pause = 0
        return await eng.check(eng.symbols[0], ev.t + H + 1800)  # kapanıştan 30 dk sonra

    assert asyncio.run(go()) == [] and got == []
