"""Closed-bar indicators, research only."""
from statistics import mean,pstdev
from market_research import ema
def wilder(x,n=14):
    if len(x)<n:raise ValueError("insufficient data")
    a=mean(x[:n])
    for v in x[n:]:a+=(v-a)/n
    return a
def analyze(b):
    c=[x["c"] for x in b]
    if len(c)<60:raise ValueError("insufficient bars")
    tr=[];up=[];down=[];g=[];l=[]
    for p,q in zip(b,b[1:]):
        tr.append(max(q["h"]-q["l"],abs(q["h"]-p["c"]),abs(q["l"]-p["c"])))
        u=q["h"]-p["h"];d=p["l"]-q["l"]
        up.append(u if u>max(d,0) else 0);down.append(d if d>max(u,0) else 0)
        g.append(max(q["c"]-p["c"],0));l.append(max(p["c"]-q["c"],0))
    atr=wilder(tr);gain=wilder(g);loss=wilder(l)
    dx=[]
    for i in range(14,len(tr)+1):
        a=wilder(up[:i]);d=wilder(down[:i]);dx.append(100*abs(a-d)/(a+d) if a+d else 0)
    mac=[ema(c[:i],12)-ema(c[:i],26) for i in range(26,len(c)+1)]
    m=mean(c[-20:]);sd=pstdev(c[-20:]);v=sum(x["v"] for x in b[-24:])
    return {"atr":atr,"rsi":100*gain/(gain+loss) if gain+loss else 50,"adx":wilder(dx),"plus_di":100*wilder(up)/atr if atr else 0,"minus_di":100*wilder(down)/atr if atr else 0,"macd":mac[-1],"macd_signal":ema(mac,9),"bollinger":[m-2*sd,m,m+2*sd],"rolling_vwap_proxy":sum((x["h"]+x["l"]+x["c"])/3*x["v"] for x in b[-24:])/v if v else None}
