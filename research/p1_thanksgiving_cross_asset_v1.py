import csv,datetime as dt,io,json,urllib.request,statistics,hashlib
from pathlib import Path
D=dt.date
ASOF=D(2026,11,29)
def load(symbol):
 candidates={'btcusd':['https://raw.githubusercontent.com/coinmetrics/data/master/csv/btc.csv'],'^spx':['https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500'],'^ndx':['https://fred.stlouisfed.org/graph/fredgraph.csv?id=NASDAQ100']}[symbol]
 errors=[]
 if symbol!='btcusd':
  ticker={'^spx':'%5EGSPC','^ndx':'%5ENDX'}[symbol]
  for host in ['query1.finance.yahoo.com','query2.finance.yahoo.com']:
   url='https://'+host+'/v8/finance/chart/'+ticker+'?period1=1325376000&period2=1796083200&interval=1d'
   try:
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=30) as resp:b=resp.read()
    j=json.loads(b)['chart']['result'][0]
    rows={dt.datetime.fromtimestamp(t,dt.timezone.utc).date():float(v) for t,v in zip(j['timestamp'],j['indicators']['quote'][0]['close']) if v is not None and dt.datetime.fromtimestamp(t,dt.timezone.utc).date()<=ASOF}
    assert len(rows)>1000
    return rows,dict(url=url,sha256=hashlib.sha256(b).hexdigest(),first=str(min(rows)),last=str(max(rows)),n=len(rows))
   except Exception as e:errors.append(str(e))
 for url in candidates:
  try:
   with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=90) as r:b=r.read()
   rows={}
   for x in csv.DictReader(io.StringIO(b.decode('utf-8-sig'))):
    date=x.get('time') or x.get('observation_date') or x.get('DATE')
    value=x.get('PriceUSD') or x.get('SP500') or x.get('NASDAQ100')
    if date and value and value not in ('.','N/D'):
     d=D.fromisoformat(date[:10])
     if D(2012,1,1)<=d<=ASOF:rows[d]=float(value)
   assert len(rows)>1000,(symbol,len(rows),max(rows,default=None))
   return rows,dict(url=url,sha256=hashlib.sha256(b).hexdigest(),first=str(min(rows)),last=str(max(rows)),n=len(rows))
  except Exception as e:errors.append(str(e))
 raise RuntimeError((symbol,errors))
data={};sources={}
for name,s in [('BTC','btcusd'),('SP500','^spx'),('NDX','^ndx')]:
 data[name],sources[name]=load(s)
def thanksgiving(y):
 d=D(y,11,1)
 return d+dt.timedelta(days=(3-d.weekday())%7+21)
def ret(a,b):return 100*(b/a-1)
events=[]
for y in range(2013,2027):
 t=thanksgiving(y); f=t+dt.timedelta(days=1)
 if any(f not in a for a in data.values()):continue
 base={k:a[f] for k,a in data.items()}
 prior=max(d for d in data['SP500'] if d<t-dt.timedelta(days=3))
 btcprior=max(d for d in data['BTC'] if d<=prior)
 peak=max(v for d,v in data['BTC'].items() if d<=f)
 e=dict(year=y,anchor=str(f),btc_drawdown=ret(peak,base['BTC']),sp_week=ret(data['SP500'][prior],base['SP500']),btc_week=ret(data['BTC'][btcprior],base['BTC']),horizons={},path=[])
 for n in range(91):
  d=f+dt.timedelta(days=n)
  if d>ASOF:break
  vals={}
  for k,a in data.items():
   if d<=max(a):
    last=max(x for x in a if x<=d)
    vals[k]=ret(base[k],a[last])
  e['path'].append(dict(day=n,date=str(d),returns=vals))
 for n in (1,3,5,10,20,30,90):
  if n<len(e['path']):e['horizons'][str(n)]=e['path'][n]['returns']
 e['lag_at_anchor']=e['sp_week']-e['btc_week']
 e['catchup_day']=next((p['day'] for p in e['path'] if p['day']>0 and all(k in p['returns'] for k in ('BTC','SP500')) and (1+e['btc_week']/100)*(1+p['returns']['BTC']/100)>=(1+e['sp_week']/100)*(1+p['returns']['SP500']/100)),None) if e['lag_at_anchor']>0 else None
 events.append(e)
summary=[]
for label,group in [('all',events),('deep_drawdown',[e for e in events if e['btc_drawdown']<=-25]),('deep_and_stock_rebound',[e for e in events if e['btc_drawdown']<=-25 and e['sp_week']>=3]),('stock_leads',[e for e in events if e['lag_at_anchor']>0 and e['sp_week']>0])]:
 for n in (1,3,5,10,20,30,90):
  for k in data:
   vals=[e['horizons'][str(n)][k] for e in group if k in e['horizons'].get(str(n),{})]
   summary.append(dict(group=label,days=n,asset=k,n=len(vals),median=statistics.median(vals) if vals else None,positive=sum(v>0 for v in vals)))
out=dict(missing_anchor_years=[y for y in range(2013,2027) if y not in [e['year'] for e in events]],status='SHADOW_RESEARCH_CANDIDATE_NOT_ACCEPTED',sources=sources,events=events,summary=summary,limitations=['Coin Metrics and Yahoo/FRED daily closes not synchronized intraday; calendar days, equity last close carried on nontrading days; revised history; no matched nonholiday controls; BTC ATH limited by available source history; 2026 right censored'])
Path('thanksgiving-results.json').write_text(json.dumps(out,indent=2))
print(json.dumps(dict(sources=sources,events=[{k:v for k,v in e.items() if k!='path'} for e in events],summary=summary),indent=2))
