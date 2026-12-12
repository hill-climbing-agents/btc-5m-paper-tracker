"""Walk-forward backtest of 5-minute BTC direction calls with binary payout (+1 stake right, -1 wrong, 0 flat).
Features use bars up to start-120 only (same as the live tracker). Days 0-30 warm-up, 30-75 dev, 75-90 holdout."""
import numpy as np, warnings, sys
from math import comb
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
warnings.filterwarnings("ignore")
A=np.load("minutes.npy"); t,o,h,l,c,v,b=A.T
idx={int(x):i for i,x in enumerate(t)}
lc=np.log(c); r1=np.diff(lc,prepend=lc[0])
W=[]  # (start, m=index of bar start-120, y)
for i,x in enumerate(t):
    x=int(x)
    if x%300 or i<300 or (x+240) not in idx: continue
    m=idx[x-120]; d=float(c[idx[x+240]]-o[i])
    W.append((x,m,(d>0)-(d<0)))
W=np.array(W); S,M,Y=W[:,0],W[:,1],W[:,2]
def live_feats(m):
    last=c[m]; mv=lambda k: max(-4,min(4,np.log(last/o[m-k+1])*1000/np.sqrt(k)))
    w=slice(m-4,m+1); vol=v[w].sum(); hi=h[w].max(); lo=l[w].min()
    return [1.,mv(1),mv(5),mv(15),mv(60),(2*b[w].sum()/max(vol,1e-9)-1)*3,(2*last-hi-lo)/max(hi-lo,1e-8),min(3,(hi-lo)*500/last)]
def rich_feats(m,s):
    f=[]
    for k in (1,2,5,15,30,60,240): f.append(lc[m]-lc[m-k])
    for k in (15,60,240): f.append(r1[m-k+1:m+1].std())
    for k in (5,15,60):
        vol=v[m-k+1:m+1].sum(); f.append(2*b[m-k+1:m+1].sum()/max(vol,1e-9)-1)
    f.append(v[m-14:m+1].sum()/max(v[m-239:m+1].sum()/16,1e-9))
    hi=h[m-59:m+1].max(); lo=l[m-59:m+1].min(); f.append((2*c[m]-hi-lo)/max(hi-lo,1e-8))
    hr=(s%86400)/86400*2*np.pi; f+= [np.sin(hr),np.cos(hr)]
    return f
X0=np.array([live_feats(m) for m in M]); X1=np.array([rich_feats(m,s) for m,s in zip(M,S)])
day=(S-S[0])//86400
def live_model(i):
    # exact replica of server.train: last ~1447 windows ending before this one, 24 GD steps
    lo=max(0,i-1447-1); Xt=X0[lo:i-1]; yt=Y[lo:i-1]  # window i-1 isn't settled when i is locked
    k=yt!=0; Xt,yt=Xt[k],(yt[k]>0).astype(float); w=np.zeros(8)
    for _ in range(24):
        p=1/(1+np.exp(-np.clip(Xt@w,-24,24))); g=Xt.T@(yt-p)/len(yt); reg=.08*w; reg[0]=0; w+=.45*(g-reg)
    return 1/(1+np.exp(-np.clip(X0[i]@w,-24,24)))
P={}
test=np.where(day>=30)[0]
P["live (current)"]=np.array([live_model(i) for i in test])
def daily(name,X,mk,days):
    out=np.zeros(len(test))
    for d in np.unique(day[test]):
        tr=np.where((day<d)&(day>=d-days)&(Y!=0))[0]; tr=tr[tr<np.where(day==d)[0][0]-1]
        te=np.where(day[test]==d)[0]
        mdl=mk().fit(X[tr],Y[tr]>0); out[te]=mdl.predict_proba(X[test[te]])[:,1]
    P[name]=out
lr=lambda C: (lambda: make_pipeline(StandardScaler(),LogisticRegression(C=C,max_iter=500)))
daily("logit live-feats 30d",X0[:,1:],lr(.1),30)
daily("logit rich 30d",X1,lr(.05),30)
daily("logit rich 7d",X1,lr(.05),7)
daily("gbm rich 30d",X1,lambda: HistGradientBoostingClassifier(max_iter=150,learning_rate=.05,max_leaf_nodes=15,min_samples_leaf=100,l2_regularization=1.),30)
P["always up"]=np.full(len(test),.51)
P["momentum (last 5m)"]=np.where(X0[test,2]>=0,.51,.49)
P["reverse momentum"]=np.where(X0[test,2]>=0,.49,.51)
yt=Y[test]; dt=day[test]
def score(p,mask,thr):
    bet=mask&(np.abs(p-.5)>=thr); side=np.where(p[bet]>=.5,1,-1); a=yt[bet]
    n=int((a!=0).sum()); k=int((a==side).sum()); pnl=int((side*a).sum())
    return n,k,pnl
from math import erfc, sqrt
def pv(k,n): return .5*erfc((k-n/2)/sqrt(n/4)/sqrt(2)) if n else 1
for part,mask in (("DEV (days 30-75)",dt<75),("HOLDOUT (days 75-90)",dt>=75)):
    print(f"\n== {part}: {int(mask.sum())} windows ==")
    print(f"{'model':24}{'thr':>5}{'bets':>7}{'acc':>8}{'P&L (stakes)':>14}{'p-value':>9}")
    for name,p in P.items():
        for thr in ((0,) if name in("always up","momentum (last 5m)","reverse momentum") else (0,.02,.05)):
            n,k,pnl=score(p,mask,thr)
            print(f"{name:24}{thr:>5}{n:>7}{(k/n if n else 0):>8.3f}{pnl:>14}{pv(k,n):>9.3f}")
