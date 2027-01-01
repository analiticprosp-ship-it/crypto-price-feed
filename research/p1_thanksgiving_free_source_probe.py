import urllib.request,json,datetime as dt,hashlib
from pathlib import Path
out=[]
for ticker in ['ES=F','NQ=F','YM=F','RTY=F','BTC-USD']:
 for interval,period in ([('1h','730d'),('5m','60d')] if ticker!='BTC-USD' else [('1d','1y')]):
  from urllib.parse import quote
  url='https://query1.finance.yahoo.com/v8/finance/chart/'+quote(ticker,safe='')+'?range='+period+'&interval='+interval
  rec=dict(ticker=ticker,interval=interval,url=url)
  try:
   with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=30) as r:b=r.read()
   j=json.loads(b)['chart']['result'][0]; ts=j['timestamp']; q=j['indicators']['quote'][0]
   rows=[(t,v) for t,v in zip(ts,q['close']) if v is not None]
   assert rows
   rec.update(n=len(rows),first=dt.datetime.fromtimestamp(rows[0][0],dt.timezone.utc).isoformat(),last=dt.datetime.fromtimestamp(rows[-1][0],dt.timezone.utc).isoformat(),sha256=hashlib.sha256(b).hexdigest(),timezone=j['meta'].get('exchangeTimezoneName'),status='OBSERVED_NOT_VALIDATED')
   Path(ticker.replace('=','_')+'_'+interval+'.json').write_bytes(b)
  except Exception as e:rec.update(status='UNAVAILABLE',error=str(e))
  out.append(rec)
Path('source-probe.json').write_text(json.dumps(out,indent=2));print(json.dumps(out,indent=2))
