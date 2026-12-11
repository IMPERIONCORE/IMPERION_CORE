#!/usr/bin/env python3
"""BTC v8 - 8 katmanli kurumsal analiz motoru.
MCP arac sonuclarini oturum transcript'inden (en son cagri) okur,
Deribit opsiyon/IV30(OKX) verisini dogrudan ceker, katmanlari hesaplar."""
import re, json, math, sys, subprocess, time, glob, os
from datetime import datetime, timezone, timedelta

TR = sys.argv[1] if len(sys.argv) > 1 else sorted(
    glob.glob('/root/.claude/projects/-home-user/*.jsonl'), key=os.path.getmtime)[-1]

# ---------------- transcript okuyucu ----------------
uses, results = {}, {}
order = []
for line in open(TR):
    try: d = json.loads(line)
    except Exception: continue
    c = d.get('message', {}).get('content')
    if not isinstance(c, list): continue
    for x in c:
        if not isinstance(x, dict): continue
        if x.get('type') == 'tool_use':
            uses[x['id']] = (x.get('name', ''), x.get('input', {})); order.append(x['id'])
        elif x.get('type') == 'tool_result':
            t = x.get('content')
            if isinstance(t, list): t = ''.join(y.get('text', '') for y in t if isinstance(y, dict))
            results[x.get('tool_use_id')] = t

def _parse(t):
    if not isinstance(t, str): return None
    import re
    m = re.search(r'saved to:?\s+(/\S+?\.txt)', t[:800])
    if m:
        try: t = open(m.group(1)).read()
        except Exception: return None
    t = t.strip()
    for i, ch in enumerate(t):
        if ch in '[{':
            try: return json.JSONDecoder().raw_decode(t[i:])[0]
            except Exception: return None
    return None

def latest(name_part, **kw):
    for uid in reversed(order):
        n, inp = uses[uid]
        if name_part in n and all(str(inp.get(k)) == str(v) for k, v in kw.items()):
            r = _parse(results.get(uid))
            if r is not None and not (isinstance(r, dict) and r.get('code') not in (None, '0', 0) and 'data' not in r):
                return r
    return None

def bx(tool, **kw):
    """Binance MCP tool_execute sonucu (toolName + arguments eslesmesi)."""
    for uid in reversed(order):
        n, inp = uses[uid]
        if 'tool_execute' in n and inp.get('toolName') == tool and all(str((inp.get('arguments') or {}).get(k)) == str(v) for k, v in kw.items()):
            r = _parse(results.get(uid))
            if isinstance(r, list) and r: return r
    return None

def curl(url):
    try:
        out = subprocess.run(['curl', '-s', '--max-time', '20', url], capture_output=True, text=True).stdout
        return json.loads(out)
    except Exception:
        return None

NA = 'N/A'
def f0(x): return NA if x is None else f'{x:,.0f}'
def f2(x): return NA if x is None else f'{x:,.2f}'

# ---------------- mumlar ----------------
def kl(interval):
    r = latest('spot_klines', symbol='BTCUSDT', interval=interval)
    if not r: return []
    return [dict(t=int(k[0]), o=float(k[1]), h=float(k[2]), l=float(k[3]), c=float(k[4]),
                 v=float(k[5]), tb=float(k[9]), ct=int(k[6])) for k in r]
now_ms = int(time.time() * 1000)
M15, H1, H4, D1 = kl('15m'), kl('1h'), kl('4h'), kl('1d')
def closed(b): return [x for x in b if x['ct'] < now_ms]
price = M15[-1]['c'] if M15 else None

def atr(b, n=14):
    if len(b) < n + 1: return None
    tr = [max(b[i]['h'] - b[i]['l'], abs(b[i]['h'] - b[i-1]['c']), abs(b[i]['l'] - b[i-1]['c'])) for i in range(1, len(b))]
    return sum(tr[-n:]) / n
def rv(b, n, per_year):
    r = [math.log(b[i]['c'] / b[i-1]['c']) for i in range(1, len(b))][-n:]
    if len(r) < 5: return None
    m = sum(r) / len(r)
    return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(per_year) * 100
def ema(vals, n):
    k = 2 / (n + 1); e = vals[0]
    for v in vals[1:]: e = v * k + e * (1 - k)
    return e
def rsi(vals, n=14):
    g = l = 0
    for i in range(1, n + 1):
        d = vals[i] - vals[i-1]; g += max(d, 0); l += max(-d, 0)
    g /= n; l /= n
    for i in range(n + 1, len(vals)):
        d = vals[i] - vals[i-1]; g = (g * (n-1) + max(d, 0)) / n; l = (l * (n-1) + max(-d, 0)) / n
    return 100 if l == 0 else 100 - 100 / (1 + g / l)
def kuru(b, n):
    w = b[-n:]; mid = (max(x['h'] for x in w) + min(x['l'] for x in w)) / 2
    return b[-1]['c'] - mid
def heat(b, n=50):
    w = b[-n:]; hi = max(w, key=lambda x: x['h']); lo = min(w, key=lambda x: x['l'])
    hb = len(w) - 1 - w.index(hi); lb = len(w) - 1 - w.index(lo)
    rng = hi['h'] - lo['l']
    return (100 * (w[-1]['c'] - lo['l']) / rng if rng else 50), hi['h'], hb, lo['l'], lb

R = {}  # rapor
# ---------------- K1 rejim & volatilite ----------------
k1 = {}
k1['atr15'], k1['atr1h'], k1['atr4h'], k1['atr1d'] = atr(M15), atr(H1), atr(H4), atr(D1)
k1['rv1d_7'] = rv(D1, 7, 365); k1['rv1d_30'] = rv(D1, 30, 365); k1['rv1h_24'] = rv(H1, 24, 365 * 24)
k1['dvol'] = k1['dvol_24h'] = None  # OKX IV30 asagida K5'te doldurulur
# korelasyon: Twelve Data 1h QQQ / UUP
def td_all():
    r = latest('get_time_series', symbol='QQQ,UUP', interval='1day')
    if not r: return {}
    try:
        d = json.loads(r['result']) if isinstance(r.get('result'), str) else r
    except Exception: return {}
    out = {}
    for sym, v in d.items():
        out[sym] = {x['datetime']: float(x['close']) for x in v.get('values', [])}
    return out
TD = td_all()
def corr(sym):
    o = TD.get(sym, {})
    if not o or not D1: return None, 0
    # BTC gunluk kapanis (00:00 UTC) ~ ABD kapanisi (21:00 UTC) ile ayni takvim gunu
    bm = {datetime.fromtimestamp(x['t'] / 1000, timezone.utc).strftime('%Y-%m-%d'): x['c'] for x in closed(D1)}
    ks = sorted(k for k in o if k in bm)[-31:]
    a = [math.log(bm[ks[i]] / bm[ks[i-1]]) for i in range(1, len(ks))]
    b = [math.log(o[ks[i]] / o[ks[i-1]]) for i in range(1, len(ks))]
    if len(a) < 10: return None, len(a)
    ma, mb = sum(a)/len(a), sum(b)/len(b)
    cov = sum((x-ma)*(y-mb) for x, y in zip(a, b)); va = sum((x-ma)**2 for x in a); vb = sum((y-mb)**2 for y in b)
    return cov / math.sqrt(va * vb) if va and vb else None, len(a)
k1['corr_qqq'], k1['n_qqq'] = corr('QQQ'); k1['corr_uup'], k1['n_uup'] = corr('UUP')
c1h = [x['c'] for x in closed(H1)]; c4 = [x['c'] for x in closed(H4)]; cd = [x['c'] for x in closed(D1)]
k1['ema50_1d'] = ema(cd, 50) if len(cd) > 50 else None
k1['ema50_4h'] = ema(c4, 50) if len(c4) > 50 else None
k1['ema50_1h'] = ema(c1h, 50) if len(c1h) > 50 else None
# rejim: 4H trend + 1H sikisma
if k1['ema50_4h'] and price:
    slope = c4[-1] - c4[-7] if len(c4) > 7 else 0
    w = closed(H1)[-24:]; rng24 = max(x['h'] for x in w) - min(x['l'] for x in w)
    if rng24 < 1.5 * (k1['atr1h'] or 1) * 3: k1['rejim'] = 'SIKISMA'
    elif abs(price - k1['ema50_4h']) > 1.5 * (k1['atr4h'] or 1): k1['rejim'] = 'TREND ' + ('ASAGI' if price < k1['ema50_4h'] else 'YUKARI')
    else: k1['rejim'] = 'DENGE'
R['K1'] = k1

# ---------------- K2 katalizor ----------------
cal = latest('e8_economic_calendar')
k2 = {'events': [(e.get('time') or e.get('date'), e.get('title') or e.get('event')) for e in (cal or {}).get('events', [])]}
R['K2'] = k2

# ---------------- K5 opsiyon (OKX baglantisi) ----------------
k5 = {}
def N(x): return 0.5 * (1 + math.erf(x / math.sqrt(2)))
def npdf(x): return math.exp(-x * x / 2) / math.sqrt(2 * math.pi)
try:
    gk = latest('option_get_greeks', uly='BTC-USD'); ok = latest('market_get_open_interest', instType='OPTION')
    oimap = {x['instId']: float(x['oiCcy'] or 0) for x in ok['data']}
    rows = []
    for o in gk['data']:
        nm = o['instId'].split('-')
        if nm[1] != 'USD': continue            # yalniz BTC-USD ailesi (OI ile eslesen)
        ds = nm[2]; exp = datetime(2000 + int(ds[:2]), int(ds[2:4]), int(ds[4:6]), 8, tzinfo=timezone.utc)
        T = (exp.timestamp() * 1000 - now_ms) / (365 * 86400000)
        if T <= 0: continue
        K = float(nm[3]); typ = nm[4]; iv = float(o.get('markVol') or 0); S = float(o.get('fwdPx') or 0) or price
        oi = oimap.get(o['instId'], 0)
        if iv <= 0 or not S: continue
        d1 = (math.log(S / K) + 0.5 * iv * iv * T) / (iv * math.sqrt(T))
        rows.append(dict(exp=exp, ds=ds, K=K, typ=typ, iv=iv * 100, oi=oi, S=S, T=T,
                         delta=float(o.get('deltaBS') or (N(d1) if typ == 'C' else N(d1) - 1)),
                         gamma=npdf(d1) / (S * iv * math.sqrt(T))))
    S = price or rows[0]['S']
    exps = sorted({r['exp'] for r in rows})
    oi_by = {e: sum(r['oi'] for r in rows if r['exp'] == e) for e in exps}
    # en yakin vade + en buyuk vade (30 gun icinde)
    near = [e for e in exps if (e.timestamp() * 1000 - now_ms) > 3600000][0]
    big = max([e for e in exps if (e.timestamp() * 1000 - now_ms) < 30 * 86400000], key=lambda e: oi_by[e])
    def atm_iv(e):
        rs = [r for r in rows if r['exp'] == e]; k = min(rs, key=lambda r: abs(r['K'] - S))['K']
        v = [r['iv'] for r in rs if r['K'] == k]; return sum(v) / len(v)
    def skew25(e):
        rs = [r for r in rows if r['exp'] == e]
        c = min([r for r in rs if r['typ'] == 'C'], key=lambda r: abs(r['delta'] - 0.25))
        p = min([r for r in rs if r['typ'] == 'P'], key=lambda r: abs(r['delta'] + 0.25))
        return c['iv'] - p['iv'], c['K'], p['K']
    def maxpain(e):
        rs = [r for r in rows if r['exp'] == e]; ks = sorted({r['K'] for r in rs})
        best = None
        for x in ks:
            pain = sum(r['oi'] * (max(x - r['K'], 0) if r['typ'] == 'C' else max(r['K'] - x, 0)) for r in rs)
            if best is None or pain < best[1]: best = (x, pain)
        return best[0]
    def walls(e, typ, n=3):
        agg = {}
        for r in rows:
            if r['exp'] == e and r['typ'] == typ: agg[r['K']] = agg.get(r['K'], 0) + r['oi']
        return sorted(agg.items(), key=lambda x: -x[1])[:n]
    # GEX (dealer: call uzun / put kisa varsayimi -> klasik isaret), 30 gun ici
    gex = 0; gex_by_k = {}
    for r in rows:
        if (r['exp'].timestamp() * 1000 - now_ms) > 30 * 86400000: continue
        g = r['gamma'] * r['oi'] * S * S * 0.01 * (1 if r['typ'] == 'C' else -1)
        gex += g; gex_by_k[r['K']] = gex_by_k.get(r['K'], 0) + g
    # gamma flip: kumulatif GEX'in isaret degistirdigi strike (S'ye yakin)
    ks = sorted(gex_by_k); cum = 0; flip = None; prev = None
    for k in ks:
        cum += gex_by_k[k]
        if prev is not None and (prev < 0) != (cum < 0) and abs(k - S) / S < 0.15: flip = k
        prev = cum
    coi = sum(r['oi'] for r in rows if r['typ'] == 'C'); poi = sum(r['oi'] for r in rows if r['typ'] == 'P')
    later = [e for e in exps if (e.timestamp() * 1000 - now_ms) > 25 * 86400000]
    k5.update(near=near.strftime('%d%b').upper(), near_atm=atm_iv(near), near_mp=maxpain(near), near_oi=oi_by[near],
              big=big.strftime('%d%b').upper(), big_atm=atm_iv(big), big_mp=maxpain(big), big_oi=oi_by[big],
              skew=skew25(big), cw=walls(big, 'C'), pw=walls(big, 'P'), gex_musd=gex / 1e6, flip=flip,
              pcr=poi / coi if coi else None,
              term=(atm_iv(later[0]) - atm_iv(near)) if later else None)
    e30 = min(exps, key=lambda e: abs((e.timestamp() * 1000 - now_ms) / 86400000 - 30))
    k1['dvol'] = atm_iv(e30); k5['tot_oi'] = sum(oi_by.values())
except Exception as ex:
    k5['err'] = str(ex)[:120]
R['K5'] = k5

# ---------------- K6 yapi ----------------
k6 = {}
def day_start(ms): return ms - ms % 86400000
if M15:
    t0 = day_start(M15[-1]['t'])
    prev_day = [x for x in M15 if t0 - 86400000 <= x['t'] < t0]
    today = [x for x in M15 if x['t'] >= t0]
    if D1 and len(D1) > 1:
        k6['PDH'], k6['PDL'] = D1[-2]['h'], D1[-2]['l']; k6['DO'] = D1[-1]['o']
        wd = datetime.fromtimestamp(D1[-1]['t'] / 1000, timezone.utc).weekday()
        k6['WO'] = D1[-1 - wd]['o'] if len(D1) > wd else None
        pw = D1[-1 - wd - 7: -1 - wd] if len(D1) > wd + 7 else []
        if pw: k6['PWH'], k6['PWL'] = max(x['h'] for x in pw), min(x['l'] for x in pw)
    def vprofile(bars, step=50):
        hist = {}
        for b in bars:
            lo, hi = int(b['l'] // step), int(b['h'] // step)
            n = hi - lo + 1
            for i in range(lo, hi + 1): hist[i * step] = hist.get(i * step, 0) + b['v'] / n
        if not hist: return None
        poc = max(hist, key=hist.get); tot = sum(hist.values()); ks = sorted(hist)
        i = ks.index(poc); lo = hi = i; acc = hist[poc]
        while acc < 0.7 * tot and (lo > 0 or hi < len(ks) - 1):
            a = hist[ks[lo - 1]] if lo > 0 else -1; b2 = hist[ks[hi + 1]] if hi < len(ks) - 1 else -1
            if a >= b2: lo -= 1; acc += a
            else: hi += 1; acc += b2
        return poc + step / 2, ks[hi] + step, ks[lo]
    k6['vp_prev'] = vprofile(prev_day); k6['vp_today'] = vprofile(today); k6['vp_48h'] = vprofile(M15[-192:])
    def vwap(bars):
        pv = sum((b['h'] + b['l'] + b['c']) / 3 * b['v'] for b in bars); v = sum(b['v'] for b in bars)
        if not v: return None, None
        vw = pv / v; var = sum(b['v'] * ((b['h'] + b['l'] + b['c']) / 3 - vw) ** 2 for b in bars) / v
        return vw, math.sqrt(var)
    k6['vwap_day'] = vwap(today)
    # AVWAP: 1H barlardan en dusuk dip ve en yuksek tepe (son 120 saat)
    if H1:
        lo_i = min(range(len(H1)), key=lambda i: H1[i]['l']); hi_i = max(range(len(H1)), key=lambda i: H1[i]['h'])
        k6['avwap_low'] = (H1[lo_i]['l'], vwap(H1[lo_i:])[0]); k6['avwap_high'] = (H1[hi_i]['h'], vwap(H1[hi_i:])[0])
    # heat & kurutoga
    tbl = []
    for nm, b in (('15M', closed(M15)), ('1H', closed(H1)), ('4H', closed(H4)), ('1D', D1)):
        if len(b) < 50: continue
        h, hh, hb, ll, lb = heat(b)
        tbl.append((nm, h, hh, hb, ll, lb, kuru(b, 14), kuru(b, 21), kuru(b, 28), rsi([x['c'] for x in b])))
    k6['tbl'] = tbl
    if D1: k6['htf'] = D1[-1]['c'] - (max(x['h'] for x in D1[-14:]) + min(x['l'] for x in D1[-14:])) / 2
R['K6'] = k6

# ---------------- K3 akis ----------------
k3 = {}
cb = latest('coinbase_products_best_bid_ask')
dep = latest('spot_depth', symbol='BTCUSDT')
try:
    pb = {p['product_id']: p for p in cb['pricebooks']}
    cbm = (float(pb['BTC-USD']['bids'][0]['price']) + float(pb['BTC-USD']['asks'][0]['price'])) / 2
    ut = (float(pb['USDT-USD']['bids'][0]['price']) + float(pb['USDT-USD']['asks'][0]['price'])) / 2
    bnm = (float(dep['bids'][0][0]) + float(dep['asks'][0][0])) / 2
    k3['cb_raw'] = cbm - bnm; k3['cb_adj'] = cbm - bnm * ut; k3['cb_bp'] = 1e4 * (cbm - bnm * ut) / (bnm * ut)
except Exception: pass
okt = latest('market_get_trades', instId='BTC-USDT')
try:
    d = okt['data']; b = sum(float(x['sz']) for x in d if x['side'] == 'buy'); t = sum(float(x['sz']) for x in d)
    ts = [int(x['ts']) for x in d]; k3['okx_buy'] = 100 * b / t; k3['okx_span'] = (max(ts) - min(ts)) / 1000; k3['okx_vol'] = t
except Exception: pass
cbt = latest('coinbase_products_ticker', product_id='BTC-USD')
try:
    tr = cbt['trades']; b = sum(float(x['size']) for x in tr if x['side'] == 'BUY'); t = sum(float(x['size']) for x in tr)
    k3['cb_buy'] = 100 * b / t; k3['cb_vol'] = t   # Advanced Trade: side = taker (agresif) tarafi
except Exception: pass
if M15:
    cl = closed(M15)
    cvd = 0; ser = []
    for x in cl[-96:]:
        cvd += 2 * x['tb'] - x['v']; ser.append(cvd)
    k3['cvd_1h'] = ser[-1] - ser[-5] if len(ser) > 5 else None; k3['cvd_4h'] = ser[-1] - ser[-17] if len(ser) > 17 else None
    k3['cvd_24h'] = ser[-1]
    k3['bn_tb4'] = 100 * sum(x['tb'] for x in cl[-4:]) / sum(x['v'] for x in cl[-4:])
cmc = latest('get_global_metrics_latest')
try:
    e = cmc['trad_fi_flows']['etf_aum']['btc']; k3['etf_aum'] = (e['current'], e['history']['yesterday'], e['history']['last_week'])
    k3['fng'] = cmc['sentiment']['fear_greed']['current']['index']; k3['btcd'] = cmc['dominance']['btc']['current']
    k3['mcap24'] = cmc['market_size']['total_crypto_market_cap_usd']['percent_change']['24h']
except Exception: pass
R['K3'] = k3

# ---------------- K4 pozisyonlanma ----------------
k4 = {}
fr = latest('market_get_funding_rate', instId='BTC-USDT-SWAP')
try: x = fr['data'][0]; k4['okx_fr'] = float(x['fundingRate']) * 100; k4['okx_fr_sett'] = float(x['settFundingRate']) * 100
except Exception: pass
for bar in ('15m', '1H', '4H'):
    o = latest('market_get_oi_history', instId='BTC-USDT-SWAP', bar=bar)
    try:
        rows = o['data'][0]['rows']; k4['okx_oi'] = rows[0]['oiCcy']
        k4['oi_' + bar] = rows[0]['oiDeltaPct']
        if bar == '15m': k4['oi_1h_sum'] = sum(r['oiDeltaPct'] for r in rows[:4])
    except Exception: pass
hp = latest('market_price', symbol='BTC')
try: k4['hl_fr'] = float(hp.get('fundingRate')) * 100; k4['hl_oi'] = float(hp.get('openInterest'))
except Exception: pass
hoi = latest('live_official_oi', coin='BTC')
if isinstance(hoi, dict):
    try: h = hoi['history']; k4['hl_oi_6h'] = 100 * (h[-1]['openInterest'] / h[0]['openInterest'] - 1)
    except Exception: pass
pi = latest('premiumIndexKlineData', symbol='BTCUSDT')
try: k4['bn_prem'] = float(pi[-1][4]) * 100
except Exception: pass

# --- Binance USDS-M vadeli (hesap baglantisi, tool_execute) ---
b = bx('futures_usds.openInterestStatistics', symbol='BTCUSDT', period='1h')
if b:
    oi = [float(x['sumOpenInterest']) for x in b]
    k4['bn_oi'] = oi[-1]; k4['bn_oi_1h'] = 100*(oi[-1]/oi[-2]-1); k4['bn_oi_4h'] = 100*(oi[-1]/oi[-5]-1) if len(oi) > 4 else None
    k4['bn_oi_24h'] = 100*(oi[-1]/oi[0]-1)
b = bx('futures_usds.longShortRatio', symbol='BTCUSDT', period='1h')
if b: k4['bn_ls'] = float(b[-1]['longShortRatio']); k4['bn_ls_ch'] = float(b[-1]['longShortRatio']) - float(b[0]['longShortRatio'])
b = bx('futures_usds.topTraderLongShortRatioPositions', symbol='BTCUSDT', period='1h')
if b: k4['bn_top'] = float(b[-1]['longShortRatio']); k4['bn_top_ch'] = float(b[-1]['longShortRatio']) - float(b[0]['longShortRatio'])
b = bx('futures_usds.takerBuySellVolume', symbol='BTCUSDT', period='1h')
if b:
    k4['bn_ftaker4'] = 100*sum(float(x['buyVol']) for x in b[-4:])/sum(float(x['buyVol'])+float(x['sellVol']) for x in b[-4:])
    k4['bn_fcvd24'] = sum(float(x['buyVol'])-float(x['sellVol']) for x in b)
b = bx('futures_usds.basis', pair='BTCUSDT', contractType='PERPETUAL', period='1h')
if b: k4['bn_basis'] = float(b[-1]['basis'])
cbf = latest('coinbase_products_funding_history', product_id='BTC-PERPETUAL')
try: k4['cb_fr8'] = float(cbf['funding_rates'][-1]['funding_rate_8h'])*100
except Exception: pass
ls = latest('live_long_short_ratio', coin='BTC')
if isinstance(ls, dict):
    k4['hl_ls'] = ls.get('ratio'); k4['hl_vr'] = ls.get('volumeRatio')
    try: k4['hl_upnl_l'] = ls['longUnrealizedPnl']/1e6; k4['hl_upnl_s'] = ls['shortUnrealizedPnl']/1e6
    except Exception: pass
dm = latest('get_global_crypto_derivatives_metrics')
if isinstance(dm, dict):
    try:
        k4['g_oi'] = dm['totalOpenInterest']['current']; k4['g_oi24'] = dm['totalOpenInterest']['percentage_change_24h']
        l = dm['btc_liquidations']; k4['liq24'] = (l['total_usd_24h']['long'], l['total_usd_24h']['short'])
        k4['liq12'] = (l['total_usd_12h']['long'], l['total_usd_12h']['short'])
    except Exception: pass

# --- Birlesik (borsalar arasi) gorunum ---
def _bn_fr():
    for uid in reversed(order):
        n, inp = uses[uid]
        if 'tool_execute' in n and inp.get('toolName') == 'futures_usds.markPrice':
            r = _parse(results.get(uid))
            if isinstance(r, dict) and 'lastFundingRate' in r: return float(r['lastFundingRate']) * 100
    return None
k4['bn_fr'] = _bn_fr()
frs = {'Binance': k4.get('bn_fr'), 'OKX': k4.get('okx_fr'), 'HL': (k4['hl_fr'] * 8 if k4.get('hl_fr') is not None else None),
       'Coinbase': k4.get('cb_fr8')}
v = [x for x in frs.values() if x is not None]
k4['agg_fr'] = sum(v) / len(v) if v else None; k4['agg_fr_n'] = len(v)
ois = {'Binance': k4.get('bn_oi'), 'OKX': k4.get('okx_oi'), 'HL': k4.get('hl_oi')}
try: ois['OKX'] = float(ois['OKX'])
except Exception: ois['OKX'] = None
k4['agg_oi'] = sum(x for x in ois.values() if x)
ch = [(ois['Binance'], k4.get('bn_oi_4h')), (ois['OKX'], k4.get('oi_4H')), (ois['HL'], k4.get('hl_oi_6h'))]
ch = [(w, float(c)) for w, c in ch if w and c is not None]
k4['agg_oi_ch'] = sum(w * c for w, c in ch) / sum(w for w, _ in ch) if ch else None
ch1 = [(ois['Binance'], k4.get('bn_oi_1h')), (ois['OKX'], k4.get('oi_1h_sum'))]
ch1 = [(w, float(c)) for w, c in ch1 if w and c is not None]
k4['agg_oi_1h'] = sum(w * c for w, c in ch1) / sum(w for w, _ in ch1) if ch1 else None

# --- Ek baglantilar: Gemini, CoinGecko, FMP faiz, Alpha Vantage haber, Nansen, CMC atif ---
gm = latest('gemini_list_market_trades', symbol='BTCUSD')
try:
    bv = sum(float(x['amount']) for x in gm if x['type'] == 'buy'); sv = sum(float(x['amount']) for x in gm if x['type'] == 'sell')
    k3['gm_buy'] = 100 * bv / (bv + sv); k3['gm_vol'] = bv + sv
    k3['gm_span'] = (gm[0]['timestampms'] - gm[-1]['timestampms']) / 1000
except Exception: pass
cg = latest('get-coin-markets')
try:
    c = [x for x in cg['coins'] if x['id'] == 'bitcoin'][0]
    k3['cg_px'] = c['currentPrice']; k3['cg_vol'] = c['totalVolume']; k3['cg_dev'] = 100 * (c['currentPrice'] / price - 1) if price else None
except Exception: pass
k2x = {}
tr = latest('economics', endpoint='treasury-rates')
try:
    k2x['y10'] = tr[0]['year10']; k2x['y2'] = tr[0]['year2']; k2x['y10_ch'] = tr[0]['year10'] - tr[min(4, len(tr) - 1)]['year10']
    k2x['egri'] = tr[0]['year10'] - tr[0]['year2']
except Exception: pass
nw = latest('NEWS_SENTIMENT')
try:
    sc_ = []
    for a in nw['feed']:
        for t in a.get('ticker_sentiment', []):
            if t['ticker'] == 'CRYPTO:BTC': sc_.append(float(t['ticker_sentiment_score']))
    k2x['haber'] = sum(sc_) / len(sc_) if sc_ else None; k2x['haber_n'] = len(sc_)
except Exception: pass
ns = latest('token_recent_flows_summary')
try:
    txt = ns['result'] if isinstance(ns, dict) else str(ns)
    def _np(label):
        m = re.search(label + r'\*\* — Net Position: \*\*(LONG|SHORT) \$([\d.]+)([MBK])', txt)
        if not m: return None
        v = float(m.group(2)) * {'K': 1e-3, 'M': 1, 'B': 1e3}[m.group(3)]
        return v if m.group(1) == 'LONG' else -v
    k4['ns_smart'] = _np('Smart traders'); k4['ns_whale'] = _np('Whales')
except Exception: pass
at = latest('btc_price_move_attribution')
try: k2x['cmc_atif'] = (at.get('attribution_pack') or {}).get('conclusion') or at.get('conclusion')
except Exception: pass
R['K2x'] = k2x
R['K4'] = k4

# ---------------- K7 mikro yapi ----------------
k7 = {}
try:
    mid = (float(dep['bids'][0][0]) + float(dep['asks'][0][0])) / 2
    for pct in (0.25, 1.0):
        b = sum(float(q) for p, q in dep['bids'] if float(p) >= mid * (1 - pct / 100))
        a = sum(float(q) for p, q in dep['asks'] if float(p) <= mid * (1 + pct / 100))
        k7[f'd{pct}'] = (b, a)
    k7['depth_cover'] = 100 * (mid - float(dep['bids'][-1][0])) / mid
    k7['spread'] = float(dep['asks'][0][0]) - float(dep['bids'][0][0])
except Exception: pass
R['K7'] = k7

# ---------------- K8 skor & kurulumlar ----------------
def sgn(x, thr=0): return 0 if x is None or abs(x) <= thr else (1 if x > 0 else -1)
A15 = k1.get('atr15') or 100; A1 = k1.get('atr1h') or 300
cl = closed(M15)
# --- kurulum tespiti (supurme + geri alma) ---
setups = []
if cl and 'PDH' in k6:
    last = cl[-1]; lv = {'PDH': k6['PDH'], 'PDL': k6['PDL']}
    if k6.get('vp_prev'): lv.update(pVAH=k6['vp_prev'][1], pVAL=k6['vp_prev'][2])
    if 'PWH' in k6: lv.update(PWH=k6['PWH'], PWL=k6['PWL'])
    recent = cl[-8:]; before = cl[-24:-8]
    for nm, L in lv.items():
        was_below = before and all(x['c'] < L for x in before); was_above = before and all(x['c'] > L for x in before)
        if was_below and any(x['h'] > L for x in recent) and last['c'] < L and max(x['h'] for x in recent) - L < 2 * A15:
            setups.append(('S', 'SUPURME', nm, L, max(x['h'] for x in recent)))
        if was_above and any(x['l'] < L for x in recent) and last['c'] > L and L - min(x['l'] for x in recent) < 2 * A15:
            setups.append(('L', 'SUPURME', nm, L, min(x['l'] for x in recent)))
# denge rejiminde VWAP ±2σ ters islem adayi
vw = k6.get('vwap_day')
if vw and vw[0] and price and k1.get('rejim') == 'DENGE':
    if price >= vw[0] + 2 * vw[1]: setups.append(('S', 'ORTALAMA', 'VWAP+2σ', vw[0] + 2 * vw[1], price))
    if price <= vw[0] - 2 * vw[1]: setups.append(('L', 'ORTALAMA', 'VWAP-2σ', vw[0] - 2 * vw[1], price))
R['setups'] = setups

def score(D):  # D = +1 long, -1 short
    sc, why = {}, {}
    # Makro (1)
    m = 0
    try:
        aum = [float(str(x).split()[0]) for x in k3['etf_aum']]
        m += 0.5 if sgn(aum[0] - aum[1]) == D else 0
    except Exception: pass
    try: m += 0.5 if sgn(float(str(k3['mcap24']).strip('%'))) == D else 0
    except Exception: pass
    if k2x.get('y10_ch') is not None and sgn(-k2x['y10_ch'], 0.05) == D: m += 0.5   # faiz dususu BTC lehine
    if k2x.get('haber') is not None and sgn(k2x['haber'], 0.15) == D: m += 0.5
    sc['makro'] = min(1, m)
    # Spot (2) - bagimsiz borsa sayisi
    sigs = {'CB_prim': sgn(k3.get('cb_bp'), 3), 'BN_CVD4s': sgn(k3.get('cvd_4h'), 100),
            'BN_taker1s': sgn((k3.get('bn_tb4') or 50) - 50, 3)}
    if (k3.get('okx_span') or 0) >= 60: sigs['OKX_alis'] = sgn((k3.get('okx_buy') or 50) - 50, 10)
    if (k3.get('cb_vol') or 0) >= 2: sigs['CB_alis'] = sgn((k3.get('cb_buy') or 50) - 50, 10)
    if (k3.get('gm_vol') or 0) >= 1: sigs['GM_alis'] = sgn((k3.get('gm_buy') or 50) - 50, 10)
    agree = [k for k, v in sigs.items() if v == D]
    sc['spot'] = min(2, 0.5 * len(agree)); why['spot'] = agree
    exch = {k.split('_')[0] for k in agree}; why['spot_borsa'] = len(exch)
    # Turev (2): funding (kontrarian), OI-fiyat iliskisi, perp prim, opsiyon skew
    t = 0; fr_ = k4.get('agg_fr') if k4.get('agg_fr') is not None else (k4.get('okx_fr') or 0)
    if (D == -1 and fr_ > 0.01) or (D == 1 and fr_ < -0.005): t += 0.5
    pchg = (price - c1h[-5]) if len(c1h) > 5 and price else 0
    oi1 = k4.get('agg_oi_1h') if k4.get('agg_oi_1h') is not None else (k4.get('oi_1h_sum') or 0)
    if sgn(pchg) == D and oi1 > 0.3: t += 0.5          # yeni pozisyonla trend
    if sgn(k4.get('bn_prem'), 0.02) == D: t += 0.5
    if k5.get('skew') and sgn(k5['skew'][0], 3) == D: t += 0.5
    # Kalabalik (perakende L/S) kontrarian: perakende uzun yigilmasi + top trader azaltiyorsa short lehine
    if k4.get('bn_ls') and k4.get('bn_top_ch') is not None:
        if D == -1 and k4['bn_ls'] > 2 and k4['bn_top_ch'] < 0: t += 0.5
        if D == 1 and k4['bn_ls'] < 1 and k4['bn_top_ch'] > 0: t += 0.5
    # Vadeli taker teyidi
    if sgn((k4.get('bn_ftaker4') or 50) - 50, 2) == D: t += 0.5
    if sgn(k4.get('ns_smart'), 5) == D: t += 0.5       # Nansen akilli para net yonu
    sc['turev'] = min(2, t)
    # HTF (2)
    h = 0
    if k1.get('ema50_1d') and price: h += 1 if sgn(price - k1['ema50_1d']) == D else 0
    if k1.get('ema50_4h') and price: h += 1 if sgn(price - k1['ema50_4h']) == D else 0
    sc['htf'] = h
    # Konsept (2)
    mine = [x for x in setups if (x[0] == 'L') == (D == 1)]
    sc['konsept'] = 2 if mine else 0; why['konsept'] = mine
    # Icra (1)
    d25 = k7.get('d0.25', (0, 0))
    sc['icra'] = 1 if (k7.get('spread') or 99) < 5 and min(d25) >= 20 else 0.5
    tot = sum(sc.values()); layers = sum(1 for k in ('makro', 'spot', 'turev', 'htf', 'konsept') if sc[k] > 0)
    ok = tot >= 7 and layers >= 3 and sc['konsept'] > 0 and why['spot_borsa'] >= 2
    return tot, sc, why, layers, ok

def plan(D):
    """5R limit: S yapisal stop, T ilk guclu karsi seviye - tampon."""
    if not price: return None
    sup = [v for v in (k6.get('PDL'), (k6.get('vp_today') or [None]*3)[2], vw[0] - 2 * vw[1] if vw and vw[0] else None,
                       min(x['l'] for x in cl[-96:]) if cl else None, k5.get('pw', [[None]])[0][0] if k5.get('pw') else None) if v and v < price]
    res = [v for v in (k6.get('PDH'), (k6.get('vp_today') or [None]*3)[1], vw[0] + 2 * vw[1] if vw and vw[0] else None,
                       (k6.get('vp_prev') or [None]*3)[2], max(x['h'] for x in cl[-24:]) if cl else None) if v and v > price]
    if D == -1:
        if not res or not sup: return None
        zone = min(res); S = zone + 0.5 * A15; T = max(sup) + 0.1 * A15
    else:
        if not res or not sup: return None
        zone = max(sup); S = zone - 0.5 * A15; T = min(res) - 0.1 * A15
    E = (T + 5 * S) / 6; d = abs(E - S)
    if d <= 0: return None
    q = math.floor(200 / d * 100) / 100
    return dict(zone=zone, E=E, S=S, T=T, d=d, q=q, risk=q * d, TP3=E + 5 * d * D, TP1=E + d * D, TP2=E + 3 * d * D,
                inv=S, lev=q * E / 5000)
R['plan'] = plan

# ---------------- RAPOR ----------------
def P(*a): print(*a)
utc = datetime.now(timezone.utc); trt = utc + timedelta(hours=3)
P(f"=== BTC v8 | {utc:%Y-%m-%d %H:%M} UTC / {trt:%H:%M} TR | fiyat {f0(price)} ===")
P(f"K1 REJIM: {k1.get('rejim')} | ATR15 {f0(k1['atr15'])} 1H {f0(k1['atr1h'])} 4H {f0(k1['atr4h'])} 1D {f0(k1['atr1d'])}")
P(f"   RV: 24h(1H) {f2(k1['rv1h_24'])}% 7g {f2(k1['rv1d_7'])}% 30g {f2(k1['rv1d_30'])}% | IV30(OKX) {f2(k1['dvol'])} (24s {f2(k1['dvol_24h'])})")
P(f"   Korelasyon gunluk(30): QQQ {f2(k1['corr_qqq'])} (n={k1['n_qqq']}) UUP {f2(k1['corr_uup'])} (n={k1['n_uup']}) | EMA50 1H {f0(k1['ema50_1h'])} 4H {f0(k1['ema50_4h'])} 1D {f0(k1['ema50_1d'])}")
P(f"K2 KATALIZOR: {k2['events'] or 'yuksek etkili USD olayi yok (24s)'} | opsiyon vadesi {k5.get('near')} {f0(k5.get('near_oi'))} BTC OI")
P(f"K3 AKIS: CB prim ham {f2(k3.get('cb_raw'))} duz {f2(k3.get('cb_adj'))} ({f2(k3.get('cb_bp'))} bp) | CB agresif alis {f2(k3.get('cb_buy'))}% ({f2(k3.get('cb_vol'))} BTC)")
P(f"   OKX agresif alis {f2(k3.get('okx_buy'))}% ({f0(k3.get('okx_span'))} sn, {f2(k3.get('okx_vol'))} BTC) | Binance taker alis son1s {f2(k3.get('bn_tb4'))}%")
P(f"   Binance CVD 1s {f0(k3.get('cvd_1h'))} 4s {f0(k3.get('cvd_4h'))} 24s {f0(k3.get('cvd_24h'))} BTC | ETF AUM {k3.get('etf_aum')} | F&G {k3.get('fng')} | BTC.D {k3.get('btcd')} | mcap24 {k3.get('mcap24')}")
P(f"   Gemini agresif alis {f2(k3.get('gm_buy'))}% ({f2(k3.get('gm_vol'))} BTC, {f0(k3.get('gm_span'))} sn) | CoinGecko {f0(k3.get('cg_px'))} (sapma {f2(k3.get('cg_dev'))}%) hacim24 {f0((k3.get('cg_vol') or 0)/1e9)} G$")
P(f"MAKRO+: ABD 10Y {k2x.get('y10')} (5g {f2(k2x.get('y10_ch'))}) 2Y {k2x.get('y2')} egri {f2(k2x.get('egri'))} | haber duyarliligi {f2(k2x.get('haber'))} (n={k2x.get('haber_n')}) | CMC atif: {k2x.get('cmc_atif') or 'N/A'}")
P(f"   Nansen HL net: akilli trader {f0(k4.get('ns_smart'))} M$ | balina {f0(k4.get('ns_whale'))} M$")
P(f"K4 POZISYON: OKX funding {k4.get('okx_fr', 0):.4f}% (son {k4.get('okx_fr_sett', 0):.4f}%) | HL funding {k4.get('hl_fr', 0):.4f}% | Binance prim {f2(k4.get('bn_prem'))}%")
P(f"   BIRLESIK: funding ort {f2(k4.get('agg_fr') and k4['agg_fr']*100)} bp/8s ({k4.get('agg_fr_n')} borsa) | OI {f0(k4.get('agg_oi'))} BTC (1s {f2(k4.get('agg_oi_1h'))}% 4s {f2(k4.get('agg_oi_ch'))}%) | spot+vadeli CVD24 {f0((k3.get('cvd_24h') or 0)+(k4.get('bn_fcvd24') or 0))} BTC")
P(f"   Binance vadeli OI {f0(k4.get('bn_oi'))} BTC (1s {f2(k4.get('bn_oi_1h'))}% 4s {f2(k4.get('bn_oi_4h'))}% 24s {f2(k4.get('bn_oi_24h'))}%) | L/S hesap {f2(k4.get('bn_ls'))} (24s {f2(k4.get('bn_ls_ch'))}) | top trader poz {f2(k4.get('bn_top'))} (24s {f2(k4.get('bn_top_ch'))})")
P(f"   Binance vadeli taker alis son4s {f2(k4.get('bn_ftaker4'))}% | vadeli CVD24 {f0(k4.get('bn_fcvd24'))} BTC | baz {f2(k4.get('bn_basis'))}$ | Coinbase perp funding8s {k4.get('cb_fr8', 0):.4f}%")
P(f"   HL L/S hesap {f2(k4.get('hl_ls'))} hacim {f2(k4.get('hl_vr'))} | HL uPnL long {f0(k4.get('hl_upnl_l'))}M$ short {f0(k4.get('hl_upnl_s'))}M$ | Global OI {k4.get('g_oi')} ({k4.get('g_oi24')}) | BTC lik 24s L/S {k4.get('liq24')} 12s {k4.get('liq12')}")
P(f"   OKX OI {f0(k4.get('okx_oi'))} BTC  15m {k4.get('oi_15m')}% 1s {f2(k4.get('oi_1h_sum'))}% 4H {k4.get('oi_4H')}% | HL OI {f0(k4.get('hl_oi'))} (6s {f2(k4.get('hl_oi_6h'))}%)")
if 'err' in k5: P('K5 OPSIYON: N/A', k5['err'])
else:
    P(f"K5 OPSIYON (OKX, toplam OI {f0(k5.get('tot_oi'))} BTC): yakin {k5['near']} ATM IV {f2(k5['near_atm'])} maxpain {f0(k5['near_mp'])} | buyuk {k5['big']} ({f0(k5['big_oi'])} BTC) ATM IV {f2(k5['big_atm'])} maxpain {f0(k5['big_mp'])}")
    P(f"   25d skew (C-P) {f2(k5['skew'][0])} vol | P/C OI {f2(k5['pcr'])} | vade yapisi (30g-yakin) {f2(k5['term'])} | GEX(30g) {f2(k5['gex_musd'])} M$/%1 | gamma flip {f0(k5['flip'])}")
    P(f"   Call duvarlari {[(int(k), round(v)) for k, v in k5['cw']]} | Put duvarlari {[(int(k), round(v)) for k, v in k5['pw']]}")
P(f"K6 YAPI: PDH {f0(k6.get('PDH'))} PDL {f0(k6.get('PDL'))} | DO {f0(k6.get('DO'))} WO {f0(k6.get('WO'))} | PWH {f0(k6.get('PWH'))} PWL {f0(k6.get('PWL'))}")
for nm in ('vp_prev', 'vp_today', 'vp_48h'):
    v = k6.get(nm)
    if v: P(f"   {nm}: POC {f0(v[0])} VAH {f0(v[1])} VAL {f0(v[2])}")
vw = k6.get('vwap_day')
if vw and vw[0]: P(f"   Gun VWAP {f0(vw[0])} ±1σ {f0(vw[0]-vw[1])}/{f0(vw[0]+vw[1])} ±2σ {f0(vw[0]-2*vw[1])}/{f0(vw[0]+2*vw[1])}")
if 'avwap_low' in k6: P(f"   AVWAP dip {f0(k6['avwap_low'][0])} -> {f0(k6['avwap_low'][1])} | AVWAP tepe {f0(k6['avwap_high'][0])} -> {f0(k6['avwap_high'][1])}")
P("   Zaman | Heat% | Tepe(bar) | Dip(bar) | K14 | K21 | K28 | RSI")
for r in k6.get('tbl', []):
    P(f"   {r[0]:>3} | {r[1]:.0f} | {r[2]:,.0f}({r[3]}) | {r[4]:,.0f}({r[5]}) | {r[6]:+.0f} | {r[7]:+.0f} | {r[8]:+.0f} | {r[9]:.0f}")
P(f"   HTF {f0(k6.get('htf'))}")
P(f"K7 MIKRO: spread {f2(k7.get('spread'))} | derinlik ±0.25% bid/ask {tuple(round(x,1) for x in k7.get('d0.25', (0, 0)))} ±1% {tuple(round(x,1) for x in k7.get('d1.0', (0, 0)))} (defter kapsami {f2(k7.get('depth_cover'))}%)")
P(f"KURULUM SINYALLERI: {setups or 'yok'}")
for D, nm in ((-1, 'SHORT'), (1, 'LONG')):
    tot, sc_, why, layers, ok = score(D)
    P(f"K8 {nm}: {tot:.1f}/10 {sc_} katman={layers} spot_borsa={why['spot_borsa']} {why['spot']} -> {'ISLEM' if ok else 'BEKLE'}")
    p = plan(D)
    if p: P(f"   plan {nm}: bolge {p['zone']:,.0f} | E {p['E']:,.0f} S {p['S']:,.0f} d {p['d']:,.0f} | {p['q']} BTC (${p['risk']:.0f}) | TP1 {p['TP1']:,.0f} TP2 {p['TP2']:,.0f} TP3 {p['TP3']:,.0f} | 15m kapanis {p['inv']:,.0f} otesi = FIKIR BOZULDU")

# ---------------- OLCUM: sinyal kaydi (kalibrasyon icin) ----------------
try:
    import csv, os
    fn = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sinyaller.csv')
    new = not os.path.exists(fn)
    with open(fn, 'a', newline='') as f:
        w = csv.writer(f)
        if new: w.writerow(['utc', 'fiyat', 'rejim', 'short_skor', 'long_skor', 'karar', 'kurulumlar', 'yon', 'E', 'S', 'TP3', 'miktar', 'agg_fr', 'agg_oi_4s', 'bn_ls', 'cvd24'])
        ss, sl = score(-1), score(1)
        def tot(x): return round(x[0], 1)
        best = max((tot(ss), -1), (tot(sl), 1))
        p = plan(best[1]) or {}
        karar = 'ISLEM' if (ss[4] or sl[4]) else 'BEKLE'
        w.writerow([utc.strftime('%Y-%m-%d %H:%M'), round(price or 0), k1.get('rejim'), tot(ss), tot(sl), karar,
                    ';'.join(f'{a}-{b}-{c}' for a, b, c, *_ in setups), 'SHORT' if best[1] == -1 else 'LONG',
                    round(p.get('E', 0)), round(p.get('S', 0)), round(p.get('TP3', 0)), p.get('q'),
                    k4.get('agg_fr'), k4.get('agg_oi_ch'), k4.get('bn_ls'), k3.get('cvd_24h')])
except Exception as ex:
    print('sinyal kaydi hatasi:', ex)
