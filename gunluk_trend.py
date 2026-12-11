"""Canli sinyal: gunluk 20 gunluk kirilim + 3xATR20 iz suren stop (test: strateji_test2.py).
Kullanim: python3 gunluk_trend.py <binance_1d_klines.json> [poz_yon(1/-1/0)] [mevcut_stop]
Girdi: Binance spot 1d klines (en az 230 gun, son mum henuz kapanmamis olabilir -> atilir).
Cikti (JSON): sinyal, giris referansi, stop, iz suren stop onerisi.
Karar sadece KAPANMIS gunluk mumla verilir.
"""
import json, sys, time

N, K = 20, 3
f = sys.argv[1]
s = open(f).read(); s = s[s.index('['):]
D = json.JSONDecoder().raw_decode(s)[0]
now = time.time() * 1000
D = [r for r in D if int(r[6]) < now]          # sadece kapanmis mumlar
H = [float(r[2]) for r in D]; L = [float(r[3]) for r in D]; C = [float(r[4]) for r in D]
tr = [H[0]-L[0]] + [max(H[i]-L[i], abs(H[i]-C[i-1]), abs(L[i]-C[i-1])) for i in range(1, len(C))]
A = [tr[0]]
for v in tr[1:]: A.append(A[-1] + (v - A[-1]) / N)
i = len(C) - 1
hh, ll, atr = max(H[i-N:i]), min(L[i-N:i]), A[i]
pos = int(sys.argv[2]) if len(sys.argv) > 2 else 0
cur = float(sys.argv[3]) if len(sys.argv) > 3 else None
out = dict(kapanis=C[i], yuksek20=hh, dusuk20=ll, atr20=round(atr, 1))
if pos == 0:
    sig = 1 if C[i] > hh else (-1 if C[i] < ll else 0)
    out['sinyal'] = {1: 'LONG', -1: 'SHORT', 0: 'YOK'}[sig]
    if sig:
        out['stop_mesafe'] = round(K * atr, 1)
else:
    new = C[i] - K * atr if pos == 1 else C[i] + K * atr
    if cur is not None:
        new = max(new, cur) if pos == 1 else min(new, cur)   # stop sadece sikilasir
    out['yeni_stop'] = round(new, 2)
    out['cikis'] = (pos == 1 and L[i] <= (cur or -1)) or (pos == -1 and H[i] >= (cur or 1e18))
print(json.dumps(out, ensure_ascii=False))
