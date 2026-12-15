"""Read-only streaming collector. Requires websockets. No order endpoints."""
import asyncio,json,time,sqlite3
import websockets
URLS={
"spot":"wss://stream.binance.com:9443/stream?streams=btcusdt@aggTrade/btcusdt@depth20@100ms",
"futures_market":"wss://fstream.binance.com/market/stream?streams=btcusdt@aggTrade/btcusdt@markPrice@1s/btcusdt@forceOrder",
"futures_depth":"wss://fstream.binance.com/public/stream?streams=btcusdt@depth20@100ms"}
def normalize(source,msg):
    d=msg.get("data",msg); kind=d.get("e","depth_snapshot")
    out={"source":source,"kind":kind,"received_ms":int(time.time()*1000),"raw":d}
    if kind=="aggTrade":
        p,q=float(d["p"]),float(d["q"])
        if p<=0 or q<=0:raise ValueError("invalid trade")
        out.update(trade_id=int(d["a"]),event_ms=int(d["T"]),signed_btc=(-q if d["m"] else q),price=p)
    elif kind=="forceOrder":
        o=d["o"];out.update(event_ms=int(o["T"]),observed_filled_btc=float(o["z"]),average_price=float(o["ap"]),liquidated_side="long" if o["S"]=="SELL" else "short",coverage="snapshot_only")
    return out
async def stream(source,url,db):
    delay=1
    while True:
        try:
            async with websockets.connect(url,open_timeout=15,ping_interval=20,ping_timeout=20) as ws:
                delay=1
                while True:
                    msg=json.loads(await asyncio.wait_for(ws.recv(),timeout=30))
                    event=normalize(source,msg)
                    # Depth is a partial snapshot, not a synchronized full book.
                    if event["kind"] in ("depth_snapshot","depthUpdate"):continue
                    db.execute("INSERT INTO events(source,kind,received,payload) VALUES(?,?,?,?)",(source,event["kind"],event["received_ms"],json.dumps(event)))
                    db.commit()
        except asyncio.CancelledError:raise
        except Exception as e:
            print(json.dumps({"source":source,"status":"disconnected","error":type(e).__name__}),flush=True)
            await asyncio.sleep(delay);delay=min(delay*2,60)
async def main():
    import os
    db=sqlite3.connect(os.getenv("EVENT_DB","events.sqlite"))
    db.execute("CREATE TABLE IF NOT EXISTS events(source TEXT,kind TEXT,received INTEGER,payload TEXT)")
    db.commit()
    await asyncio.gather(*(stream(k,v,db) for k,v in URLS.items()))
if __name__=="__main__":asyncio.run(main())
