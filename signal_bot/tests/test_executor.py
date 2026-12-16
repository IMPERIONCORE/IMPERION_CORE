import asyncio

import pytest

from app.config import Settings
from app.ctrader.trader import Fill, SymbolInfo
from app.executor import Executor
from app.signals import parse_alert
from app.store import Store


class FakeTelegram:
    def __init__(self):
        self.sent = []

    async def send(self, text):
        self.sent.append(text)
        return True


class _TD:
    def __init__(self, volume, label="IMPERION", comment=""):
        self.volume, self.label, self.comment = volume, label, comment


class FakePos:
    def __init__(self, pid, volume, sl, tp):
        self.positionId, self.tradeData = pid, _TD(volume)
        self.stopLoss, self.takeProfit = sl, tp

    def HasField(self, f):
        return getattr(self, f) is not None


class FakeTrader:
    deposit_asset_id = 15

    def __init__(self, fill_price=45480.0, balance=10000.0):
        self.fill_price, self.bal = fill_price, balance
        self.orders, self.closes, self.amends = [], [], []
        self.pos = {}

    async def symbol(self, name):
        return SymbolInfo(id=1310, name=name, digits=2, lot_size=100, step_volume=1, min_volume=1,
                          max_volume=100000, quote_asset_id=15)

    async def balance(self):
        return self.bal

    async def positions(self):
        return list(self.pos.values())

    async def find_position(self, pid):
        return self.pos.get(pid)

    async def market_order(self, sym, direction, volume, rel_sl, rel_tp, comment, client_order_id):
        self.orders.append(dict(direction=direction, volume=volume, rel_sl=rel_sl, rel_tp=rel_tp,
                                comment=comment, coid=client_order_id))
        sl = self.fill_price - direction * rel_sl / 100000
        tp = self.fill_price + direction * rel_tp / 100000
        self.pos[777] = FakePos(777, volume, sl, tp)
        return Fill(777, self.fill_price, volume, sl, tp)

    async def close_position(self, pid, volume):
        self.closes.append((pid, volume))
        p = self.pos[pid]
        p.tradeData.volume -= volume
        if p.tradeData.volume <= 0:
            del self.pos[pid]

    async def amend_sltp(self, pid, sl, tp):
        self.amends.append((pid, sl, tp))
        self.pos[pid].stopLoss = sl


def _sig(event, model="C • Dengeli 33/33/34", sl=46100.5, extra=""):
    return parse_alert(
        '{"id":"BTCUSDT-60-5","event":"%s","symbol":"BINANCE:BTCUSDT","tf":"60","time":%d,"dir":"SHORT",'
        '"model":"%s","setup":"OB","regime":"Güçlü düşüş","score":72,"data":"B","entry":45500.5,"sl":%s,'
        '"tp1":44900.5,"tp2":44300.5,"tp3":43700.5,"remaining":1,"reason":"%s","r_gross":%s,"r_net":null}'
        % (event, {"entry": 1, "tp1": 2, "tp2": 3, "exit": 4}[event], model, sl,
           "TP3" if event == "exit" else "signal", "3.0" if event == "exit" else "null"))


@pytest.fixture
def env(tmp_path):
    s = Settings(execute=True, data_dir=str(tmp_path))
    store = Store(str(tmp_path))
    tg, tr = FakeTelegram(), FakeTrader()
    return Executor(s, store, tg, tr), store, tg, tr


def test_full_flow_model_c(env):
    ex, store, tg, tr = env

    async def go():
        await ex.handle(_sig("entry"))
        o = tr.orders[0]
        # 1% of 10 000 = 100 $, SL distance 600 -> 0.16 BTC -> volume 16
        assert o["direction"] == -1 and o["volume"] == 16
        assert o["rel_sl"] == 60_000_000 and o["rel_tp"] == 180_000_000
        assert o["coid"] == "IMPERION-BTCUSDT-60-5"
        info = store.positions["BTCUSDT-60-5"]
        assert info["offset"] == pytest.approx(45480.0 - 45500.5)
        # TP1: 33% partial close; indicator moved stop to entry 45500.5 -> shifted to broker 45480.0
        await ex.handle(_sig("tp1", sl=45500.5))
        assert tr.closes == [(777, 5)]
        assert tr.amends[-1][1] == pytest.approx(45480.0)
        # Duplicate alert ignored
        assert await ex.handle(_sig("tp1", sl=45500.5)) == "tekrar"
        await ex.handle(_sig("exit"))
        assert 777 not in tr.pos and "BTCUSDT-60-5" not in store.positions
        assert any("Plan kapandı" in m for m in tg.sent)

    asyncio.run(go())


def test_signal_only_mode(tmp_path):
    s = Settings(execute=False, data_dir=str(tmp_path))
    tg = FakeTelegram()
    ex = Executor(s, Store(str(tmp_path)), tg, None)
    asyncio.run(ex.handle(_sig("entry")))
    assert "Otomatik işlem kapalı" in tg.sent[0] and "SHORT" in tg.sent[0]


def test_daily_loss_blocks(env):
    ex, store, tg, tr = env
    store.day_start(__import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%d"), 10500)
    asyncio.run(ex.handle(_sig("entry")))
    assert tr.orders == [] and "günlük zarar" in tg.sent[-1]


def test_unknown_symbol_skipped(env):
    ex, store, tg, tr = env
    sig = _sig("entry")
    sig.symbol = "BINANCE:DOGEUSDT"
    asyncio.run(ex.handle(sig))
    assert tr.orders == [] and "SYMBOL_MAP" in tg.sent[-1]


def test_stop_never_loosened(env):
    ex, store, tg, tr = env

    async def go():
        await ex.handle(_sig("entry", model="B • Başabaş"))
        before = len(tr.amends)
        # A worse (higher, for a short) stop must not be sent
        await ex.handle(_sig("tp1", model="B • Başabaş", sl=47000))
        assert len(tr.amends) == before and tr.closes == []

    asyncio.run(go())


def test_tp1_and_tp2_same_bar(env):
    ex, store, tg, tr = env

    async def go():
        await ex.handle(_sig("entry"))
        # gösterge yalnız tp2 gönderdi: %33 + %33 = %66 of 16 -> 10
        await ex.handle(_sig("tp2", sl=44900.5))
        assert tr.closes == [(777, 10)]
        assert store.positions["BTCUSDT-60-5"]["tp_done"] == ["tp1", "tp2"]

    asyncio.run(go())


def test_tp_not_repeated(env):
    ex, store, tg, tr = env

    async def go():
        await ex.handle(_sig("entry"))
        await ex.handle(_sig("tp1", sl=45500.5))
        sig = _sig("tp1", sl=45500.5)
        sig.time = 99  # farklı anahtar, aynı hedef
        await ex.handle(sig)
        assert tr.closes == [(777, 5)]

    asyncio.run(go())


def test_live_needs_arm(env):
    from app.ctrader.trader import CTraderTrader

    ex, store, tg, tr = env
    tr.needs_arm = True
    asyncio.run(ex.handle(_sig("entry")))
    assert tr.orders == [] and "onay" in tg.sent[-1]

    # gerçek sınıfın kuralı
    real = CTraderTrader(Settings(execute=True, ctrader_env="live", allow_live=True, account_id=5), store)
    real.is_live, real.trader_login = True, 5
    assert real.needs_arm
    store.set_armed(5)
    assert not real.needs_arm
    store.set_armed(None)  # acil durdurma
    assert real.needs_arm
    real.is_live = False
    assert real.needs_arm  # demo da durur


def test_live_requires_account_id(tmp_path):
    import pytest as _pt

    from app.ctrader.trader import CTraderTrader, NeedsAuth

    class A:
        def __init__(self, cid, login, live):
            self.ctidTraderAccountId, self.traderLogin, self.isLive = cid, login, live

    t = CTraderTrader(Settings(execute=True, ctrader_env="live", allow_live=True), Store(str(tmp_path)))
    with _pt.raises(NeedsAuth):
        t._pick_account([A(1, 111, True)])
    t.s.account_id = 111
    assert t._pick_account([A(1, 111, True), A(2, 222, False)]).ctidTraderAccountId == 1


def test_stop_follows_fill_when_plan_moves_to_next_open(env):
    """Motor girişi sonraki açılışa taşır; stop taşıma gerçek dolum fiyatına göre yapılır."""
    ex, store, tg, tr = env
    tr.fill_price = 45480.0

    async def go():
        entry = _sig("entry")  # sinyal kapanışı 45500.5
        entry.native, entry.symbol = True, "CTRADER:BITCOIN"
        await ex.handle(entry)
        # Gösterge planı sonraki açılışa (45470.5) taşıdı; TP1'de stop girişe (başabaş) çekildi
        tp1 = _sig("tp1", sl=45470.5)
        tp1.native, tp1.symbol, tp1.entry = True, "CTRADER:BITCOIN", 45470.5
        await ex.handle(tp1)
        assert tr.amends[-1][1] == pytest.approx(45480.0)  # dolum fiyatında başabaş

    asyncio.run(go())
