"""Public BTC market research; no order execution."""
import json, time, math, statistics
from urllib.request import urlopen
from urllib.parse import urlencode

HOUR=3600000
def get(market,path,**params):
    base={"spot":"https://api.binance.com","futures":"https://fapi.binance.com"}[market]
    with urlopen(base+path+"?"+urlencode(params),timeout=15) as r:
        return json.load(r)

def candles(market,interval,now,limit=300):
    hours={"1h":1,"4h":4,"12h":12}[interval]
    step=hours*HOUR
    path="/api/v3/klines" if market=="spot" else "/fapi/v1/klines"
    rows=get(market,path,symbol="BTCUSDT",interval=interval,limit=limit)
    bars=[dict(t=int(r[0]),o=float(r[1]),h=float(r[2]),l=float(r[3]),c=float(r[4]),v=float(r[5]),buy=float(r[9]),end=int(r[6])) for r in rows if int(r[6])<now]
    if len(bars)<200 or bars[-1]["t"] != (now//step-1)*step:
        raise ValueError("Missing or stale candles")
    for i,b in enumerate(bars):
        if not all(math.isfinite(b[k]) for k in ("o","h","l","c","v","buy")) or not (0<b["l"]<=min(b["o"],b["c"])<=max(b["o"],b["c"])<=b["h"] and 0<=b["buy"]<=b["v"]):
            raise ValueError("Invalid candle")
        if i and b["t"]-bars[i-1]["t"]!=step: raise ValueError("Candle gap")
    return bars

def ema(values,n):
    a=2/(n+1)
    x=statistics.mean(values[:n])
    for v in values[n:]: x+=a*(v-x)
    return x

def features(b):
    c=[x["c"] for x in b]
    fast,slow=ema(c,20),ema(c,50)
    tr=[max(x["h"]-x["l"],abs(x["h"]-p["c"]),abs(x["l"]-p["c"])) for p,x in zip(b,b[1:])]
    atr=statistics.mean(tr[-14:])
    changes=[y-x for x,y in zip(c,c[1:])][-14:]
    gain=sum(max(x,0) for x in changes); loss=sum(max(-x,0) for x in changes)
    rsi=100*gain/(gain+loss) if gain+loss else 50
    prev=b[-21:-1]; hi=max(x["h"] for x in prev); lo=min(x["l"] for x in prev)
    last=b[-1]; v=sum(x["v"] for x in b[-20:]); delta=sum(2*x["buy"]-x["v"] for x in b[-20:])
    pivots_h=[];pivots_l=[]
    for i in range(2,len(b)-2):
        window=b[i-2:i+3]
        if b[i]["h"]>max(x["h"] for j,x in enumerate(window) if j!=2):pivots_h.append(b[i]["h"])
        if b[i]["l"]<min(x["l"] for j,x in enumerate(window) if j!=2):pivots_l.append(b[i]["l"])
    structure=0
    if len(pivots_h)>=2 and len(pivots_l)>=2:
        if pivots_h[-1]>pivots_h[-2] and pivots_l[-1]>pivots_l[-2]:structure=1
        if pivots_h[-1]<pivots_h[-2] and pivots_l[-1]<pivots_l[-2]:structure=-1
    return dict(close=c[-1],ema20=fast,ema50=slow,trend=1 if c[-1]>fast>slow else -1 if c[-1]<fast<slow else 0,structure=structure,atr=atr,rsi_simple=rsi,range_high=hi,range_low=lo,breakout=1 if c[-1]>hi else -1 if c[-1]<lo else 0,sweep=1 if last["l"]<lo<c[-1] else -1 if last["h"]>hi>c[-1] else 0,fvg=1 if last["l"]>b[-3]["h"] else -1 if last["h"]<b[-3]["l"] else 0,delta_ratio=delta/v if v else None,relative_volume=last["v"]/statistics.mean(x["v"] for x in prev) if sum(x["v"] for x in prev)>0 else None,confirmed_swing_high=pivots_h[-1] if pivots_h else None,confirmed_swing_low=pivots_l[-1] if pivots_l else None)

def snapshot():
    now=int(time.time()*1000)
    result={"as_of_ms":now,"mode":"research_only","markets":{}}
    for market in ("spot","futures"):
        result["markets"][market]={tf:features(candles(market,tf,now)) for tf in ("12h","4h","1h")}
    result["derivatives"]={"open_interest":get("futures","/fapi/v1/openInterest",symbol="BTCUSDT"),"premium":get("futures","/fapi/v1/premiumIndex",symbol="BTCUSDT")}
    return result

if __name__=="__main__":
    print(json.dumps(snapshot(),allow_nan=False))
