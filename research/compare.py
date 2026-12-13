import json, time, urllib.request
def get(u):
    with urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"price-check"}),timeout=10) as r: return json.loads(r.read())
now=time.time(); s=int(now//300*300); print("now",time.strftime("%H:%M:%S",time.localtime(now)),"window start",time.strftime("%H:%M",time.localtime(s)),"| target 46861.50")
def show(name,f):
    try: print(f"{name:26}",f())
    except Exception as e: print(f"{name:26} error {e}")
show("Binance BTCUSDT open/last",lambda:(get(f"https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&startTime={s*1000}&limit=1")[0][1],get("https://data-api.binance.vision/api/v3/ticker/price?symbol=BTCUSDT")["price"]))
show("Binance BTCUSDC open/last",lambda:(get(f"https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDC&interval=1m&startTime={s*1000}&limit=1")[0][1],get("https://data-api.binance.vision/api/v3/ticker/price?symbol=BTCUSDC")["price"]))
show("Coinbase BTC-USD open/last",lambda:([c for c in get(f"https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60&start={s}&end={s+60}") if c[0]==s][0][3],get("https://api.exchange.coinbase.com/products/BTC-USD/ticker")["price"]))
show("Kraken XBTUSD open/last",lambda:([c for c in get(f"https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1&since={s-60}")["result"]["XXBTZUSD"] if c[0]==s][0][1],get("https://api.kraken.com/0/public/Ticker?pair=XBTUSD")["result"]["XXBTZUSD"]["c"][0]))
show("Bitstamp BTCUSD open/last",lambda:([c for c in get(f"https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=60&limit=10")["data"]["ohlc"] if int(c["timestamp"])==s][0]["open"],get("https://www.bitstamp.net/api/v2/ticker/btcusd/")["last"]))
show("Bybit BTCUSDT open/last",lambda:([c for c in get(f"https://api.bybit.com/v5/market/kline?category=spot&symbol=BTCUSDT&interval=1&start={s*1000}&end={s*1000+59999}")["result"]["list"] if int(c[0])==s*1000][0][1],get("https://api.bybit.com/v5/market/tickers?category=spot&symbol=BTCUSDT")["result"]["list"][0]["lastPrice"]))
show("Tracker starting price",lambda:[r["entry"] for r in get("http://127.0.0.1:8766/api/state")["rows"] if r["start"]==s] or "no bet this window")
