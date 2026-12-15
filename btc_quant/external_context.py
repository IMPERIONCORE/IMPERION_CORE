"""Public cross-venue snapshots; no credentials or paid APIs."""
import json,time
from urllib.request import urlopen
SOURCES={
"bybit_ticker":"https://api.bybit.com/v5/market/tickers?category=linear&symbol=BTCUSDT",
"okx_ticker":"https://www.okx.com/api/v5/market/ticker?instId=BTC-USDT-SWAP",
"okx_oi":"https://www.okx.com/api/v5/public/open-interest?instType=SWAP&instId=BTC-USDT-SWAP",
"okx_funding":"https://www.okx.com/api/v5/public/funding-rate?instId=BTC-USDT-SWAP",
"deribit_volatility":"https://www.deribit.com/api/v2/public/get_volatility_index_data?currency=BTC&resolution=3600",
"fear_greed":"https://api.alternative.me/fng/?limit=1",
}
def collect():
    result={}
    for name,url in SOURCES.items():
        if name=="deribit_volatility":
            now=int(time.time()*1000);url+=f"&start_timestamp={now-86400000}&end_timestamp={now}"
        try:
            with urlopen(url,timeout=12) as r:d=json.load(r)
            if not isinstance(d,dict) or d.get("error") or str(d.get("code","0"))!="0" or d.get("retCode",0)!=0:raise ValueError("Provider error")
            result[name]={"status":"received_unvalidated","received_ms":int(time.time()*1000),"raw":d}
        except Exception as e:result[name]={"status":"unavailable","error":type(e).__name__}
    return result
if __name__=="__main__":print(json.dumps(collect()))
