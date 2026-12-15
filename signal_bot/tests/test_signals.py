import pytest

from app.signals import SignalError, parse_alert

ENTRY = ('{"v":"3.3","id":"BTCUSDT-60-279","event":"entry","symbol":"BINANCE:BTCUSDT","tf":"60",'
         '"time":1797343200000,"dir":"SHORT","model":"A • Tam (v2.7)","setup":"Order block teması",'
         '"regime":"Güçlü düşüş","score":72,"data":"B","entry":45500.5,"sl":46100.5,"tp1":44900.5,'
         '"tp2":44300.5,"tp3":43700.5,"remaining":1.00,"reason":"signal","r_gross":null,"r_net":null}')


def test_entry_parses_pine_json():
    s = parse_alert(ENTRY.encode())
    assert s.event == "entry" and s.direction == -1 and s.ticker == "BTCUSDT"
    assert s.entry == 45500.5 and s.sl == 46100.5 and s.tp3 == 43700.5
    assert s.model_code == "A" and s.score == 72
    assert s.key == "BTCUSDT-60-279|entry|1797343200000"


def test_nan_becomes_null():
    s = parse_alert(ENTRY.replace('"r_gross":null', '"r_gross":NaN'))
    assert s.r_gross is None


def test_wrong_side_rejected():
    bad = ENTRY.replace('"sl":46100.5', '"sl":45000')
    with pytest.raises(SignalError):
        parse_alert(bad)


def test_unknown_event_rejected():
    with pytest.raises(SignalError):
        parse_alert('{"event":"hack"}')


def test_test_event():
    assert parse_alert('{"event":"test"}').event == "test"


def test_garbage_rejected():
    with pytest.raises(SignalError):
        parse_alert(b"IMPERION X LONG | BTCUSDT")
