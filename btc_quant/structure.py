"""Original closed-bar price action research, not a commercial indicator clone."""
from statistics import mean
def analyze(bars, pivot=3, gap_atr=0.15):
    if len(bars)<30: raise ValueError("Insufficient bars")
    highs=[]; lows=[]; zones=[]; events=[]; trend=0; broken=set()
    for i,b in enumerate(bars):
        if i<2: continue
        j=i-pivot
        if j>=pivot:
            w=bars[j-pivot:j+pivot+1]
            for key,seq,fn in (("h",highs,max),("l",lows,min)):
                v=bars[j][key]
                if v==fn(x[key] for x in w) and sum(x[key]==v for x in w)==1:
                    seq.append((j,v))
        atr=mean(max(bars[k]["h"]-bars[k]["l"],abs(bars[k]["h"]-bars[k-1]["c"]),abs(bars[k]["l"]-bars[k-1]["c"])) for k in range(max(1,i-13),i+1))
        for seq,side in ((highs,1),(lows,-1)):
            if not seq: continue
            idx,level=seq[-1]
            if (idx,side) in broken: continue
            if side*(b["c"]-level)>0:
                events.append(dict(i=i,type="CHOCH" if trend==-side else "BOS",side=side,level=level))
                trend=side; broken.add((idx,side))
            elif side*(b["h" if side==1 else "l"]-level)>0 and side*(b["c"]-level)<0:
                events.append(dict(i=i,type="SWEEP",side=-side,level=level))
        for z in zones:
            if z["state"]=="invalid": continue
            if i-z["i"]>200: z["state"]="invalid";continue
            crossed=b["c"]<z["lo"] if z["side"]==1 else b["c"]>z["hi"]
            if crossed:
                if z["state"]=="FVG":
                    z["state"]="IFVG";z["side"]*=-1;z["inverted_at"]=i
                    events.append(dict(i=i,type="IFVG",side=z["side"],lo=z["lo"],hi=z["hi"]))
                else:z["state"]="invalid"
            elif z["state"]=="IFVG" and b["l"]<=z["hi"] and b["h"]>=z["lo"]:
                events.append(dict(i=i,type="IFVG_RETEST",side=z["side"],lo=z["lo"],hi=z["hi"]))
        for side,lo,hi in ((1,bars[i-2]["h"],b["l"]),(-1,b["h"],bars[i-2]["l"])):
            if hi-lo>gap_atr*atr: zones.append(dict(i=i,lo=lo,hi=hi,side=side,state="FVG"))
    levels=[]
    for seq,kind in ((highs,"resistance"),(lows,"support")):
        for j,v in seq:
            match=next((z for z in levels if z["kind"]==kind and abs(z["price"]-v)<=0.25*atr),None)
            if match:
                n=match["touches"];match["price"]=(match["price"]*n+v)/(n+1);match["touches"]+=1
            else:levels.append(dict(kind=kind,price=v,touches=1))
    return dict(trend=trend,events=events[-100:],zones=[z for z in zones if z["state"]!="invalid"],levels=levels)
