"""Aggregate trade profile; coverage must be supplied by caller."""
from decimal import Decimal
def profile(events,step="10",complete=False):
    tick=Decimal(step)
    if tick<=0:raise ValueError("invalid bin")
    bins={};seen=set();delta=0.;volume=0.
    for e in events:
        if e["kind"]!="aggTrade":continue
        key=(e["source"],e["trade_id"])
        if key in seen:continue
        seen.add(key)
        p=Decimal(str(e["price"]));q=float(e["signed_btc"])
        k=str((p//tick)*tick)
        row=bins.setdefault(k,{"buy":0.,"sell":0.})
        row["buy" if q>0 else "sell"]+=abs(q);delta+=q;volume+=abs(q)
    if not bins:return {"status":"missing","cvd":None}
    levels=sorted(bins,key=Decimal);vol=lambda k:bins[k]["buy"]+bins[k]["sell"]
    poc=max(levels,key=vol);i=j=levels.index(poc);total=vol(poc)
    while total<volume*.7 and (i>0 or j<len(levels)-1):
        if j==len(levels)-1 or (i>0 and vol(levels[i-1])>=vol(levels[j+1])):i-=1;total+=vol(levels[i])
        else:j+=1;total+=vol(levels[j])
    return {"status":"complete" if complete else "partial","cvd":delta,"volume":volume,"poc":poc,"val":levels[i],"vah":levels[j],"bins":bins}
