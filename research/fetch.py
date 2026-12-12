"""Download BTCUSDT 1m klines (public market data) into minutes.npy: t,o,h,l,c,v,takerbuy."""
import json, time, urllib.request, numpy as np, sys
DAYS=int(sys.argv[1]) if len(sys.argv)>1 else 90
end=int(time.time()//60*60-60)*1000; start=end-DAYS*86400*1000
out=[]; t=start
while t<end:
    url=f"https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=1000&startTime={t}"
    with urllib.request.urlopen(url,timeout=15) as r: data=json.loads(r.read())
    if not data: break
    out+= [[int(k[0])//1000,*map(float,(k[1],k[2],k[3],k[4],k[5],k[9]))] for k in data]
    t=data[-1][0]+60000
a=np.array(out); a=a[np.unique(a[:,0],return_index=True)[1]]
np.save("minutes.npy",a); print(len(a),"bars", "gaps:",int((np.diff(a[:,0])!=60).sum()))
