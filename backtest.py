"""BTC v8 kurulumlarinin geriye donuk testi (Binance USDS-M BTCUSDT 15m).
Kullanim: python3 backtest.py kline_dosyasi1 [kline_dosyasi2 ...]
Dosyalar: Binance MCP futures_usds.klineCandlestickData ciktilari (JSON dizi).
Sonuc R cinsinden: 1R = giris-stop mesafesi ($200 risk). Komisyon/kayma dahil degil.
"""
import json, sys, math
from datetime import datetime, timezone

def load(paths):
    bars = {}
    for p in paths:
        s = open(p).read(); i = s.find('[')
        for k in json.JSONDecoder().raw_decode(s[i:])[0]:
            bars[int(k[0])] = dict(t=int(k[0]), o=float(k[1]), h=float(k[2]), l=float(k[3]), c=float(k[4]),
                                   v=float(k[5]), tb=float(k[9]))
    return [bars[t] for t in sorted(bars)]

def atr(b, i, n=14):
    tr = [max(b[j]['h'], b[j - 1]['c']) - min(b[j]['l'], b[j - 1]['c']) for j in range(i - n + 1, i + 1)]
    return sum(tr) / n

def resample(b, m):
    out = {}
    for x in b:
        k = x['t'] // (m * 60000) * (m * 60000)
        if k not in out: out[k] = dict(t=k, o=x['o'], h=x['h'], l=x['l'], c=x['c'])
        else: o = out[k]; o['h'] = max(o['h'], x['h']); o['l'] = min(o['l'], x['l']); o['c'] = x['c']
    return [out[k] for k in sorted(out)]

def ema(vals, n):
    k = 2 / (n + 1); e = vals[0]; out = []
    for v in vals: e = v * k + e * (1 - k); out.append(e)
    return out

def main(paths):
    b = load(paths); n = len(b)
    day = 86400000
    # gunluk ve haftalik seviyeler
    D = resample(b, 1440); dmap = {d['t']: d for d in D}
    H1 = resample(b, 60); H4 = resample(b, 240)
    e4 = dict(zip([x['t'] for x in H4], ema([x['c'] for x in H4], 50)))
    def h1_atr(t):
        idx = [i for i, x in enumerate(H1) if x['t'] <= t]
        if len(idx) < 16: return None
        i = idx[-1]; return sum(max(H1[j]['h'], H1[j - 1]['c']) - min(H1[j]['l'], H1[j - 1]['c']) for j in range(i - 13, i + 1)) / 14
    def h4_atr(t):
        idx = [i for i, x in enumerate(H4) if x['t'] <= t]
        if len(idx) < 16: return None
        i = idx[-1]; return sum(max(H4[j]['h'], H4[j - 1]['c']) - min(H4[j]['l'], H4[j - 1]['c']) for j in range(i - 13, i + 1)) / 14
    def regime(i):
        t = b[i]['t']; a1 = h1_atr(t); a4 = h4_atr(t)
        k4 = max([k for k in e4 if k <= t - 240 * 60000] or [None]) if e4 else None
        if not a1 or not a4 or k4 is None: return None
        w = b[max(0, i - 95):i + 1]; rng = max(x['h'] for x in w) - min(x['l'] for x in w)
        if rng < 4.5 * a1: return 'SIKISMA'
        if abs(b[i]['c'] - e4[k4]) > 1.5 * a4: return 'TREND'
        return 'DENGE'

    trades = []
    last_sig = {}
    for i in range(200, n - 1):
        t = b[i]['t']; d0 = t // day * day
        pd = dmap.get(d0 - day)
        if not pd: continue
        A15 = atr(b, i)
        lv = {'PDH': pd['h'], 'PDL': pd['l']}
        # onceki hafta (UTC Pazartesi)
        wd = datetime.fromtimestamp(d0 / 1000, timezone.utc).weekday(); w0 = d0 - wd * day
        pw = [dmap[k] for k in range(w0 - 7 * day, w0, day) if k in dmap]
        if len(pw) == 7: lv.update(PWH=max(x['h'] for x in pw), PWL=min(x['l'] for x in pw))
        recent = b[i - 7:i + 1]; before = b[i - 23:i - 7]; last = b[i]
        sigs = []
        for nm, L in lv.items():
            if all(x['c'] < L for x in before) and any(x['h'] > L for x in recent) and last['c'] < L \
                    and max(x['h'] for x in recent) - L < 2 * A15:
                sigs.append(('S', 'SUPURME', nm, L, max(x['h'] for x in recent)))
            if all(x['c'] > L for x in before) and any(x['l'] < L for x in recent) and last['c'] > L \
                    and L - min(x['l'] for x in recent) < 2 * A15:
                sigs.append(('L', 'SUPURME', nm, L, min(x['l'] for x in recent)))
        # gun VWAP +-2 sigma (DENGE)
        db = [x for x in b[max(0, i - 96):i + 1] if x['t'] >= d0]
        if len(db) >= 8:
            tp = [(x['h'] + x['l'] + x['c']) / 3 for x in db]; vv = [x['v'] for x in db]
            vw = sum(p * v for p, v in zip(tp, vv)) / sum(vv)
            sd = math.sqrt(sum(v * (p - vw) ** 2 for p, v in zip(tp, vv)) / sum(vv))
            rg = regime(i)
            if rg == 'DENGE' and sd > 0:
                if last['c'] >= vw + 2 * sd: sigs.append(('S', 'ORTALAMA', 'VWAP+2s', vw, max(x['h'] for x in b[i - 3:i + 1])))
                if last['c'] <= vw - 2 * sd: sigs.append(('L', 'ORTALAMA', 'VWAP-2s', vw, min(x['l'] for x in b[i - 3:i + 1])))
        for side, kind, nm, L, ext in sigs:
            key = (kind, nm, side)
            if last_sig.get(key, -999) > i - 16: continue   # ayni sinyal 4 saat icinde tekrar sayilmaz
            last_sig[key] = i
            Dn = 1 if side == 'L' else -1
            E = last['c']; S = ext - Dn * 0.5 * A15; d = abs(E - S)
            if d <= 0 or d > 4 * A15: continue
            k4_ = max([k for k in e4 if k <= t - 240 * 60000] or [None])
            trend = 0 if k4_ is None else (1 if last['c'] > e4[k4_] else -1)
            res = dict(t=t, side=side, kind=kind, lvl=nm, E=E, S=S, d=d, rg=regime(i), aligned=(trend == Dn))
            mfe = 0; out = None
            for j in range(i + 1, min(n, i + 97)):
                x = b[j]
                adv = (x['l'] - E) * Dn if Dn == 1 else (E - x['h'])
                fav = (x['h'] - E) if Dn == 1 else (E - x['l'])
                if adv <= -d: out = -1.0; break          # stop once (kotu varsayim)
                mfe = max(mfe, fav / d)
                if mfe >= 5: out = 5.0; break
            if out is None: out = max(-1.0, ((b[min(n - 1, i + 96)]['c'] - E) * Dn) / d)
            res.update(mfe=mfe, r5=out)
            # sabit hedef alternatifleri (1R, 2R, 3R): stop oncesi hedef gorulduyse kazanc
            for tgt in (1, 2, 3):
                hit = None
                for j in range(i + 1, min(n, i + 97)):
                    x = b[j]
                    if ((x['l'] - E) if Dn == 1 else (E - x['h'])) <= -d: hit = -1.0; break
                    if ((x['h'] - E) if Dn == 1 else (E - x['l'])) >= tgt * d: hit = float(tgt); break
                if hit is None: hit = max(-1.0, min(float(tgt), ((b[min(n - 1, i + 96)]['c'] - E) * Dn) / d))
                res[f'r{tgt}'] = hit
            trades.append(res)

    t0 = datetime.fromtimestamp(b[0]['t'] / 1000, timezone.utc); t1 = datetime.fromtimestamp(b[-1]['t'] / 1000, timezone.utc)
    print(f"VERI: Binance BTCUSDT perp 15m, {n} mum, {t0:%Y-%m-%d} -> {t1:%Y-%m-%d %H:%M} UTC")
    def summ(tr, label):
        if not tr: print(f"{label}: islem yok"); return
        print(f"{label}: n={len(tr)}")
        for k in ('r1', 'r2', 'r3', 'r5'):
            v = [x[k] for x in tr]; w = sum(1 for x in v if x > 0)
            print(f"   hedef {k[1:]}R: kazanma %{100 * w / len(v):.0f} | ortalama {sum(v) / len(v):+.2f}R | toplam {sum(v):+.1f}R (= ${200 * sum(v):+,.0f})")
    summ(trades, 'TUM KURULUMLAR')
    for kind in ('SUPURME', 'ORTALAMA'):
        summ([x for x in trades if x['kind'] == kind], kind)
    for side in ('L', 'S'):
        summ([x for x in trades if x['kind'] == 'SUPURME' and x['side'] == side], f"SUPURME {'LONG' if side == 'L' else 'SHORT'}")
    for rg in ('TREND', 'DENGE', 'SIKISMA'):
        summ([x for x in trades if x['kind'] == 'SUPURME' and x['rg'] == rg], f"SUPURME rejim={rg}")
    summ([x for x in trades if x['aligned']], "TUM KURULUMLAR trend yonunde (EMA50 4H)")
    summ([x for x in trades if not x['aligned']], "TUM KURULUMLAR trende karsi")
    lv = sorted({x['lvl'] for x in trades if x['kind'] == 'SUPURME'})
    for l in lv: summ([x for x in trades if x['kind'] == 'SUPURME' and x['lvl'] == l], f"SUPURME seviye={l}")
    print("SON 10 SINYAL:")
    for x in trades[-10:]:
        print(f"   {datetime.fromtimestamp(x['t'] / 1000, timezone.utc):%m-%d %H:%M} {x['kind']} {x['lvl']} {x['side']} E {x['E']:,.0f} S {x['S']:,.0f} rejim {x['rg']} MFE {x['mfe']:.1f}R -> 5R plan {x['r5']:+.1f}R")
    json.dump(trades, open('/tmp/bt_trades.json', 'w'))

if __name__ == '__main__':
    main(sys.argv[1:])
