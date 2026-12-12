"""Local-only BTCUSDT paper experiment. Python 3.12 standard library."""
import csv, io, json, statistics, concurrent.futures, logging, math, sqlite3, sys, threading, time, urllib.request
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import urlencode, urlsplit

ROOT = Path(__file__).resolve().parent
DB = ROOT / "journal.sqlite3"
PORT = 8766
BASES = ["https://data-api.binance.vision", "https://api.binance.com"]
START, SIZE, FEE, SLIP = 10000., 1000., .001, .0001
VERSION = "Logistic v2"
TRAIN_DAYS = 30            # history used to fit the model
KEEP = TRAIN_DAYS*1440+300 # minutes kept for training (+ feature look-back)
SKIP = .02                 # no bet when the model is between 48% and 52%
L2 = 10.                   # ridge penalty on standardized weights (= sklearn C=0.1)
state = dict(updated=0, candles=[], price=None, usd=None, source="USD median of Coinbase, Kraken, Gemini", error="Connecting to Binance", offset=0)
stop = threading.Event()
clock_anchor = None

def connect():
    c=sqlite3.connect(DB,timeout=10)
    c.row_factory=sqlite3.Row
    return c

def setup(c):
    c.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS calls(
    start INTEGER PRIMARY KEY, locked REAL NOT NULL, side INTEGER NOT NULL,
    prob REAL NOT NULL, baseline INTEGER NOT NULL, samples INTEGER NOT NULL,
    version TEXT NOT NULL, stake REAL NOT NULL, fee REAL NOT NULL, slip REAL NOT NULL,
    entry REAL, exit REAL, actual INTEGER, gross REAL, costs REAL, net REAL, settled REAL,
    CHECK(locked<start), CHECK(side IN (-1,1)), CHECK(prob BETWEEN 0 AND 1));
    CREATE TABLE IF NOT EXISTS skips(
    start INTEGER PRIMARY KEY, locked REAL NOT NULL, prob REAL NOT NULL, samples INTEGER NOT NULL,
    version TEXT NOT NULL, entry REAL, exit REAL, actual INTEGER, settled REAL);
    CREATE TABLE IF NOT EXISTS minutes(t INTEGER PRIMARY KEY,o REAL,h REAL,l REAL,c REAL,v REAL,b REAL);
    UPDATE calls SET gross=stake*side*actual, costs=0, net=stake*side*actual WHERE actual IS NOT NULL;
    """)
    c.commit()

def read_api(path,**params):
    last=None
    for base in BASES:
        try:
            url=base+"/api/v3/"+path+"?"+urlencode(params)
            with urllib.request.urlopen(url,timeout=6) as r:
                if not r.geturl().startswith(base+"/"): raise ValueError("Unexpected host")
                return json.loads(r.read(1500000))
        except Exception as e: last=e
    raise last

def sync():
    global clock_anchor
    t=time.monotonic()
    ts=read_api("time")["serverTime"]/1000
    end=time.monotonic()
    if end-t>4: raise ValueError("Clock sync too slow")
    clock_anchor=(ts+(end-t)/2,end)
    state["offset"]=now()-time.time()

def now():
    if clock_anchor is None: raise RuntimeError("No exchange clock")
    return clock_anchor[0]+time.monotonic()-clock_anchor[1]

def bars(n,**kw):
    data=read_api("klines",symbol="BTCUSDT",interval="1m",limit=n,**kw)
    result=[]
    for r in data:
        t=int(r[0])//1000
        o,h,l,cl,v,b=(float(r[i]) for i in [1,2,3,4,5,9])
        if t%60 or not 0<l<=min(o,cl)<=max(o,cl)<=h<1e9 or not 0<=b<=v<1e12:
            raise ValueError("Invalid candle")
        result.append((t,o,h,l,cl,v,b))
    return result

def recent(c):
    return [tuple(x) for x in c.execute("SELECT * FROM minutes ORDER BY t DESC LIMIT ?",(KEEP+300,))][::-1]

def save(c,data,cut):
    with c:
        c.executemany("INSERT OR REPLACE INTO minutes VALUES(?,?,?,?,?,?,?)",[r for r in data if r[0]+60<=cut])
        c.execute("DELETE FROM minutes WHERE t<?",(cut-(TRAIN_DAYS+2)*86400,))

def features(rows,i):
    # Last available bar at i-1. The next minute is deliberately excluded.
    last=rows[i-1][4]
    def move(k): return max(-4.,min(4., math.log(last/rows[i-k][1])*1000/math.sqrt(k)))
    w=rows[i-5:i]
    vol=sum(x[5] for x in w)
    imbalance=2*sum(x[6] for x in w)/max(vol,1e-9)-1
    hi=max(x[2] for x in w); lo=min(x[3] for x in w)
    return [1.,move(1),move(5),move(15),move(60),imbalance*3,
            (2*last-hi-lo)/max(hi-lo,1e-8),min(3.,(hi-lo)*500/last)]

def logistic(z):
    return 1/(1+math.exp(-max(-24,min(24,z))))

def train(rows,start):
    # The 1-minute bar opening at start-120 is the last usable feature row.
    rows=[r for r in rows if r[0]<=start-120][-KEEP:]
    if len(rows)<1200 or rows[-1][0]!=start-120 or any(b[0]-a[0]!=60 for a,b in zip(rows,rows[1:])):
        raise ValueError("Waiting for complete minute history")
    examples=[]
    for j in range(61,len(rows)-4):
        if rows[j][0]%300: continue
        change=rows[j+4][4]-rows[j][1]
        if change: examples.append((features(rows,j-1),int(change>0)))
    if len(examples)<200: raise ValueError("Insufficient training data")
    x=features(rows,len(rows))
    return fit_predict(examples,x),len(examples),1 if x[2]>=0 else -1

def solve(a,b):
    n=len(b); m=[row[:]+[b[i]] for i,row in enumerate(a)]
    for i in range(n):
        piv=max(range(i,n),key=lambda r:abs(m[r][i])); m[i],m[piv]=m[piv],m[i]
        for r in range(i+1,n):
            f=m[r][i]/m[i][i]
            for k in range(i,n+1): m[r][k]-=f*m[i][k]
    out=[0.]*n
    for i in range(n-1,-1,-1): out[i]=(m[i][n]-sum(m[i][k]*out[k] for k in range(i+1,n)))/m[i][i]
    return out

def fit_predict(examples,x):
    # L2-regularized logistic regression on standardized features, fitted to convergence with Newton steps.
    d=len(x); n=len(examples)
    mu=[sum(e[0][k] for e in examples)/n for k in range(d)]
    sd=[max(1e-9,math.sqrt(sum((e[0][k]-mu[k])**2 for e in examples)/n)) for k in range(d)]
    z=lambda f:[1.]+[(f[k]-mu[k])/sd[k] for k in range(1,d)]
    data=[(z(f),y) for f,y in examples]; w=[0.]*d
    for _ in range(12):
        g=[-(L2*w[k] if k else 0.) for k in range(d)]
        H=[[(L2 if i==j and i else 0.) for j in range(d)] for i in range(d)]
        for f,y in data:
            p=logistic(sum(a*b for a,b in zip(w,f))); q=p*(1-p)
            for i in range(d):
                g[i]+=(y-p)*f[i]; fi=q*f[i]; Hi=H[i]
                for j in range(i,d): Hi[j]+=fi*f[j]
        for i in range(d):
            for j in range(i): H[i][j]=H[j][i]
        step=solve(H,g); w=[a+b for a,b in zip(w,step)]
        if max(map(abs,step))<1e-7: break
    return logistic(sum(a*b for a,b in zip(w,z(x))))

def lock(c,start,p,n,baseline,ts):
    if not 3<start-ts<=55 or abs(p-.5)<SKIP: return False
    with c:
        return c.execute("INSERT OR IGNORE INTO calls(start,locked,side,prob,baseline,samples,version,stake,fee,slip) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (start,ts,1 if p>=.5 else -1,p,baseline,n,VERSION,SIZE,FEE,SLIP)).rowcount==1

def result(row,o,cl):
    # Binary payout, Phantom-style rule: UP wins if the close is at least the start price, DOWN wins otherwise.
    # A correct call returns double the stake (+stake), a wrong call returns zero (-stake).
    actual=1 if cl>=o else -1
    net=row["stake"]*row["side"]*actual
    return actual,net,0.,net

UA={"User-Agent":"btc-paper-tracker"}
def get_json(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers=UA),timeout=4) as r: return json.loads(r.read(2000000))
def usd_candles(t):
    """1-minute BTC/USD candles around minute t from three US-dollar exchanges: {source: {minute: (open, close)}}."""
    jobs={
     "coinbase":lambda:{int(x[0]):(float(x[3]),float(x[4])) for x in get_json(f"https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60&start={t}&end={t+60}")},
     "kraken":lambda:{int(x[0]):(float(x[1]),float(x[4])) for x in get_json(f"https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1&since={t-60}")["result"]["XXBTZUSD"]},
     "gemini":lambda:{int(x[0])//1000:(float(x[1]),float(x[4])) for x in get_json("https://api.gemini.com/v2/candles/btcusd/1m")}}
    out={}
    with concurrent.futures.ThreadPoolExecutor(3) as ex:
        futs={k:ex.submit(f) for k,f in jobs.items()}
        for k,f in futs.items():
            try: out[k]=f.result()
            except Exception: pass
    return out
usd_cache={}
def usd_price(t,kind,ts):
    """Median USD open (price at minute t start) or close (price at minute t end) across sources; None if <2 sources."""
    if (t,kind) in usd_cache: return usd_cache[t,kind]
    if kind=="close" and ts<t+62: return None
    if kind=="open" and ts<t+2: return None
    vals=[d[t][0 if kind=="open" else 1] for d in usd_candles(t).values() if t in d]
    if len(vals)<2: return None
    v=round(statistics.median(vals),2); usd_cache[t,kind]=v
    if len(usd_cache)>400: usd_cache.pop(next(iter(usd_cache)))
    return v
def usd_live():
    jobs=[lambda:float(get_json("https://api.exchange.coinbase.com/products/BTC-USD/ticker")["price"]),
          lambda:float(get_json("https://api.kraken.com/0/public/Ticker?pair=XBTUSD")["result"]["XXBTZUSD"]["c"][0]),
          lambda:float(get_json("https://api.gemini.com/v1/pubticker/btcusd")["last"])]
    vals=[]
    with concurrent.futures.ThreadPoolExecutor(3) as ex:
        for f in [ex.submit(j) for j in jobs]:
            try: vals.append(f.result())
            except Exception: pass
    return round(statistics.median(vals),2) if len(vals)>=2 else None

def window_prices(s,lookup,ts,fetch):
    """(start, end) price for window s; either may be None while not yet available."""
    if fetch:
        o=usd_price(s,"open",ts); cl=usd_price(s+240,"close",ts) if ts>=s+302 else None
        if (o is None or cl is None) and ts>=s+1800:
            if not all(s+k*60 in lookup for k in range(5)):
                lookup.update({x[0]:x for x in bars(5,startTime=s*1000,endTime=(s+300)*1000-1)})
            if all(s+k*60 in lookup for k in range(5)):
                o,cl=lookup[s][1],lookup[s+240][4]; logging.warning("USD prices unavailable, settled %s on Binance",s)
        return o,cl
    o=lookup[s][1] if s in lookup else None
    cl=lookup[s+240][4] if ts>=s+302 and all(s+k*60 in lookup for k in range(5)) else None
    return o,cl

def settle_skips(c,lookup,ts,fetch=True):
    # Record what happened in windows with no bet (no P&L), so skipping can be judged.
    for row in c.execute("SELECT * FROM skips WHERE actual IS NULL AND start<=?",(ts,)).fetchall():
        s=row["start"]; o,cl=window_prices(s,lookup,ts,fetch)
        if o is None: continue
        with c:
            if cl is not None:
                c.execute("UPDATE skips SET entry=?,exit=?,actual=?,settled=? WHERE start=? AND actual IS NULL",(o,cl,1 if cl>=o else -1,ts,s))
            elif row["entry"] is None:
                c.execute("UPDATE skips SET entry=? WHERE start=?",(o,s))

def settle(c,candles,ts,fetch=True):
    # Start = USD price at the window open; end = USD price at the window close (end of minute start+240).
    # Falls back to Binance only if the USD sources are unavailable for 30 minutes.
    lookup={r[0]:r for r in candles}
    for row in c.execute("SELECT * FROM calls WHERE actual IS NULL AND start<=?",(ts,)).fetchall():
        s=row["start"]; o,cl=window_prices(s,lookup,ts,fetch)
        if o is None: continue
        with c:
            if cl is not None:
                c.execute("UPDATE calls SET entry=?,exit=?,actual=?,gross=?,costs=?,net=?,settled=? WHERE start=? AND actual IS NULL",
                          (o,cl,*result(row,o,cl),ts,s))
                logging.info("Settled %s start %.2f end %.2f",s,o,cl)
            elif row["entry"] is None:
                c.execute("UPDATE calls SET entry=? WHERE start=?",(o,s))
    settle_skips(c,lookup,ts,fetch)

def tick(c):
    if clock_anchor is None or time.monotonic()-clock_anchor[1]>120 or abs(now()-time.time()-state["offset"])>3: sync()
    ts=now()
    hist=recent(c)
    if len(hist)<KEEP or ts-hist[-1][0]>600 or hist[-1][0]-hist[0][0]!=60*(len(hist)-1):
        end=int(ts//60)*60000-1
        for _ in range(KEEP//1000+1):
            batch=bars(1000,endTime=end)
            save(c,batch,ts)
            end=batch[0][0]*1000-1
        hist=recent(c)
    cutoff=now()
    batch=bars(12)
    seen=now()
    if not batch or not 0<=seen-batch[-1][0]<65: raise ValueError("Stale Binance feed")
    save(c,batch,cutoff-1)
    hist=recent(c)
    combined={r[0]:r for r in hist[-1500:]}
    combined.update({r[0]:r for r in batch})
    chart=sorted(combined.values())
    state.update(price=chart[-1][4],updated=seen,candles=chart[-1441:],error=None)
    try: state["usd"]=usd_live()
    except Exception: state["usd"]=None
    settle(c,chart,cutoff)
    start=(int(now())//300+1)*300
    if 4<start-now()<=55 and not c.execute("SELECT 1 FROM calls WHERE start=? UNION SELECT 1 FROM skips WHERE start=?",(start,start)).fetchone():
        p,n,base=train(hist,start)
        if abs(p-.5)<SKIP:
            with c: c.execute("INSERT OR IGNORE INTO skips(start,locked,prob,samples,version) VALUES(?,?,?,?,?)",(start,now(),p,n,VERSION))
            logging.info("Skipped %s p_up %.5f (too close to 50%%), %s samples",start,p,n)
        elif lock(c,start,p,n,base,now()): logging.info("Locked %s p_up %.5f, %s samples",start,p,n)

def worker():
    with closing(connect()) as c:
        while not stop.is_set():
            try:
                tick(c)
                delay=4
            except Exception as exc:
                logging.exception("Data update")
                state["error"]="Feed delayed · retrying"
                delay=10
            stop.wait(delay)

def report(c):
    ts=now() if clock_anchor else time.time()
    summary=dict(c.execute("""SELECT count(*) total, count(nullif(actual,0)) scored,
        coalesce(sum(actual=side),0) correct,coalesce(sum(actual=baseline),0) momentum,
        coalesce(sum(actual=1),0) up,coalesce(sum(actual=0),0) ties,
        coalesce(sum(net),0) net,coalesce(sum(gross),0) gross,coalesce(sum(costs),0) costs,
        coalesce(sum(net>0),0) wins FROM calls WHERE actual IS NOT NULL""").fetchone())
    latest=[dict(x) for x in c.execute("SELECT * FROM calls ORDER BY start DESC LIMIT 300")]
    by_version=[dict(x) for x in c.execute("""SELECT version, count(*) bets, coalesce(sum(actual=side),0) correct,
        coalesce(sum(net),0) net, min(start) first FROM calls WHERE actual IS NOT NULL GROUP BY version ORDER BY min(start)""")]
    skips=[dict(x) for x in c.execute("SELECT * FROM skips ORDER BY start DESC LIMIT 300")]
    skip_summary=dict(c.execute("""SELECT count(*) total, coalesce(sum(actual=(CASE WHEN prob>=.5 THEN 1 ELSE -1 END)),0) lean_right
        FROM skips WHERE actual IS NOT NULL""").fetchone())
    return dict(**state,now=ts,summary=summary,by_version=by_version,rows=latest,skips=skips,skip_summary=skip_summary,skipped={str(r['start']):r['prob'] for r in skips},skip=SKIP,capital=START,size=SIZE,fee=FEE,slip=SLIP,model=VERSION)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self):
        if self.headers.get("Host") not in (f"127.0.0.1:{PORT}",f"localhost:{PORT}"): return self.send_error(403)
        name=urlsplit(self.path).path
        if name in ("/","/app.js","/app.css"):
            f=ROOT/({"/":"index.html"}.get(name,name[1:]))
            if not f.is_file(): return self.send_error(404)
            body=f.read_bytes()
            mime={"/":"text/html","/app.js":"text/javascript","/app.css":"text/css"}[name]
        elif name in ("/api/state","/history.csv"):
            with closing(connect()) as c:
                if name=="/api/state":
                    body=json.dumps(report(c),allow_nan=False,separators=(",",":")).encode()
                    mime="application/json"
                else:
                    buff=io.StringIO()
                    writer=csv.writer(buff)
                    cursor=c.execute("SELECT datetime(start,'unixepoch') AS window_utc,datetime(locked,'unixepoch') AS locked_utc,* FROM calls ORDER BY start")
                    writer.writerow([d[0] for d in cursor.description])
                    writer.writerows(cursor)
                    body=buff.getvalue().encode()
                    mime="text/csv"
        else: return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if name.endswith("csv"): self.send_header("Content-Disposition",'attachment; filename="btc-5m-history.csv"')
        self.end_headers()
        try: self.wfile.write(body)
        except (ConnectionError,OSError): pass

def main():
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(message)s",handlers=[RotatingFileHandler(ROOT/"tracker.log",maxBytes=500000,backupCount=2,encoding="utf-8")])
    with ThreadingHTTPServer(("127.0.0.1",PORT),Handler) as srv:
        with closing(connect()) as c: setup(c)
        (ROOT/"running.pid").write_text(str(__import__("os").getpid()))
        logging.info("Started local tracker on %s",PORT)
        threading.Thread(target=worker,daemon=True).start()
        srv.timeout=1
        flag=ROOT/"stop.request"
        while not flag.exists(): srv.handle_request()
        stop.set()
        flag.unlink(missing_ok=True)
        (ROOT/"running.pid").unlink(missing_ok=True)
        logging.info("Stopped")
if __name__=="__main__": main()
