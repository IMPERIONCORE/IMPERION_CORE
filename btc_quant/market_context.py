"""Public REST derivatives and order book snapshots. Not a streaming feed."""
from market_research import get
from time import time
def book(market):
    prefix="/api/v3" if market=="spot" else "/fapi/v1"
    d=get(market,prefix+"/depth",symbol="BTCUSDT",limit=100)
    bids=[(float(p),float(q)) for p,q in d["bids"]];asks=[(float(p),float(q)) for p,q in d["asks"]]
    if not bids or not asks or bids[0][0]>=asks[0][0]:raise ValueError("Invalid book")
    mid=(bids[0][0]+asks[0][0])/2
    bands={}
    for bp in (5,10,25,50):
        buy=sum(p*q for p,q in bids if p>=mid*(1-bp/10000))
        sell=sum(p*q for p,q in asks if p<=mid*(1+bp/10000))
        bands[str(bp)]={"bid_notional":buy,"ask_notional":sell,"imbalance":(buy-sell)/(buy+sell) if buy+sell else None,"coverage_complete":bids[-1][0]<=mid*(1-bp/10000) and asks[-1][0]>=mid*(1+bp/10000)}
    return {"mid":mid,"spread_bps":(asks[0][0]-bids[0][0])/mid*10000,"bands":bands,"update_id":d["lastUpdateId"],"received_ms":int(time()*1000)}
def derivatives():
    out={}
    for name,path in {"oi":"/fapi/v1/openInterest","mark":"/fapi/v1/premiumIndex","funding":"/fapi/v1/fundingRate","oi_history":"/futures/data/openInterestHist","global_ratio":"/futures/data/globalLongShortAccountRatio","top_account_ratio":"/futures/data/topLongShortAccountRatio","top_position_ratio":"/futures/data/topLongShortPositionRatio","taker_ratio":"/futures/data/takerlongshortRatio","basis":"/futures/data/basis"}.items():
        params={"symbol":"BTCUSDT"}
        if path.startswith("/futures/data/"):params.update(period="1h",limit=48)
        if name=="basis":params.pop("symbol");params.update(pair="BTCUSDT",contractType="PERPETUAL")
        if name=="funding":params["limit"]=48
        try:out[name]={"data":get("futures",path,**params),"received_ms":int(time()*1000)}
        except Exception as e:out[name]={"data":None,"error":type(e).__name__}
    return out
