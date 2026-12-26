import datetime as dt,json,statistics as st,urllib.request,hashlib
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import quote
D=dt.date; U=dt.timezone.utc; NY=ZoneInfo('America/New_York'); cutoff=D(2026,11,29)
sources={}
def get(ticker,interval,params):
 url='https://query1.finance.yahoo.com/v8/finance/chart/'+quote(ticker,safe='')+'?interval='+interval+'&'+params
 with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=60) as r:b=r.read()
 j=json.loads(b)['chart']['result'][0]; q=j['indicators']['quote'][0]
 rows={dt.datetime.fromtimestamp(t,U):float(v) for t,v in zip(j['timestamp'],q['close']) if v is not None}
 sources[ticker+interval]=dict(url=url,n=len(rows),sha256=hashlib.sha256(b).hexdigest(),first=str(min(rows)),last=str(max(rows)))
 return rows
daily={k:{t.date():v for t,v in get(ticker,'1d','period1=1388534400&period2=1796083200').items() if t.date()<=cutoff} for k,ticker in [('BTC','BTC-USD'),('SP','^GSPC'),('NDX','^NDX')]}
def ret(a,b):return b/a-1
def last(a,d):return a[max(x for x in a if x<=d)]
def thanksgiving(y):
 d=D(y,11,1);return d+dt.timedelta(days=(3-d.weekday())%7+21)
events=[]
for f in sorted(daily['SP']):
 if f.weekday()!=4 or f not in daily['BTC'] or f-dt.timedelta(days=7)<min(daily['BTC']):continue
 p=f-dt.timedelta(days=7); sp=ret(last(daily['SP'],p),daily['SP'][f]); btc=ret(last(daily['BTC'],p),daily['BTC'][f])
 dd=ret(max(v for d,v in daily['BTC'].items() if d<=f),daily['BTC'][f])
 prev=[v for d,v in daily['SP'].items() if p-dt.timedelta(days=30)<=d<=p]
 if not prev:continue
 sd=ret(max(prev),last(daily['SP'],p))
 e=dict(date=str(f),sp=sp,btc=btc,btc_dd=dd,sp_prior_dd=sd,holiday=f==thanksgiving(f.year)+dt.timedelta(days=1),outcomes={})
 for n in [3,7,14,30,90]:
  d=f+dt.timedelta(days=n)
  if d>cutoff or d not in daily['BTC'] or d>max(daily['SP']):continue
  br=ret(daily['BTC'][f],daily['BTC'][d]); sr=ret(daily['SP'][f],last(daily['SP'],d))
  e['outcomes'][str(n)]=dict(btc=br,sp=sr,catchup=(1+btc)*(1+br)>=(1+sp)*(1+sr))
 events.append(e)
summary=[]
for threshold in [.03,.05]:
 for lag in [False,True]:
  g=[e for e in events if e['btc_dd']<=-.25 and e['sp']>=threshold and (not lag or e['btc']<e['sp'])]
  for n in [3,7,14,30,90]:
   a=[e['outcomes'][str(n)] for e in g if str(n) in e['outcomes']]
   summary.append(dict(threshold=threshold,lag_required=lag,days=n,n=len(a),btc_median=st.median(x['btc'] for x in a) if a else None,positive=sum(x['btc']>0 for x in a),catchup=sum(x['catchup'] for x in a)))
out=dict(sources=sources,summary=summary,events=events,limitations=['Yahoo BTC history begins 2014 or later; ATH truncated','daily closes asynchronous','overlapping windows and cycles','descriptive not causal'])
Path('weekly-extension.json').write_text(json.dumps(out,indent=2))
print(json.dumps(dict(sources=sources,summary=summary,latest=events[-1] if events else None),indent=2))
