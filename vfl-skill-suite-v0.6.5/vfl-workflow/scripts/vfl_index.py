"""Offline sparse candidate retrieval. Candidates are never semantic conclusions."""
import argparse, collections, hashlib, json, math, re, time
from pathlib import Path
from vfl_data import connect, guard, get, put, load_records, write_json, digest
VERSION='global-index/1'
DEFAULT={'top_k':4,'posting_limit':80,'query_terms':24,'min_similarity':0.22}
OPPOSITES=[('enable','disable'),('valid','invalid'),('stall','no-stall'),('allow','forbid'),('accept','reject')]
WORDS={'enable':['enable','enabled','使能'],'disable':['disable','disabled','禁用'], 'valid':['valid','有效'],'invalid':['invalid','无效'],'stall':['stall','阻塞'],'no-stall':['no-stall','no stall','不阻塞'],'allow':['allow','允许'],'forbid':['forbid','禁止','不允许'],'accept':['accept','接受'],'reject':['reject','拒绝']}
STOP=set('does not with are and the should shall must when then test verify check feature testpoint mode value enabled disabled enable disable valid invalid allow forbid accept reject stall normal'.split())
def norm(s):
 s=str(s).replace('\r\n','\n').replace('\r','\n').strip()
 return s if any(q in s for q in ('"', "'", '`')) else ' '.join(s.split())
def grams(s):
 s=norm(s).casefold();return set(s[i:i+3] for i in range(max(0,len(s)-2)))
def symbols(s):return {v.casefold() for v in re.findall(r'[A-Za-z_][A-Za-z_0-9.]*',s) if len(v)>2 and v.casefold() not in STOP}
def behaviors(s):
 s=s.casefold();out=set()
 # Match longer negative expressions first; erase consumed spans to avoid valid inside invalid.
 for token,label in sorted([(t,k) for k,ts in WORDS.items() for t in ts],key=lambda x:-len(x[0])):
  pat=r'(?<![a-z_])'+re.escape(token)+r'(?![a-z_])' if token[0].isascii() else re.escape(token)
  if re.search(pat,s):out.add(label);s=re.sub(pat,' ',s)
 return out

def conditions(r):
 # Explicit condition clauses only; expected output assignments are not preconditions.
 out={};text=r.get('text','')
 match=re.match(r'^\s*(?:if\s+|when\s+|当\s*|若\s*)(.+?)(?:\bthen\b|则|时|[,;，；:：])',text,re.I)
 if match:
  if re.search(r'\b(if|when)\b|当|若',text[match.end():],re.I):return {},False
  clause=match[1]
  if re.search(r'\bor\b|或|!=|>=|<=|[<>]',clause,re.I):return {},False
  parts=re.split(r'\band\b|&&|且',clause,flags=re.I)
  for part in parts:
   m=re.fullmatch(r'\s*([A-Za-z_][\w.]*)\s*==?\s*([A-Za-z_0-9]+)\s*',part)
   if not m:return {},False
   k,v=m.groups()
   if k in out and out[k]!=v:return {},False
   out[k]=v
 for k,v in r.get('fields',{}).items():
  if k.casefold() in ('version','mode','版本','模式'):
   if isinstance(v,dict) and v.get('formula') is not None:return {},False
   value=v.get('raw_value') if isinstance(v,dict) else v
   if value not in (None,''):
    if not re.fullmatch(r'[\w.-]+',str(value)):return {},False
    out[k.casefold()]=str(value)
 # Unknown inherited/prose conditions forbid same/overlap declarations.
 complete=bool(out) and not (re.search(r'\b(if|when)\b|当|若',text,re.I) and match is None) and not r.get('conditions') and not re.search(r'\b(unless|except|provided)\b|除非|除了',text,re.I)
 return out,complete

def relation(a,b):
 x,cx=conditions(a);y,cy=conditions(b)
 if not cx or not cy:return 'unknown'
 # Different literal spellings need a declared type before a numeric comparison.
 for k in x.keys()&y.keys():
  if x[k]!=y[k] and any(re.fullmatch(r'0[xXbBoO][0-9A-Fa-f]+|0[0-9]+',v) for v in (x[k],y[k])):
   return 'unknown'
 if any(x[k]!=y[k] for k in x.keys()&y.keys()):return 'exclusive'
 return 'same' if x==y else 'overlap'

def alias_present(name,text):
 pattern=re.escape(name.casefold())
 if re.fullmatch(r'[a-zA-Z_][a-zA-Z_0-9.]*',name):pattern=r'(?<![a-z0-9_])'+pattern+r'(?![a-z0-9_])'
 return re.search(pattern,text.casefold()) is not None

def discover(records,config=None,aliases=None):
 started=time.perf_counter();cfg={**DEFAULT,**(config or {})};aliases=aliases or {'confirmed':{},'suspected':{}}
 if not isinstance(cfg['min_similarity'],(int,float)) or not 0<=cfg['min_similarity']<=1:raise ValueError('min_similarity must be between zero and one')
 for lane,table in aliases.items():
  if lane not in ('confirmed','suspected') or not isinstance(table,dict):raise ValueError('Invalid alias lane')
  if any(not isinstance(k,str) or not k or not isinstance(v,list) or any(not isinstance(x,str) or not x for x in v) for k,v in table.items()):raise ValueError('Aliases require nonempty names and lists of nonempty strings')
 for k in ('top_k','posting_limit','query_terms'):
  if type(cfg[k]) is not int or cfg[k]<1:raise ValueError('positive integer required: '+k)
 rs={k:r for k,r in records.items() if r.get('role')=='testpoint' and r.get('role_status')=='confirmed'}
 keys=sorted(rs);pairs={};deferred=[];bytext=collections.defaultdict(list);inv=collections.defaultdict(list);obj=collections.defaultdict(list);features={};vectors={};acts={}
 def add(a,b,lane,evidence,score=1):
  if a==b:return
  pair=tuple(sorted((a,b)));v=pairs.setdefault(pair,{'candidate_id':'C'+hashlib.sha256(json.dumps(pair).encode()).hexdigest()[:20],'record_keys':list(pair),'status':'pending_review','paths':{},'condition_relation':relation(rs[a],rs[b]),'source_refs':[rs[x].get('source_refs',[]) for x in pair]})
  hit={'evidence':evidence,'score':round(score,5)}
  if hit not in v['paths'].setdefault(lane,[]):v['paths'][lane].append(hit)
 def bounded_group(lane,label,members):
  if len(members)>cfg['posting_limit']:
   deferred.append({'lane':lane,'label':label,'record_keys':members,'reason':'posting_limit; all members retained, relationships unreviewed'});return []
  return members
 for k in keys:
  r=rs[k];s=r.get('text','');bytext[norm(s)].append(k);vectors[k]=grams(s);acts[k]=behaviors(s)
  for g in vectors[k]:inv[g].append(k)
  terms=symbols(s+' '+str(r.get('raw_id') or ''))
  parent=r.get('parent_key');seen=set()
  while parent and parent in records and parent not in seen:
   seen.add(parent);pr=records[parent];terms|=symbols(str(pr.get('raw_id',''))+' '+pr.get('text',''));parent=pr.get('parent_key')
  for canonical,names in aliases.get('confirmed',{}).items():
   if any(alias_present(n,s) for n in [canonical]+names):terms.add('alias:'+canonical)
  for canonical,names in aliases.get('suspected',{}).items():
   if any(alias_present(n,s) for n in [canonical]+names):terms.add('suspected_alias:'+canonical)
  features[k]=terms
  for t in terms:obj[t].append(k)
 # Exact groups use star edges, plus explicit full-group membership. No quadratic expansion.
 exact=[]
 for text,members in bytext.items():
  if text and len(members)>1:
   exact.append({'record_keys':members,'reason':'format-normalized identical text'})
   for b in members[1:]:add(members[0],b,'A','identical text')
 idf={g:math.log(1+len(keys)/(1+len(v))) for g,v in inv.items()}
 lengths={k:math.sqrt(sum(idf[g]**2 for g in vectors[k])) or 1 for k in keys}
 omitted_postings={g:v for g,v in inv.items() if len(v)>cfg['posting_limit']}
 if omitted_postings:deferred.append({'lane':'B','reason':'high-frequency ngrams skipped','posting_count':len(omitted_postings),'record_keys':sorted({k for v in omitted_postings.values() for k in v})})
 for a in keys:
  terms=sorted((g for g in vectors[a] if len(inv[g])<=cfg['posting_limit']),key=lambda g:(-idf[g],g));scores=collections.defaultdict(float)
  if len(terms)>cfg['query_terms']:deferred.append({'lane':'B','record_keys':[a],'reason':'query_terms cap','omitted_terms':len(terms)-cfg['query_terms']})
  for g in terms[:cfg['query_terms']]:
   for b in inv[g]:
    if a!=b:scores[b]+=idf[g]**2
  ranked=sorted(((s/(lengths[a]*lengths[b]),b) for b,s in scores.items()),reverse=True)
  qualified=[(s,b) for s,b in ranked if s>=cfg['min_similarity']]
  for s,b in qualified[:cfg['top_k']]:add(a,b,'B','sparse character trigram TF-IDF retrieval',s)
  if len(qualified)>cfg['top_k']:deferred.append({'lane':'B','record_keys':[a]+[b for _,b in qualified[cfg['top_k']:]],'reason':'top_k; retrieved but unscheduled'})
 for term,members in sorted(obj.items()):
  active=bounded_group('C',term,members)
  for i,a in enumerate(active):
   others=active[:i]+active[i+1:]
   for b in others[:cfg['top_k']]:add(a,b,'C',{'object':term,'alias_status':'suspected' if term.startswith('suspected_alias:') else 'lexical_or_confirmed'})
   if len(others)>cfg['top_k']:deferred.append({'lane':'C','record_keys':[a]+others[cfg['top_k']:],'reason':'business top_k','object':term})
  # D is bounded BEFORE pair scoring. Oversized object membership stays a single unresolved group.
  if len(members)>cfg['posting_limit']:
   if any(any(p in acts[k] for k in members) and any(n in acts[k] for k in members) for p,n in OPPOSITES):
    deferred.append({'lane':'D','record_keys':members,'object':term,'reason':'logic posting_limit; unreviewed relationships retained'})
   logic_members=members[:cfg['posting_limit']]
  else:logic_members=members
  for positive,negative in OPPOSITES:
   left=[k for k in logic_members if positive in acts[k]];right=[k for k in logic_members if negative in acts[k]]
   if not left or not right:continue
   for a in left:
    ranked=sorted((b for b in right if b!=a),key=lambda b:({'same':0,'overlap':1,'unknown':2,'exclusive':3}[relation(rs[a],rs[b])],b))
    for b in ranked[:cfg['top_k']]:add(a,b,'D',{'object':term,'opposites':[positive,negative],'candidate_only':True})
    if len(ranked)>cfg['top_k']:deferred.append({'lane':'D','record_keys':[a]+ranked[cfg['top_k']:],'reason':'logic top_k; not reviewed','object':term})
 return {'schema':VERSION,'config':cfg,'aliases':aliases,'candidates':list(pairs.values()),'exact_groups':exact,'unreviewed':deferred,'statistics':{'records':len(keys),'candidates':len(pairs),'by_path':{p:sum(p in v['paths'] for v in pairs.values()) for p in 'ABCD'},'deferred_groups':len(deferred),'seconds':time.perf_counter()-started},'limits':['Lexical candidate retrieval only; no semantic decisions.','Conditions cover explicit scalar equalities only; unknown prose is not equality.','Per-path truncation and high-frequency terms can miss relationships.']}

def build(db,config=None,aliases=None):
 from vfl_review import review_row_stats
 existing=get(db,'global_candidates')
 if get(db,'review_plan'):
  requested={**DEFAULT,**(config or {})};requested_aliases=aliases or {'confirmed':{},'suspected':{}}
  if existing and existing.get('record_digest')==get(db,'record_digest') and existing.get('config')==requested and existing.get('aliases')==requested_aliases:return existing
  raise ValueError('Cannot replace an index attached to an active plan; preserve outputs and explicitly reset/replan')
 records=load_records(db)
 stats=review_row_stats(db,records)
 if stats['source_content_rows']<=stats['whole_row_limit']:raise ValueError('Global candidate engine is Large-only (>1000 content rows)')
 result=discover(records,config,aliases);result['record_digest']=get(db,'record_digest');result['source_sha256']=get(db,'source')['sha256']
 with db:
  put(db,'global_candidates',result);put(db,'global_candidates_digest',digest(result))
 return result

def lookup(db,identifiers,limit=100):
 if not identifiers or len(identifiers)>100 or type(limit) is not int or not 1<=limit<=1000:raise ValueError('lookup requires 1..100 identifiers and limit 1..1000')
 index=get(db,'global_candidates')
 if not index or index.get('record_digest')!=get(db,'record_digest'):raise ValueError('No current global index')
 requested=set(identifiers);matched=[];found=set()
 for candidate in index['candidates']:
  hits=requested & ({candidate['candidate_id']}|set(candidate['record_keys']))
  if hits:matched.append(candidate);found.update(hits)
 if requested-found:raise ValueError('Unknown or noncandidate identifiers: '+str(sorted(requested-found)))
 selected=matched[:limit];keys=sorted({k for c in selected for k in c['record_keys']})
 records=[]
 for k in keys:
  row=db.execute('SELECT data FROM records WHERE key=?',(k,)).fetchone()
  if row is None:raise ValueError('Candidate source record missing')
  records.append(json.loads(row[0]))
 return {'status':'lookup_only','candidates':selected,'records':records,'matched_count':len(matched),'omitted_candidate_ids':[c['candidate_id'] for c in matched[limit:]],'notice':'Omitted candidates remain pending; this query never rebuilds the index or claims a review.'}


def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',required=True);p.add_argument('--out',required=True);p.add_argument('--config');p.add_argument('--aliases');p.add_argument('--lookup',nargs='+');p.add_argument('--limit',type=int,default=100);a=p.parse_args()
 with connect(a.run) as db:
  guard(db,a.run)
  if a.lookup:
   if a.config or a.aliases:raise ValueError('lookup cannot change config/aliases')
   r=lookup(db,a.lookup,a.limit);write_json(a.out,r);print(json.dumps({'matched_count':r['matched_count'],'returned':len(r['candidates'])}));return
  r=build(db,json.loads(Path(a.config).read_text()) if a.config else None,json.loads(Path(a.aliases).read_text()) if a.aliases else None);write_json(a.out,r)
 print(json.dumps(r['statistics']))
if __name__=='__main__':main()
