import csv, datetime as dt, hashlib, io, json, statistics, urllib.request, zipfile, time
from pathlib import Path
from collections import defaultdict
D=dt.date
ASOF=D(2026,11,29)
def get(url):
 for i in range(3):
  try:
   with urllib.request.urlopen(url,timeout=40) as r:return r.read()
  except Exception:
   if i==2:raise
   time.sleep(2**i)
daily={}; receipts=[]
for y in range(2017,2027):
 for m in range(1,13):
  if (y,m)<(2017,8) or (y,m)>(2026,10):continue
  url=f'https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-{y}-{m:02}.zip'
  b=get(url); sha=hashlib.sha256(b).hexdigest()
  assert sha==get(url+'.CHECKSUM').decode().split()[0]
  with zipfile.ZipFile(io.BytesIO(b)) as z:
   assert z.testzip() is None
   for r in csv.reader(io.StringIO(z.read(z.namelist()[0]).decode())):
    if not r[0].isdigit():continue
    t=int(r[0]); t=t/1000 if t>10**15 else t
    d=dt.datetime.fromtimestamp(t/1000,dt.timezone.utc).date()
    assert d not in daily
    daily[d]=list(map(float,r[1:5]))
  receipts.append(dict(url=url,sha256=sha))
for d in range(1,29):
 date=D(2026,11,d)
 url=f'https://data.binance.vision/data/spot/daily/klines/BTCUSDT/1d/BTCUSDT-1d-{date}.zip'
 try:
  b=get(url); sha=hashlib.sha256(b).hexdigest()
  assert sha==get(url+'.CHECKSUM').decode().split()[0]
  with zipfile.ZipFile(io.BytesIO(b)) as z:
   assert z.testzip() is None
   rows=[r for r in csv.reader(io.StringIO(z.read(z.namelist()[0]).decode())) if r[0].isdigit()]
   assert len(rows)==1
   r=rows[0]; t=int(r[0]); t=t/1000 if t>10**15 else t
   assert dt.datetime.fromtimestamp(t/1000,dt.timezone.utc).date()==date
   daily[date]=list(map(float,r[1:5]))
  receipts.append(dict(url=url,sha256=sha))
 except Exception as e:
  receipts.append(dict(url=url,error=str(e)))
weeks=defaultdict(list)
for d,r in sorted(daily.items()):weeks[d-dt.timedelta(days=d.weekday())].append((d,r))
w=[]
for d,rs in sorted(weeks.items()):
 if len(rs)==7 and d+dt.timedelta(days=7)<=ASOF:
  w.append(dict(date=d,high=max(r[1][1] for r in rs),low=min(r[1][2] for r in rs),close=rs[-1][1][3]))
assert all((b['date']-a['date']).days==7 for a,b in zip(w,w[1:]))
events=[]
for i in range(26,len(w)):
 a,c=w[i-2],w[i]
 lo,hi=c['high'],a['low']
 if hi<=lo:continue
 flags={str(n):c['low']<min(x['low'] for x in w[i-n:i]) for n in (4,12,26)}
 start=c['date']+dt.timedelta(days=7)
 path=[]
 for j in range(364):
  d=start+dt.timedelta(days=j)
  if d not in daily:break
  path.append(daily[d])
 def first(pred):return next((j+1 for j,r in enumerate(path) if pred(r)),None)
 touch=first(lambda r:r[1]>=lo); half=first(lambda r:r[1]>=(lo+hi)/2); full=first(lambda r:r[1]>=hi); lower=first(lambda r:r[2]<c['low'])
 events.append(dict(date=str(c['date']),flags=flags,gap_pct=100*(hi-lo)/c['close'],low=lo,high=hi,days=len(path),touch=touch,half=half,full=full,lower=lower,order='same_day_unknown' if touch==lower and touch is not None else 'touch_first' if touch is not None and (lower is None or touch<lower) else 'lower_first' if lower is not None else 'neither',post_full_28d_return=100*(path[full+27][3]/path[full-1][3]-1) if full and len(path)>=full+28 else None))
summary=[]
for n in (4,12,26):
 for size in (0,1,3,5):
  group=[e for e in events if e['flags'][str(n)] and e['gap_pct']>=size]
  for h in (1,2,4,8,12,26,52):
   g=[e for e in group if e['days']>=h*7]
   summary.append(dict(lookback=n,min_gap_pct=size,weeks=h,n=len(g),censored=len(group)-len(g),**{k:sum(e[k] is not None and e[k]<=h*7 for e in g) for k in ('touch','half','full','lower')}))
out=dict(status='SHADOW_RESEARCH_CANDIDATE_NOT_ACCEPTED',source='Binance BTCUSDT spot',first=str(min(daily)),last=str(max(daily)),weeks=len(w),receipts=receipts,events=events,summary=summary,limitations=['No Bitstamp extension, macro, regime or matched controls yet','Daily intrabar order unknown','Revised historical archives, not PIT vintage','Overlapping events not independent'])
Path('fvg-results.json').write_text(json.dumps(out,indent=2))
print(json.dumps([r for r in summary if r['lookback']==12 and r['min_gap_pct']==0],indent=2))
