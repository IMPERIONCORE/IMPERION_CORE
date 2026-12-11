"""Basit, onceden tanimli BTC stratejilerini 2 yillik 1s veride maliyetli test eder.
Kullanim: python3 strateji_test.py
Veri: data/btc_1h.json  [ts, o, h, l, c, v, taker_buy_v]
Maliyet: islem basi gidis-donus %0.12 (cTrader BITCOIN spread ~47$ + kayma).
Ayni mumda hem stop hem hedef olursa stop sayilir (kotumser).
Ornek-ici (IS): ilk 12 ay, ornek-disi (OOS): sonrasi.
"""
import json, math, itertools, os, sys

D = json.load(open(os.path.join(os.path.dirname(__file__), 'data/btc_1h.json')))
T = [r[0] for r in D]; O = [r[1] for r in D]; H = [r[2] for r in D]
L = [r[3] for r in D]; C = [r[4] for r in D]
N = len(D)
COST = 0.0012
SPLIT_TS = T[0] + 365 * 24 * 3600 * 1000


def ema(x, n):
    k = 2 / (n + 1); out = [x[0]]
    for v in x[1:]:
        out.append(out[-1] + k * (v - out[-1]))
    return out


def atr(n):
    tr = [H[0] - L[0]] + [max(H[i] - L[i], abs(H[i] - C[i - 1]), abs(L[i] - C[i - 1])) for i in range(1, N)]
    out = [tr[0]]
    for v in tr[1:]:
        out.append(out[-1] + (v - out[-1]) / n)
    return out


def rsi(n):
    out = [50.0] * N; g = l = 0.0
    for i in range(1, N):
        d = C[i] - C[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n; l = (l * (n - 1) + max(-d, 0)) / n
        out[i] = 100 - 100 / (1 + g / l) if l > 0 else 100
    return out


A14 = atr(14)
E50, E200 = ema(C, 50), ema(C, 200)
E4_50 = ema(C, 200)    # ~4s EMA50 = 1s EMA200
E4_200 = ema(C, 800)   # ~4s EMA200
R14 = rsi(14)


def hh(i, n): return max(H[i - n:i])
def ll(i, n): return min(L[i - n:i])


def simulate(sig, stop_atr, tp_r, max_bars, trail=False):
    """sig(i) -> +1/-1/0, sinyal mum kapanisinda, giris sonraki mum acilisi."""
    trades = []; i = 900
    while i < N - 2:
        d = sig(i)
        if not d:
            i += 1; continue
        e = O[i + 1]; risk = stop_atr * A14[i]
        st = e - d * risk; tp = e + d * risk * tp_r if tp_r else None
        j = i + 1; ex = None
        while j < N and j <= i + max_bars:
            if d == 1:
                if L[j] <= st: ex = st; break
                if tp and H[j] >= tp: ex = tp; break
                if trail: st = max(st, H[j] - stop_atr * A14[j])
            else:
                if H[j] >= st: ex = st; break
                if tp and L[j] <= tp: ex = tp; break
                if trail: st = min(st, L[j] + stop_atr * A14[j])
            j += 1
        if ex is None:
            j = min(j, N - 1); ex = C[j]
        r = (d * (ex - e) - COST * e) / risk
        trades.append((T[i], d, r))
        i = j + 1
    return trades


def stats(tr):
    if not tr: return dict(n=0)
    rs = [t[2] for t in tr]; w = [r for r in rs if r > 0]; ls = [r for r in rs if r <= 0]
    eq = 1.0; pk = 1.0; dd = 0.0
    for r in rs:
        eq *= 1 + 0.01 * r; pk = max(pk, eq); dd = max(dd, 1 - eq / pk)
    return dict(n=len(rs), win=round(100 * len(w) / len(rs)), avgR=round(sum(rs) / len(rs), 3),
                pf=round(sum(w) / -sum(ls), 2) if ls and sum(ls) else 99,
                ret=round(100 * (eq - 1), 1), dd=round(100 * dd, 1))


# ---- Stratejiler (onceden tanimli, kucuk parametre izgarasi) ----
def s_breakout(n, filt):
    def f(i):
        if C[i] > hh(i, n) and (not filt or C[i] > E4_200[i]): return 1
        if C[i] < ll(i, n) and (not filt or C[i] < E4_200[i]): return -1
        return 0
    return f


def s_pullback(lo):
    def f(i):
        up = E4_50[i] > E4_200[i] and C[i] > E4_200[i]
        dn = E4_50[i] < E4_200[i] and C[i] < E4_200[i]
        if up and R14[i - 1] < lo and R14[i] >= lo: return 1
        if dn and R14[i - 1] > 100 - lo and R14[i] <= 100 - lo: return -1
        return 0
    return f


def s_meanrev(k):
    def f(i):
        if C[i] < E50[i] - k * A14[i] * 3 and R14[i] < 25: return 1
        if C[i] > E50[i] + k * A14[i] * 3 and R14[i] > 75: return -1
        return 0
    return f


def s_sweep():
    # onceki gun (24 mum) dip/tepe supurulup ayni mum geri alinirsa
    def f(i):
        pdl, pdh = ll(i - (i % 24) if i % 24 else i - 24, 24), hh(i - (i % 24) if i % 24 else i - 24, 24)
        if L[i] < pdl and C[i] > pdl: return 1
        if H[i] > pdh and C[i] < pdh: return -1
        return 0
    return f


GRID = []
for n, filt in itertools.product([24, 55, 120], [0, 1]):
    for sa, tp, tr in [(2, 0, True), (3, 0, True), (2, 3, False)]:
        GRID.append((f'KIRILIM n{n} f{filt} stop{sa} tp{tp} trail{int(tr)}', s_breakout(n, filt), sa, tp, 240, tr))
for lo in [30, 35, 40]:
    for sa, tp in [(1.5, 2), (1.5, 3), (2, 3)]:
        GRID.append((f'GERICEKILME rsi{lo} stop{sa} tp{tp}', s_pullback(lo), sa, tp, 96, False))
for k in [1, 1.5]:
    for sa, tp in [(1.5, 1), (1.5, 2)]:
        GRID.append((f'ORTALAMA k{k} stop{sa} tp{tp}', s_meanrev(k), sa, tp, 48, False))
for sa, tp in [(1, 2), (1.5, 2), (1.5, 3)]:
    GRID.append((f'SUPURME stop{sa} tp{tp}', s_sweep(), sa, tp, 48, False))

if __name__ == '__main__':
    res = []
    for name, sg, sa, tp, mb, tr in GRID:
        t = simulate(sg, sa, tp, mb, tr)
        ins = [x for x in t if x[0] < SPLIT_TS]; oos = [x for x in t if x[0] >= SPLIT_TS]
        res.append((name, stats(ins), stats(oos)))
    res.sort(key=lambda r: -(r[1].get('avgR', -9)))
    print(f"{'strateji':45s} | IS n win avgR pf ret% dd% | OOS n win avgR pf ret% dd%")
    for name, a, b in res:
        fa = ' '.join(str(a.get(k, '-')) for k in ['n', 'win', 'avgR', 'pf', 'ret', 'dd'])
        fb = ' '.join(str(b.get(k, '-')) for k in ['n', 'win', 'avgR', 'pf', 'ret', 'dd'])
        print(f'{name:45s} | {fa:28s} | {fb}')
