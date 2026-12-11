"""2. tur: (A) gunluk trend takibi 2017-2026, (B) funding asiriligi 1s 2 yil.
Maliyet %0.12 gidis-donus. Gunluk testte ayrica gun basi tutma maliyeti (swap) varsayimi.
"""
import json, os, itertools
B = os.path.dirname(os.path.abspath(__file__))

def stats(rs):
    if not rs: return 'n=0'
    w = [r for r in rs if r > 0]; l = [r for r in rs if r <= 0]
    eq = pk = 1.0; dd = 0
    for r in rs:
        eq *= 1 + 0.01 * r; pk = max(pk, eq); dd = max(dd, 1 - eq / pk)
    pf = sum(w) / -sum(l) if l and sum(l) else 99
    return f'n={len(rs):3d} win={100*len(w)/len(rs):3.0f}% avgR={sum(rs)/len(rs):+.2f} pf={pf:.2f} ret={100*(eq-1):+.0f}% dd={100*dd:.0f}%'

def atr_series(H, L, C, n):
    tr = [H[0]-L[0]] + [max(H[i]-L[i], abs(H[i]-C[i-1]), abs(L[i]-C[i-1])) for i in range(1, len(C))]
    a = [tr[0]]
    for v in tr[1:]: a.append(a[-1] + (v - a[-1]) / n)
    return a

def ema(x, n):
    k = 2/(n+1); o = [x[0]]
    for v in x[1:]: o.append(o[-1] + k*(v-o[-1]))
    return o

# ---------- A) Gunluk trend ----------
D = json.load(open(f'{B}/data/btc_1d.json'))
T=[r[0] for r in D]; O=[r[1] for r in D]; H=[r[2] for r in D]; L=[r[3] for r in D]; C=[r[4] for r in D]
A20 = atr_series(H, L, C, 20); E200 = ema(C, 200)
SPLIT = 1672531200000  # 2023-01-01

def daily(n, k, sides, filt, swap_day):
    out = []; i = 210
    while i < len(C) - 2:
        d = 0
        if C[i] > max(H[i-n:i]) and (not filt or C[i] > E200[i]): d = 1
        elif 'S' in sides and C[i] < min(L[i-n:i]) and (not filt or C[i] < E200[i]): d = -1
        if not d: i += 1; continue
        e = O[i+1]; risk = k * A20[i]; st = e - d*risk; j = i + 1; ex = None
        while j < len(C):
            if d == 1 and L[j] <= st: ex = st; break
            if d == -1 and H[j] >= st: ex = st; break
            st = max(st, C[j] - k*A20[j]) if d == 1 else min(st, C[j] + k*A20[j])
            j += 1
        if ex is None: j = len(C)-1; ex = C[j]
        days = j - i
        r = (d*(ex-e) - 0.0012*e - swap_day*days*e) / risk
        out.append((T[i], r)); i = j + 1
    return out

print('A) GUNLUK TREND (IS 2017-2022 | OOS 2023-2026)')
for swap in [0.0, 0.0003]:
    print(f'  -- tutma maliyeti varsayimi: gunluk %{swap*100:.2f}')
    for n, k, sides, filt in itertools.product([20, 50], [2, 3, 4], ['L', 'LS'], [0, 1]):
        t = daily(n, k, sides, filt, swap)
        a = [r for ts, r in t if ts < SPLIT]; b = [r for ts, r in t if ts >= SPLIT]
        print(f'  n{n} atr{k} {sides:2s} f{filt} | IS {stats(a)} | OOS {stats(b)}')

# ---------- B) Funding asiriligi (1s) ----------
D1 = json.load(open(f'{B}/data/btc_1h.json'))
T1=[r[0] for r in D1]; O1=[r[1] for r in D1]; H1=[r[2] for r in D1]; L1=[r[3] for r in D1]; C1=[r[4] for r in D1]
A1 = atr_series(H1, L1, C1, 14)
F = json.load(open(f'{B}/data/funding_8h.json'))
# her saat icin son 3 funding ortalamasi (24s), sadece o ana kadar bilinen
fi = 0; f24 = []
for t in T1:
    while fi + 1 < len(F) and F[fi+1][0] <= t: fi += 1
    f24.append(sum(x[1] for x in F[max(0, fi-2):fi+1]) / 3 if F[fi][0] <= t else None)
SPLIT1 = T1[0] + 365*24*3600*1000

def fund(hi, lo, sa, tp, mb, mode):
    out = []; i = 900
    while i < len(C1) - 2:
        f = f24[i]
        if f is None: i += 1; continue
        d = 0
        if f >= hi: d = -1 if mode == 'ters' else 1
        elif f <= lo: d = 1 if mode == 'ters' else -1
        if not d: i += 1; continue
        e = O1[i+1]; risk = sa*A1[i]; st = e - d*risk; tg = e + d*risk*tp; j = i+1; ex = None
        while j < len(C1) and j <= i + mb:
            if d == 1:
                if L1[j] <= st: ex = st; break
                if H1[j] >= tg: ex = tg; break
            else:
                if H1[j] >= st: ex = st; break
                if L1[j] <= tg: ex = tg; break
            j += 1
        if ex is None: j = min(j, len(C1)-1); ex = C1[j]
        out.append((T1[i], (d*(ex-e) - 0.0012*e)/risk)); i = j + 8   # ayni asiriliga tekrar girmemek icin 8s bekle
    return out

vals = sorted(x for x in f24 if x is not None)
q = lambda p: vals[int(p*(len(vals)-1))]
print(f'\nB) FUNDING (24s ort.) yuzdelikler: %5={q(.05):.6f} %50={q(.5):.6f} %95={q(.95):.6f}')
for (ph, pl), (sa, tp), mode in itertools.product([(.95, .05), (.9, .1)], [(1.5, 2), (2, 3)], ['ters', 'ayni']):
    t = fund(q(ph), q(pl), sa, tp, 72, mode)
    a = [r for ts, r in t if ts < SPLIT1]; b = [r for ts, r in t if ts >= SPLIT1]
    print(f'  %{int(ph*100)}/%{int(pl*100)} stop{sa} tp{tp} {mode:4s} | IS {stats(a)} | OOS {stats(b)}')
