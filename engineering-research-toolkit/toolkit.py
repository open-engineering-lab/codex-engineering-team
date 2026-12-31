"""Engineering Research Toolkit 1.0.1: local evidence workflow, public metadata only."""
import argparse, csv, json, re, hashlib, datetime, pathlib, urllib.parse, os
import research as r
P=pathlib.Path

def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def read(p): return json.loads(P(p).read_text(encoding='utf-8'))
def write(p,d):
 from storage import replace_text
 p = P(p)
 p.parent.mkdir(parents=True, exist_ok=True)
 replace_text(p, json.dumps(d, ensure_ascii=False, indent=2))
def verify(identifier,cache):
 d=r.doi(identifier)
 if not re.fullmatch(r'10\.\d{4,9}/\S+',d): raise ValueError('Invalid DOI')
 data,hit=r.fetch('https://api.crossref.org/works/'+urllib.parse.quote(d,safe=''),{},cache)
 x=data['message']; record=next(r.normalize('crossref',{'message':{'items':[x]}}))
 if record['doi']!=d: raise ValueError('DOI mismatch')
 return dict(record,status='doi_metadata_verified',checked=now(),cache_hit=hit,source='crossref')
def oa(identifier,email,cache):
 d=r.doi(identifier)
 if not re.fullmatch(r'10\.\d{4,9}/\S+',d) or '@' not in email: raise ValueError('DOI and contact email required')
 data,hit=r.fetch('https://api.unpaywall.org/v2/'+urllib.parse.quote(d,safe=''),{'email':email},cache)
 loc=data.get('best_oa_location') or {}
 return {'doi':d,'is_oa':data.get('is_oa'),'url':loc.get('url'),'pdf':loc.get('url_for_pdf'),'license':loc.get('license'),'status':'oa_metadata_only','cache_hit':hit}
def leads(q):
 e=urllib.parse.quote_plus(q)
 return [{'kind':k,'url':u+e,'status':'unsearched'} for k,u in [('patent','https://patents.google.com/?q='),('patent','https://patentscope.wipo.int/search/en/search.jsf?query='),('russian_article','https://cyberleninka.ru/search?q='),('standard','https://www.google.com/search?q=site%3Aprotect.gost.ru+'),('standard','https://www.google.com/search?q=site%3Aminstroyrf.gov.ru+'),('article','https://scholar.google.com/scholar?q=')]]
def card(x):
 if x.get('kind','article') not in ('article','patent','standard','book','report'): raise ValueError('Unknown kind')
 if not x.get('title') or not x.get('url'): raise ValueError('Title and source URL required')
 if urllib.parse.urlparse(x['url']).scheme not in ('https','http'): raise ValueError('HTTP(S) source required')
 status=x.get('status','metadata_only')
 if status not in ('metadata_only','doi_metadata_verified','primary_checked'): raise ValueError('Unknown status')
 if status=='primary_checked' and not all(x.get(k) for k in ('checked','evidence_locator','summary','limitations')): raise ValueError('Primary evidence fields required')
 if status=='primary_checked' and x.get('kind')=='standard' and not all(x.get(k) for k in ('edition','clause','validity_checked')): raise ValueError('Standard edition, clause and validity check required')
 if status=='primary_checked' and x.get('kind')=='patent' and not all(x.get(k) for k in ('patent_number','legal_status','jurisdiction')): raise ValueError('Patent identity and legal status required')
 level=x.get('evidence_level',{'metadata_only':'metadata','doi_metadata_verified':'doi_and_metadata','primary_checked':'primary_scope_unspecified'}[status])
 if level not in ('metadata','doi_and_metadata','abstract','full_text','scientific_conclusion','primary_scope_unspecified'):
  raise ValueError('Unknown evidence level')
 if level in ('abstract','full_text','scientific_conclusion') and status!='primary_checked':
  raise ValueError('Primary check required')
 if level=='scientific_conclusion' and not x.get('conclusion_check'):
  raise ValueError('Document the independent conclusion check')
 y=dict(x,status=status,evidence_level=level); y['id']=hashlib.sha256((r.doi(x.get('doi')) or x['url']).encode()).hexdigest()[:20]; return y
def bib(x, *, reference=False):
 authors = ', '.join(x.get('authors') or [])
 title = x.get('title') or '[Без заглавия]'
 journal = x.get('journal')
 if reference:
  head = f'{authors}. {title}' if authors else title
 else:
  head = f'{title} / {authors}' if authors else title
 if journal:
  head += ' // ' + str(journal)
 parts = [head]
 for key, label in (('year', ''), ('volume', 'Т. '), ('issue', '№ '), ('pages', 'С. '), ('article_number', 'Ст. ')):
  if x.get(key) and not (key == 'pages' and x[key] == x.get('article_number')):
   parts.append(label + str(x[key]))
 if not reference and x.get('issn'): parts.append('ISSN ' + str(x['issn']))
 if x.get('doi'): parts.append('DOI ' + r.doi(x['doi']))
 if x.get('url'):
  accessed = x.get('accessed_on')
  parts.append('URL: ' + x['url'] + (f' (дата обращения: {accessed})' if accessed else ''))
 missing = []
 if not x.get('year'): missing.append('год')
 if x.get('kind','article') == 'article':
  if not journal: missing.append('название журнала')
  if not (x.get('pages') or x.get('article_number')): missing.append('страницы или номер статьи')
 if reference and x.get('url') and not x.get('accessed_on'):
  missing.append('дата обращения')
 return ('. '.join(parts) if reference else '. – '.join(parts)) + '.' + (
  ' [Уточнить: ' + ', '.join(missing) + '.]' if missing else '')
def export(rows,out):
 out=P(out); out.mkdir(parents=True,exist_ok=True); write(out/'records.json',rows)
 fields=['kind','title','authors','year','journal','volume','issue','pages','article_number','issn','doi','url','accessed_on','status','summary','limitations','edition','clause','patent_number','legal_status','evidence_level','evidence_locator','conclusion_check','topic','grade','grade_reason']
 rows=sorted(rows,key=lambda x:x.get('grade') or 'Z')
 with (out/'records.csv').open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore'); w.writeheader()
  for x in rows:
   y=dict(x,authors='; '.join(x.get('authors') or [])); w.writerow({k:"'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for k,v in y.items()})
 (out/'bibliography.txt').write_text('Рабочие библиографические описания (ГОСТ Р 7.0.100-2018). Требуется проверка по типу ресурса.\n'+'\n'.join(f'{i}. {bib(x)}' for i,x in enumerate(rows,1)),encoding='utf-8')
 (out/'bibliographic-references.txt').write_text(
  'Рабочие библиографические ссылки (ГОСТ Р 7.0.5-2008, для сетевых документов ГОСТ Р 7.0.108-2022).\n'
  +'\n'.join(f'{i}. {bib(x, reference=True)}' for i,x in enumerate(rows,1)),encoding='utf-8')
 (out/'report.md').write_text('# Реестр источников\n\n'+ '\n\n'.join(f'## {x.get("title")}\nСтатус: {x.get("status")}\n\n{bib(x)}\n\n{x.get("summary", "Выводы не проверены.")}\n\nОграничения: {x.get("limitations", "Не установлены")}' for x in rows),encoding='utf-8')
 try:
  from docx import Document
  d=Document(); d.add_heading('Реестр источников',0)
  for x in rows: d.add_heading(str(x.get('title')),1); d.add_paragraph(bib(x)); d.add_paragraph('Статус: '+str(x.get('status'))); d.add_paragraph(str(x.get('summary','Выводы не проверены.')))
  d.save(out/'report.docx')
 except ImportError: pass
 try:
  from openpyxl import Workbook
  w=Workbook(); s=w.active; s.title='Источники'; s.append(fields)
  for x in rows:
   vals=[('; '.join(x.get(k) or []) if k=='authors' else x.get(k)) for k in fields]; s.append(vals)
   for c in s[s.max_row]:
    if isinstance(c.value,str): c.data_type='s'
  s.freeze_panes='A2'; s.auto_filter.ref=s.dimensions
  for col in s.columns: s.column_dimensions[col[0].column_letter].width=24
  w.save(out/'records.xlsx')
 except ImportError: pass

def save_workspace(x, index):
    from storage import exclusive, replace_text
    x = card(x)
    if x['evidence_level'] not in ('abstract','full_text','scientific_conclusion'):
        raise ValueError('Specify the scope of the primary check')
    if x.get('grade') not in list('ABCDE') or not x.get('grade_reason') or not x.get('topic'):
        raise ValueError('Engineering grade, reason and topic required')
    key = r.doi(x.get('doi') or x['url'])
    fields = ('topic','grade','grade_reason','evidence_level','checked','summary','limitations','evidence_locator','conclusion_check')
    finding = {k:x[k] for k in fields if k in x}
    with exclusive(index.parent):
        original = index.read_bytes()
        rows = json.loads(original)
        matches = [row for row in rows if key in {r.doi(row.get(k)) for k in ('source','doi','revision')} or row.get('source')==x['url']]
        if len(matches)>1:
            raise ValueError('Multiple matching Workspace records')
        if matches:
            row=matches[0]
        else:
            row=dict(id=x['id'],title=x['title'],source=x['url'],tags=['research'],revision=x.get('doi') or x['checked'],locator=x['evidence_locator'],status='verified_source')
            rows.append(row)
        findings=row.setdefault('research_findings',[])
        if finding not in findings:
            findings.append(finding)
            backup=index.with_name('index.before-'+hashlib.sha256(original).hexdigest()[:16]+'.bak')
            if not backup.exists():
                backup.write_bytes(original)
            replace_text(index,json.dumps(rows,ensure_ascii=False,indent=2))
        return row['id']

def citation_search(work,cache):
    if not re.fullmatch(r'W[0-9]+',work):
        raise ValueError('OpenAlex work ID required')
    result={}
    log=[]
    for direction,condition in [('references','cited_by'),('citations','cites')]:
        try:
            data,hit=r.fetch(r.SOURCES['openalex'],{'filter':condition+':'+work,'per-page':25},cache)
            result[direction]=[dict(x,status='metadata_only') for x in r.normalize('openalex',data)]
            log.append(dict(source='openalex',direction=direction,status='ok',cache_hit=hit))
        except Exception as error:
            log.append(dict(source='openalex',direction=direction,status='cooldown' if isinstance(error,r.CoolingDown) else 'error',error=str(error)))
    successes=sum(x['status']=='ok' for x in log)
    return dict(seed=work,log=log,outcome=['failed','partial','success'][successes],cache_hits=sum(x.get('cache_hit',False) for x in log),network_attempts=sum(x['status']!='cooldown' and not x.get('cache_hit') for x in log),**result)

def main():
 a=argparse.ArgumentParser(); a.add_argument('--cache',type=P,default=r.CACHE); sub=a.add_subparsers(dest='cmd',required=True)
 for cmd in ('verify','oa','leads','citations'):
  p=sub.add_parser(cmd); p.add_argument('value'); p.add_argument('--out',required=True,type=P)
  if cmd!='leads': p.add_argument('--allow-public-query',action='store_true')
  if cmd=='oa': p.add_argument('--email',required=True)
 p=sub.add_parser('card'); p.add_argument('input'); p.add_argument('--store',required=True,type=P)
 p=sub.add_parser('find'); p.add_argument('query'); p.add_argument('--store',required=True,type=P)
 p=sub.add_parser('export'); p.add_argument('input'); p.add_argument('--out',required=True,type=P)
 p=sub.add_parser('workspace'); p.add_argument('input')
 z=a.parse_args()
 if z.cmd in ('verify','oa','citations') and not z.allow_public_query: a.error('Public query confirmation required')
 if z.cmd=='verify': write(z.out,verify(z.value,z.cache))
 elif z.cmd=='oa': write(z.out,oa(z.value,z.email,z.cache))
 elif z.cmd=='workspace': print(save_workspace(read(z.input),P.home()/'.codex/engineering-workspace/knowledge/index.json'))
 elif z.cmd=='citations':
  result=citation_search(z.value,z.cache); write(z.out,result)
  raise SystemExit({'success':0,'partial':2,'failed':3}[result['outcome']])
 elif z.cmd=='leads': write(z.out,leads(z.value))
 elif z.cmd=='card':
  x=card(read(z.input)); p=z.store/(x['id']+'.json');
  if p.exists() and read(p)!=x: raise ValueError('Existing card differs; review manually before replacing')
  write(p,x); print(p)
 elif z.cmd=='find':
  print(json.dumps([x for p in sorted(z.store.glob('*.json')) if z.query.casefold() in json.dumps(x:=read(p),ensure_ascii=False).casefold()],ensure_ascii=False))
 elif z.cmd=='export':
  x=read(z.input); export(x['records'] if isinstance(x,dict) and 'records' in x else x if isinstance(x,list) else [x],z.out)
if __name__=='__main__': main()
