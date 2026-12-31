"""Public metadata search; no paid endpoints or document uploads."""
import argparse, csv, hashlib, json, os, pathlib, re, time, urllib.parse, urllib.request
from datetime import datetime, timezone
P=pathlib.Path
SOURCES={'crossref':'https://api.crossref.org/works','openalex':'https://api.openalex.org/works','semantic':'https://api.semanticscholar.org/graph/v1/paper/search'}
CACHE = P.home()/'.codex'/'engineering-research-toolkit'/'cache'
class CoolingDown(Exception):
 pass

def doi(s):
 return re.sub(r'^https?://(?:dx\.)?doi\.org/|^doi:\s*','',str(s or '').strip(),flags=re.I).lower()
from storage import exclusive, replace_text

def fetch(url, params, cache, ttl=86400):
 with exclusive(cache):
  return _fetch(url, params, cache, ttl)

def _fetch(url, params, cache, ttl):
 full=url+'?'+urllib.parse.urlencode(params); key=hashlib.sha256(full.encode()).hexdigest(); path=cache/(key+'.json')
 if path.exists() and time.time()-path.stat().st_mtime<ttl: return json.loads(path.read_text(encoding='utf8')),True
 req=urllib.request.Request(full,headers={'User-Agent':'EngineeringResearchToolkit/1.0 (public metadata research)','Accept':'application/json'})
 host=urllib.parse.urlsplit(url).hostname
 marker=cache/('cooldown-'+host)
 if marker.exists() and time.time()<float(marker.read_text()):
  raise CoolingDown(host)
 try:
  with urllib.request.urlopen(req,timeout=25) as r: data=json.load(r)
 except OSError as exc:
  code=getattr(exc,'code',None)
  if code in (401,403,429) or code is None or code>=500:
   cache.mkdir(parents=True,exist_ok=True)
   delay=getattr(exc,'headers',{}).get('Retry-After','')
   replace_text(marker,str(time.time()+max(900,int(delay) if delay.isdigit() else 0)))
  raise
 cache.mkdir(parents=True,exist_ok=True); replace_text(path,json.dumps(data,ensure_ascii=False)); return data,False
def normalize(source,data):
 if source=='crossref':
  for x in data['message']['items']:
   yield dict(journal=(x.get("container-title") or [None])[0], volume=x.get("volume"), issue=x.get("issue"), pages=x.get("page"), article_number=x.get("article-number"), issn=(x.get("ISSN") or [None])[0], title=(x.get('title') or [''])[0],doi=doi(x.get('DOI')),year=(x.get('published',{}).get('date-parts') or [[None]])[0][0],authors=[' '.join(filter(None,[a.get('given'),a.get('family')])) for a in x.get('author',[])],url=x.get('URL'),citations=x.get('is-referenced-by-count'))
 elif source=='openalex':
  for x in data['results']:
   b=x.get('biblio') or {}
   source_record=(x.get('primary_location') or {}).get('source') or {}
   first,last=b.get('first_page'),b.get('last_page')
   yield dict(journal=source_record.get('display_name') if source_record.get('type')=='journal' else None, volume=b.get('volume'), issue=b.get('issue'), pages=f'{first}–{last}' if first and last and first!=last else first or last, title=x.get('display_name'),doi=doi(x.get('doi')),year=x.get('publication_year'),authors=[a.get('author',{}).get('display_name','') for a in x.get('authorships',[])],url=x.get('id'),citations=x.get('cited_by_count'),open_url=(x.get('open_access') or {}).get('oa_url'))
 else:
  for x in data['data']:
   yield dict(title=x.get('title'),doi=doi((x.get('externalIds') or {}).get('DOI')),year=x.get('year'),authors=[a.get('name','') for a in x.get('authors',[])],url=x.get('url'),citations=x.get('citationCount'),open_url=(x.get('openAccessPdf') or {}).get('url'))
def merge(rows):
 out={}
 for r in rows:
  k=r['doi'] or 'title:'+re.sub(r'\W+','',str(r['title']).casefold())+':'+str(r['year'])
  if k not in out: out[k]=r.copy(); out[k]['evidence']=[r.copy()]
  else:
   out[k]['evidence'].append(r.copy())
   for field in ('journal','volume','issue','pages','article_number','issn'):
    if not out[k].get(field) and r.get(field): out[k][field]=r[field]
 return list(out.values())
def search(q,sources,n,cache):
 rows=[]; log=[]
 for s in sources:
  p={'crossref':{'query.bibliographic':q,'rows':n},'openalex':{'search':q,'per-page':n},'semantic':{'query':q,'limit':n,'fields':'title,year,authors,externalIds,url,citationCount,openAccessPdf'}}[s]
  # No API keys: services requiring authentication are reported as unavailable.
  try:
   d,hit=fetch(SOURCES[s],p,cache)
   for r in normalize(s,d): rows.append(dict(r,source=s,status='metadata_only'))
   log.append({'source':s,'status':'ok','cache_hit':hit})
  except CoolingDown as e: log.append({'source':s,'status':'cooldown','network_attempts':0})
  except Exception as e: log.append({'source':s,'status':'error','error':str(e)})
 successes=sum(x['status']=='ok' for x in log)
 outcome='success' if successes==len(log) else 'partial' if successes else 'failed'
 return {'outcome':outcome,'cache_hits':sum(bool(x.get('cache_hit')) for x in log),'network_attempts':sum(x['status']!='cooldown' and not x.get('cache_hit') for x in log),'query':q,'created':datetime.now(timezone.utc).isoformat(),'records':merge(rows),'log':log}
def main():
 a=argparse.ArgumentParser(); a.add_argument('query'); a.add_argument('--sources',nargs='+',choices=SOURCES,default=["crossref","openalex"]); a.add_argument('--limit',type=int,default=10); a.add_argument('--out',type=P,required=True); a.add_argument('--cache',type=P,default=CACHE); a.add_argument('--allow-public-query',action='store_true'); args=a.parse_args()
 if not args.allow_public_query: a.error('Confirm query contains only public information with --allow-public-query')
 if not 1<=args.limit<=50: a.error('limit must be 1..50')
 result=search(args.query,args.sources,args.limit,args.cache); args.out.mkdir(parents=True,exist_ok=True)
 from storage import replace_text
 replace_text(args.out/'results.json', json.dumps(result, ensure_ascii=False, indent=2))
 with (args.out/'results.csv').open('w',encoding='utf-8-sig',newline='') as f:
  fields=['title','doi','year','authors','url','journal','volume','issue','pages','article_number','issn','citations','source','status']; w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore'); w.writeheader()
  for r in result['records']:
   r=dict(r,authors='; '.join(r['authors'])); w.writerow({k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v) for k,v in r.items()})
 print(json.dumps(result['log'],ensure_ascii=False)); return {'success':0,'partial':2,'failed':3}[result['outcome']]
if __name__=='__main__': raise SystemExit(main())
