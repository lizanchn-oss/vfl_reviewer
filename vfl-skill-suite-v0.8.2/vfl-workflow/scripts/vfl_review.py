#!/usr/bin/env python3
"""Whole-document or branch/topic review; no model API and no pair enumeration."""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from vfl_data import connect, digest, get, guard, js, load_records, put, read_json, write_json
from vfl_jobs import (base_packet, context_records, eligible, measure, rules_fingerprint,
                      store_task, claim_task, submit, audit, export_report, requeue)

KINDS = ('whole', 'branch', 'topic', 'supplement')
CHECKS = ('duplicate', 'conflict', 'historical_remnant')
# v0.5.21 routing policy: actual content rows in confirmed VFL regions.
WHOLE_ROW_LIMIT = 1000
# These numbers are a starting profile, not measurements of a particular platform.
PROFILE = {'context_limit': 204800, 'output_reserve': 32000,
           'prompt_overhead': 16000, 'history_tokens': 0,
           'supplement_reserve': 8000, 'safety_margin': 16000,
           'counter': 'utf8-bytes', 'input_limit': None,
           'session_task_limit': 1, 'max_topic_records': 80}


def budget(profile):
    for k in ('context_limit','output_reserve','prompt_overhead','history_tokens',
              'supplement_reserve','safety_margin','session_task_limit','max_topic_records'):
        if type(profile.get(k)) is not int or profile[k] < (1 if k in ('context_limit','output_reserve','session_task_limit','max_topic_records') else 0):
            raise ValueError('Need actual nonnegative integer profile field: '+k)
    available = profile['context_limit'] - sum(profile[k] for k in
        ('output_reserve','prompt_overhead','history_tokens','supplement_reserve','safety_margin'))
    limit = profile.get('input_limit')
    if limit is not None:
        if type(limit) is not int or limit < 1: raise ValueError('input_limit must be positive or null')
        available = min(available, limit)
    if available < 4096: raise ValueError('Insufficient request budget; use a fresh context or correct the profile')
    counter = profile.get('counter')
    measure({}, counter)
    return available


def require_plan(db):
    p = get(db,'review_plan')
    if not p or p['epoch'] != get(db,'epoch') or p['record_digest'] != get(db,'record_digest'):
        raise ValueError('No current v0.5.3 plan; run plan first')
    if p['rules_fingerprint'] != rules_fingerprint():
        raise ValueError('Rules changed; preserve this run, explicitly reset review and replan')
    if p['mode']=='large' and p.get('global_index_digest') != get(db,'global_candidates_digest'):
        raise ValueError('Global index changed; preserve results and reset/replan explicitly')
    return p


def aliases(db):
    return get(db,'review_aliases',{}) or {}  # short -> source record key; never sent in every packet


def compact_index(db):
    original = load_records(db); reverse = {v:k for k,v in aliases(db).items()}
    fields = ('role','level','role_status','parent_status','raw_id','text','source_refs',
              'lifecycle_status','fields','conditions')
    result = {}
    def remap(value):
        if isinstance(value,str): return reverse.get(value,value)
        if isinstance(value,list): return [remap(x) for x in value]
        if isinstance(value,dict): return {k:remap(v) for k,v in value.items()}
        return value
    for k,r in original.items():
        item = {f:remap(r[f]) for f in fields if f in r}
        item.update(record_key=reverse[k], parent_key=reverse.get(r.get('parent_key')),
                    reading_group_key=reverse.get(r.get('reading_group_key')),
                    context_record_keys=[reverse[x] for x in r.get('context_record_keys',[])])
        # Omit only empty optional containers/references; preserve all source text and nonempty fields.
        for optional in ('conditions','fields','context_record_keys','reading_group_key','level'):
            if item.get(optional) in (None, [], {}): item.pop(optional,None)
        result[reverse[k]] = item
    return result


# Whole-only transport: omit repeated *known* defaults; keep the full source in SQLite.
# No semantic fields or original source references are removed from the persistent corpus.
WHOLE_FIELD_DEFAULTS = {'role_status':'confirmed', 'parent_status':'confirmed',
                        'lifecycle_status':'unknown'}


def pack_whole_record(r):
    """Keep verbatim text/conditions/fields; group redundant cell-ref sheet names."""
    result = dict(r)
    refs = result.get('source_refs')
    if isinstance(refs, list) and all(isinstance(ref,dict) and
            set(ref)=={'sheet','coordinate'} and isinstance(ref['sheet'],str) and
            isinstance(ref['coordinate'],str) for ref in refs):
        grouped = {}
        for ref in refs:
            grouped.setdefault(ref['sheet'], []).append(ref['coordinate'])
        # Group only if it preserves the exact original order (interleaved sheets stay verbatim).
        reconstructed=[{'sheet':sheet,'coordinate':coordinate} for sheet,coords in grouped.items() for coordinate in coords]
        if reconstructed == refs: result['source_refs'] = grouped
    # Keep any source refs carrying more than a coordinate in their original format.
    missing=[]
    for field, default in WHOLE_FIELD_DEFAULTS.items():
        if field not in result:
            missing.append(field)
        elif result[field] == default:
            del result[field]
    if missing:result['record_fields_absent']=missing
    return result


def unpack_whole_record(r, defaults=WHOLE_FIELD_DEFAULTS):
    """Explicit lossless inverse for protocol tests and downstream adapters."""
    item=dict(r)
    refs=item.get('source_refs')
    if isinstance(refs,dict):
        item['source_refs']=[{'sheet':sheet, 'coordinate':coordinate}
                             for sheet,coordinates in refs.items() for coordinate in coordinates]
    absent=set(item.pop('record_fields_absent',[]))
    for field,value in defaults.items():
        if field not in item and field not in absent:item[field]=value
    return item


def whole_hints(index, keys, max_groups=24, max_members=10):
    """A bounded deterministic *retrieval aid*, never a semantic verdict or a coverage cap."""
    by_id=defaultdict(list); by_text=defaultdict(list)
    for k in keys:
        r=index[k]
        rid=r.get('raw_id')
        # Feature ID repetition is a deterministic report item, not a lead for
        # model semantic analysis. Keep TP ID hints and all textual semantic leads.
        if r.get('role') == 'testpoint' and rid is not None and str(rid).strip():
            by_id[str(rid).strip()].append(k)
        raw=r.get('text') or ''
        if raw.strip():by_text[' '.join(raw.split()).casefold()].append(k)
    groups=[]
    for lane,table in (('same_id',by_id),('same_text',by_text)):
        for name,members in table.items():
            if len(members)>1:
                groups.append({'reason':lane,'members':members,'label':name if lane=='same_id' else None})
    # Larger groups first; stable source order breaks ties.
    order={k:i for i,k in enumerate(keys)}
    groups.sort(key=lambda x:(-len(x['members']),order[x['members'][0]],x['reason']))
    chosen=groups[:max_groups]
    return {'groups':[{'reason':g['reason'],'record_keys':g['members'][:max_members],
                       'member_count':len(g['members']),
                       'undisplayed_members':max(0,len(g['members'])-max_members),
                       **({'raw_id':g['label']} if g['label'] is not None else {})} for g in chosen],
            'groups_found':len(groups),'groups_not_listed':max(0,len(groups)-len(chosen)),
            'rule':'Exact TP IDs only; duplicate Feature IDs are reported mechanically in HTML without a model re-check. Exact text hints remain cross-role. Retrieval leads, not semantic verdicts; display cap affects hints only.'}



def whole_global_hints(index, full_index, max_candidates=36):
    """Compact A/B/C/D retrieval leads. Original records and entire index remain on disk.

    Capped *display* is not a candidate dropping rule and never proves semantic coverage.
    """
    rows = full_index['candidates']
    priority = {'D': 4, 'A': 3, 'C': 2, 'B': 1}
    def score(c):
        paths = c.get('paths', {})
        bonus = min(3, len(paths)-1) if paths else 0
        if c.get('condition_relation') in ('same', 'overlap'): bonus += 1
        return (max([priority[x] for x in paths] or [0]),bonus, len(paths))
    ranked = sorted(rows,key=lambda c:(tuple(-x for x in score(c)), tuple(c['record_keys'])))
    selected=[]; visited=set()
    # Reserve balanced visibility for all four complementary lanes. A candidate
    # shared by multiple lanes appears only once; unfilled quotas are returned.
    quotas={'D':(max_candidates+3)//4, 'A':(max_candidates+3)//4,
            'C':(max_candidates+3)//4, 'B':max_candidates-3*((max_candidates+3)//4)}
    if quotas['B']<0:quotas={'D':1,'A':1,'C':1,'B':0}  # tiny test caps
    for lane in 'DACB':
        taken=0
        for candidate in ranked:
            if len(selected)>=max_candidates or taken>=quotas[lane]:break
            if lane in candidate['paths'] and candidate['candidate_id'] not in visited:
                selected.append(candidate);visited.add(candidate['candidate_id']);taken+=1
    for candidate in ranked:
        if len(selected)>=max_candidates:break
        if candidate['candidate_id'] not in visited:
            selected.append(candidate);visited.add(candidate['candidate_id'])
    id_leads=whole_hints(index,sorted(index),max_groups=8,max_members=8)
    # Repeated TP IDs are emitted separately as unbounded deterministic mechanical markers
    # in the small Whole review material; do not duplicate/cap them inside semantic hints.
    same_text_groups=[]
    for group in id_leads['groups']:
        if group.get('reason')!='same_text':continue
        members=[index[k] for k in group.get('record_keys',[]) if k in index]
        member_ids={str(r.get('raw_id')) for r in members if r.get('role')=='testpoint' and r.get('raw_id') is not None and str(r.get('raw_id')).strip()}
        # If all displayed members are one repeated literal TP ID, the mechanical
        # marker already carries this fact; do not duplicate it as a semantic hint.
        if len(members)>1 and len(member_ids)==1 and all(r.get('role')=='testpoint' for r in members):
            continue
        same_text_groups.append(group)
    return {
        'schema':'whole-global-hints/1',
        'same_text_groups':same_text_groups,
        'duplicate_tp_ids_in_mechanical_markers':True,
        'candidate_index_file':'whole_candidates.json',
        'index_statistics':full_index['statistics'],
        'display_limit':max_candidates, 'shown':len(selected),
        'omitted_candidates':len(rows)-len(selected),
        'deferred_retrieval_groups':len(full_index.get('unreviewed',[])),
        'candidates':[{
            'record_keys':c['record_keys'],
            'paths':sorted(c['paths']),
            'condition_relation':c['condition_relation'],
            'object_terms':list(dict.fromkeys(str(hit['evidence'].get('object')) for lane in ('C','D')
                for hit in c['paths'].get(lane,[]) if isinstance(hit.get('evidence'),dict)
                and hit['evidence'].get('object')))[:2]
        } for c in selected],
        'rule':'A exact text, B lexical similarity, C object, D opposite behavior; retrieval only, not conclusions. Repeated TP IDs are provided in a separate unbounded mechanical-marker section, not duplicated here. Only semantic candidates display is capped. Missing/omitted/deferred relationships do not themselves trigger exhaustive rescans.'
    }

def packet(db,index,keys,kind,title,whole_hints_override=None):
    # The command already validated rules at entry; do not hash every source file per trial record.
    config = get(db,'review_plan') or {}
    p = base_packet(db,kind,config.get('rules_fingerprint'))
    primary=[index[k] for k in keys]
    supporting=list(context_records(index,keys).values())
    if kind=='whole':
        p.update(record_keys=keys,records=[pack_whole_record(r) for r in primary],
                 context_records=[pack_whole_record(r) for r in supporting],
                 record_field_defaults=WHOLE_FIELD_DEFAULTS,
                 source_refs_encoding='Plain sheet/coordinate refs grouped by sheet; extended refs stay as original lists. record_fields_absent marks truly missing statuses.',
                 review_hints=whole_hints_override if whole_hints_override is not None else whole_hints(index,keys))
    else:
        p.update(record_keys=keys, records=primary, context_records=supporting)
    p.update(title=title,required_rules=['vfl-reviewer/references/review-worker.md'],
             key_format='run-scoped aliases; submit using these exact keys',
             review_checks=list(CHECKS))
    return p


def fits(p,limit,counter):
    return measure(p,counter) <= limit-2048


def pack(db,index,keys,kind,title,limit,counter,max_records=None):
    """Keep each source intact; an oversized single record is blocked, never truncated."""
    chunks=[]; current=[]
    for key in keys:
        trial=current+[key]
        if current and ((max_records and len(trial)>max_records) or not fits(packet(db,index,trial,kind,title),limit,counter)):
            chunks.append(current); current=[]
        current.append(key)
    if current: chunks.append(current)
    return chunks



def review_row_stats(db, records):
    """Count source physical rows with content in the reviewed VFL regions.

    Not TP count, Excel max_row (which can include formatting), or task count.
    Source rows are measured independently from the normalized records, so
    unclassified notes or other content in a confirmed region still count.
    """
    meta = get(db, 'corpus_metadata', {}) or {}
    mapping = meta.get('layout_mapping') or {}
    regions = mapping.get('regions') or []
    if mapping.get('confirmed') is True and regions:
        windows = [(r['sheet'], int(r['start_row']), int(r['end_row'])) for r in regions]
        basis = 'confirmed_vfl_regions_nonempty_source_rows'
    else:
        # Imported third-level/custom-layout corpora may not have regions.
        # Read all populated rows of sheets that actually supplied records,
        # rather than silently assuming row_count == record_count.
        sheets = sorted({ref['sheet'] for r in records.values() for ref in r.get('source_refs', [])})
        if not sheets:
            raise ValueError('Cannot determine VFL source rows; verify source references before review planning')
        windows = [(sheet, 1, int(db.execute('SELECT max(row) FROM cells WHERE sheet=? AND relevant=1', (sheet,)).fetchone()[0] or 0)) for sheet in sheets]
        basis = 'source_record_sheets_nonempty_rows_fallback'
    by_sheet = defaultdict(set)
    for sheet, start, end in windows:
        if start < 1 or end < start:
            raise ValueError('Invalid confirmed VFL region for row count: '+str((sheet,start,end)))
        for (number,) in db.execute(
            'SELECT DISTINCT row FROM cells WHERE sheet=? AND relevant=1 AND col<=7 AND row BETWEEN ? AND ?',
            (sheet,start,end)):
            by_sheet[sheet].add(number)
    total = sum(len(v) for v in by_sheet.values())
    if total == 0:
        raise ValueError('No nonempty source rows in reviewed VFL regions; cannot determine Whole/Large route')
    return {'source_content_rows': total, 'by_sheet': {k:len(v) for k,v in sorted(by_sheet.items())},
            'count_basis': basis, 'whole_row_limit': WHOLE_ROW_LIMIT,
            'note': 'Only A–G physical populated rows count (B–G content for review); H+ alone cannot change Whole/Large routing.'}

def plan(db,profile,mode='auto'):
    if get(db,'batch_plan'):raise ValueError('0.6 batch run: use vfl_batch.py status')
    if get(db,'record_digest') is None: raise ValueError('Parse/import source before planning')
    existing=get(db,'review_plan')
    if existing:
        existing=require_plan(db)
        if existing['profile']==profile and existing['requested_mode']==mode:
            return status(db)
        raise ValueError('Plan already exists; use reset explicitly (archives all review results)')
    if db.execute("SELECT 1 FROM tasks WHERE kind!='structure'").fetchone():
        raise ValueError('Legacy review tasks exist; preserve old run/results and use a new run for v0.5')
    if mode not in ('auto','whole','large'): raise ValueError('Review mode must be auto, whole, or large')
    original=load_records(db)
    if not eligible(original): raise ValueError('No confirmed review records; resolve structure first')
    row_stats=review_row_stats(db,original)
    # Hard routing boundary: small VFLs always get ONE Whole review task.
    # No user flag or context-budget estimate may split those records.
    is_small = row_stats['source_content_rows'] <= WHOLE_ROW_LIMIT
    if is_small and mode == 'large':
        raise ValueError('VFL contains <=1000 content rows: Whole is mandatory; --mode large is not allowed')
    selected = 'whole' if is_small or mode == 'whole' else 'large'
    # Whole never calls budget(), fits(), or measure() to gate planning.
    # Large retains the original budget/profile validation and chunking policy.
    limit = budget(profile) if selected == 'large' else None
    counter = profile.get('counter', 'utf8-bytes')
    global_index=None
    if selected=='large':
        from vfl_index import build
        global_index=get(db,'global_candidates')
        if not global_index or global_index.get('record_digest')!=get(db,'record_digest'):
            global_index=build(db)
        directory=Path(db.execute('PRAGMA database_list').fetchone()[2]).parent
        write_json(directory/'global_candidates.json',global_index)
    with db:
        put(db,'review_aliases',{f'R{i:06d}':k for i,k in enumerate(original,1)})
        index=compact_index(db); keys=eligible(index)
        # Whole uses the already implemented A/B/C/D sparse retriever without
        # creating any Topic/Branch tasks or applying the Large-only build() guard.
        # Full candidates stay in the run directory; only bounded references enter the LLM input.
        if selected=='whole':
            from vfl_index import discover
            full_whole_index=discover(index)
            directory=Path(db.execute('PRAGMA database_list').fetchone()[2]).parent
            write_json(directory/'whole_candidates.json',full_whole_index)
            hints=whole_global_hints(index,full_whole_index)
            whole=packet(db,index,keys,'whole','全文内部评审：包含跨分支和跨表检查',whole_hints_override=hints)
        else:
            whole=None
        config={'mode':selected,'requested_mode':mode,'profile':profile,'budget':limit,
                'counter':counter,'transport_reserve':1024,'rules_version':'vfl-suite-0.5.9',
                'rules_fingerprint':rules_fingerprint(),'epoch':get(db,'epoch'),
                'record_digest':get(db,'record_digest'),'row_stats':row_stats,
                'routing_policy':f'<= {WHOLE_ROW_LIMIT} content rows: mandatory unsplit Whole, regardless of profile; > {WHOLE_ROW_LIMIT}: Large by default, explicit Whole allowed',
                'whole_budget_policy':'disabled' if selected=='whole' else 'not_applicable',
                'whole_payload_units':None,
                'measurement':'Whole: no input/token budget calculation or enforcement; platform may reject an oversized request' if selected=='whole' else
                    ('UTF-8 byte input estimate; not exact model tokens' if counter=='utf8-bytes' else
                     'Encoding token count; external overhead remains caller-supplied')}
        if selected=='large':config['global_index_digest']=digest(global_index)
        put(db,'review_plan',config); put(db,'plan',config);put(db,'topic_index',None)
        if selected=='whole': store_task(db,whole,None,counter,skip_budget_check=True)
        else:
            branch_splits=[]
            groups=defaultdict(list)
            for key in keys:
                r=index[key]
                root=key if r['role']=='feature' else r.get('parent_key') or key
                groups[root].append(key)
            # Retain feature groups if possible; combine small neighboring groups in one task.
            pending=[]
            for branch, members in groups.items():
                chunks=pack(db,index,members,'branch','功能分支内部评审与对象索引',limit,counter)
                if len(chunks)>1:
                    branch_splits.append({'branch_key':aliases(db)[branch], 'record_keys':[aliases(db)[k] for k in members], 'chunks':len(chunks), 'reason':'功能分支被分片；片间关系没有整体审视，专题检索不等于完整补查'})
                for chunk in chunks:
                    if pending and not fits(packet(db,index,pending+chunk,'branch','功能分支内部评审与对象索引'),limit,counter):
                        store_task(db,packet(db,index,pending,'branch','功能分支内部评审与对象索引'),limit-1024,counter);pending=[]
                    pending+=chunk
            if pending: store_task(db,packet(db,index,pending,'branch','功能分支内部评审与对象索引'),limit-1024,counter)
            config['branch_splits']=branch_splits;put(db,'review_plan',config);put(db,'plan',config)
    return status(db)


def extra_validate(p,result):
    if p['kind'] not in KINDS: return
    if result['status']=='complete':
        checks=result.get('checks',{})
        if any(checks.get(k)!='done' for k in CHECKS):
            raise ValueError('Complete review requires duplicate/conflict/historical_remnant checks=done')
        if not isinstance(result.get('scope_notes'),str) or not result['scope_notes'].strip():
            raise ValueError('Need actual comparison scope_notes, not only record coverage')
        if p['kind']=='whole' and result.get('global_check')!='done':
            raise ValueError('Whole review includes cross-branch/cross-sheet global_check=done')
        if p['kind']=='supplement' and result.get('relationship_check')!='done':
            raise ValueError('Supplement requires actual alias/cross-object relationship_check=done')
    available={r['record_key']:r for r in p['records']+p['context_records']}
    for obj in result.get('objects',[]):
        attribute=obj.get('attribute')
        if attribute:
            q=obj.get('attribute_quote');ref=obj.get('evidence_record_key',obj['record_key'])
            if not q or q not in available[ref]['text']:
                raise ValueError('Attribute requires verbatim attribute_quote in evidence record')
    if p['kind']=='branch':
        if not isinstance(result.get('relation_gaps'),list): raise ValueError('Branch needs relation_gaps list (empty only after actual check)')
        for g in result['relation_gaps']:
            if not g.get('reason') or not g.get('record_keys') or not set(g['record_keys'])<=available.keys():
                raise ValueError('Relation gap needs available record_keys and reason')


def expand_result(db,result):
    """Restore source keys for reports/indexes, without changing quoted text."""
    mapping=aliases(db); result=json.loads(js(result))
    def walk(obj):
        if isinstance(obj,list): return [walk(x) for x in obj]
        if not isinstance(obj,dict): return obj
        for k,v in list(obj.items()):
            if k in ('record_key','evidence_record_key','parent_key','reading_group_key') and isinstance(v,str):obj[k]=mapping.get(v,v)
            elif k in ('record_keys','reviewed_record_keys','context_record_keys') and isinstance(v,list):obj[k]=[mapping.get(x,x) for x in v]
            else:obj[k]=walk(v)
        return obj
    return walk(result)


def topics(db):
    config=require_plan(db)
    if config['mode']=='whole': raise ValueError('Whole review does not require a cross/topic loop')
    if get(db,'topic_index') is not None: return status(db)
    if db.execute("SELECT 1 FROM tasks WHERE kind='branch' AND state!='complete'").fetchone():
        raise ValueError('Complete every branch before building topics')
    source=load_records(db); index=compact_index(db); rev={v:k for k,v in aliases(db).items()}
    groups=defaultdict(set); unknown=set(); no_objects=set(); gaps=[]
    for row in db.execute("SELECT result FROM tasks WHERE kind='branch'"):
        res=json.loads(row[0])
        gaps.extend(res.get('relation_gaps',[]))
        for e in res['object_extraction']:
            if e['status']=='unknown':unknown.add(e['record_key'])
            if e['status']=='no_object':no_objects.add(e['record_key'])
        for o in res['objects']:
            # Exact name only. Neither aliases nor conditions are guessed by code.
            name=o['name'].strip().casefold();groups[('object',name)].add(o['record_key'])
            if o.get('attribute'):groups[('attribute',name+' / '+o['attribute'].strip().casefold())].add(o['record_key'])
    stops={'test','testpoint','feature','check','verify','mode','value','valid','ready','reset'}
    for key in eligible(source):
        r=source[key]
        if r.get('raw_id'):groups[('id',str(r['raw_id']))].add(key)
        norm=' '.join(r['text'].split()).casefold()
        if norm:groups[('text',norm)].add(key)
        # Supplementary symbol retrieval, not a promise of exhaustive alias discovery.
        for term in set(re.findall(r'[a-zA-Z_][a-zA-Z_0-9]{2,}',r['text'])):
            if term.casefold() not in stops:groups[('symbol',term.casefold())].add(key)
    # Add global candidate components to the existing topic scheduler. No pair-task loop.
    global_index=get(db,'global_candidates') or {}
    parents={}
    def root(k):
        parents.setdefault(k,k)
        while parents[k]!=k:
            parents[k]=parents[parents[k]];k=parents[k]
        return k
    for c in global_index.get('candidates',[]):
        a,b=c['record_keys'];ra,rb=root(a),root(b)
        if ra!=rb:parents[rb]=ra
    for g in global_index.get('exact_groups',[]):
        members=g['record_keys']
        for k in members[1:]:parents[root(k)]=root(members[0])
    for k in parents:groups[('global_candidate_component',root(k))].add(k)
    # Group identical member sets instead of enumerating pairs.
    grouped={}
    order={k:i for i,k in enumerate(source)}
    for (lane,name),members in groups.items():
        if len(members)<2:continue
        keys=tuple(sorted(members,key=order.get))
        entry=grouped.setdefault(keys,[])
        entry.append({'lane':lane,'name':name if lane!='text' else '相同正文 '+digest(name)[:12]})
    limit=config['budget'];counter=config['counter'];max_records=config['profile']['max_topic_records']
    # Reuse an existing unsplit topic when it already contains every candidate endpoint.
    for members,reasons in list(grouped.items()):
        if not all(r['lane']=='global_candidate_component' for r in reasons):continue
        for other,other_reasons in grouped.items():
            if other==members or not set(members)<=set(other) or len(other)>max_records:continue
            if fits(packet(db,index,[rev[k] for k in other],'topic',js(other_reasons[:2])[:240]),limit-2048,counter):
                del grouped[members];break
    oversize=[];topic_count=0;supp_count=0
    candidate_tasks=defaultdict(list)
    short_to_source={v:k for k,v in rev.items()}
    candidates_by_key=defaultdict(set)
    candidate_by_id={c['candidate_id']:c for c in global_index.get('candidates',[])}
    for ident,c in candidate_by_id.items():
        for key in c['record_keys']:candidates_by_key[key].add(ident)
    with db:
        for members,reasons in grouped.items():
            short=[rev[k] for k in members];group_id='G'+digest(list(members))[:16]
            # A bounded label; full reasons remain in the index, not every packet.
            title=js(reasons[:2])[:240]
            chunks=pack(db,index,short,'topic',title,limit,counter,max_records)
            if len(chunks)>1:
                oversize.append({'group_id':group_id,'record_count':len(short),'chunks':len(chunks),
                    'reason':'专题已分片；片间关系尚未整体复核，不能因各片完成宣称该专题完整'})
            for n,chunk in enumerate(chunks,1):
                p=packet(db,index,chunk,'topic',title);p.update(topic_group=group_id,part=n,parts=len(chunks))
                chunk_sources={short_to_source[k] for k in chunk}
                candidate_ids=set().union(*(candidates_by_key[k] for k in chunk_sources))
                links=[candidate_by_id[i] for i in sorted(candidate_ids) if set(candidate_by_id[i]['record_keys'])<=chunk_sources]
                shown={}
                for lane in 'ABCD':
                    for c in [c for c in links if lane in c['paths']][:3]:shown[c['candidate_id']]=c
                if shown:p['global_candidate_hints']=[{'candidate_id':c['candidate_id'],'record_keys':[rev[k] for k in c['record_keys']],'paths':c['paths'],'condition_relation':c['condition_relation'],'status':'pending_review'} for c in shown.values()]
                if len(shown)<len(links):
                    p['global_candidate_hints_omitted']=len(links)-len(shown)
                    p['global_candidate_notice']='Hint display only is capped independently per path. All records still require review. Use vfl_index.py --lookup with candidate/source keys for targeted evidence; never load the entire index into model context.'
                # Hints may exceed the packet budget: retain full index on disk, never drop evidence silently.
                if not fits(p,limit-2048,counter):
                    p.pop('global_candidate_hints',None)
                    p['global_candidate_notice']='Candidate details exceed hint budget; full records remain. Candidate evidence retained in global_candidates.json; inspect only relevant keys if needed.'
                task=store_task(db,p,limit-1024,counter)
                for c in links:candidate_tasks[c['candidate_id']].append(task[0])
                topic_count+=1
        residual=set(unknown)|set(no_objects)
        for g in gaps:residual.update(g['record_keys'])
        # A targeted residual check keeps unclassified and cross-object uncertainty visible.
        residual_chunks=pack(db,index,[rev[k] for k in sorted(residual,key=order.get)],'supplement','未归类/别名/跨对象关系补查',limit,counter,max_records)
        if len(residual_chunks)>1:
            oversize.append({'group_id':'residual','record_count':len(residual),'chunks':len(residual_chunks),
                'reason':'未归类补查已分片，片间对象/别名关系尚未整体复核'})
        for n,chunk in enumerate(residual_chunks,1):
            p=packet(db,index,chunk,'supplement','未归类/别名/跨对象关系补查');p.update(part=n,parts=len(residual_chunks))
            store_task(db,p,limit-1024,counter);supp_count+=1
        put(db,'topic_index',{'group_count':len(grouped),'topic_tasks':topic_count,'supplement_tasks':supp_count,
            'pair_tasks':0,'object_extraction_unknown':sorted(unknown),'no_object_records':sorted(no_objects),
            'relation_gaps':gaps,'oversized_groups':oversize,
            'global_candidate_tasks':dict(candidate_tasks),
            'global_unscheduled_candidates':[c['candidate_id'] for c in global_index.get('candidates',[]) if c['candidate_id'] not in candidate_tasks],
            'global_retrieval_gaps':global_index.get('unreviewed',[]),
            'groups':[{'group_id':'G'+digest(list(k))[:16],'record_keys':list(k),'reasons':v} for k,v in grouped.items()],
            'limits':['Exact extracted names and symbol/ID/text groups are retrieval aids, not semantic recall guarantees.',
                      'Unknown extraction and oversized-group cross-chunk relations remain unresolved even after task completion.']})
    return status(db)


def status(db):
    config=get(db,'review_plan'); counts=defaultdict(Counter)
    for kind,state,count in db.execute('SELECT kind,state,count(*) FROM tasks GROUP BY kind,state'):
        counts[kind][state]=count
    t=get(db,'topic_index')
    return {'mode':config['mode'] if config else None,'tasks':{k:dict(v) for k,v in counts.items()},
            'budget':config['budget'] if config else None,
            'whole_budget_policy':config.get('whole_budget_policy') if config else None,
            'row_stats':config.get('row_stats') if config else None,
            'counter':config['counter'] if config else None,
            'topics_built':t is not None,'open_branch_gaps':len((config or {}).get('branch_splits',[])),'open_topic_gaps':len(t['oversized_groups'])+len(t['object_extraction_unknown'])+len(t['relation_gaps']) if t else 0,
            'notice':'任务提交验证声明与证据引用，不证明语义判断正确；历史清理由运行平台负责。'}


def review_summary(db):
    config=get(db,'review_plan')
    if not config or config['epoch']!=get(db,'epoch'): return None
    rows=list(db.execute("SELECT kind,state,result FROM tasks WHERE kind IN ('whole','branch','topic','supplement')"))
    kinds={r['kind'] for r in rows};t=get(db,'topic_index')
    tasks_done=bool(rows) and all(r['state']=='complete' for r in rows)
    unresolved=bool(config.get('branch_splits')) or bool(t and (t['oversized_groups'] or t['object_extraction_unknown'] or t['relation_gaps']))
    if config['mode']=='large' and t:
        unresolved=unresolved or bool(t.get('global_unscheduled_candidates') or t.get('global_retrieval_gaps'))
    stage_done=('whole' in kinds if config['mode']=='whole' else 'branch' in kinds and t is not None)
    return {'mode':config['mode'],**({'global_candidate_statistics':(get(db,'global_candidates') or {}).get('statistics')} if config['mode']=='large' else {}),'status':'complete_in_declared_scope' if tasks_done and stage_done and not unresolved else 'incomplete',
            'execution_complete':tasks_done and stage_done,'semantic_recall_verified':False,
            'scope':'Whole document including cross-branch checks' if config['mode']=='whole' else 'Branches plus indexed object topics and residual checks',
            'budget_profile':config['profile'],'measurement':config['measurement'],
            'branch_splits':config.get('branch_splits',[]),'topic_index':t,'limitations':[
                'Whole 未执行上下文预算预检；平台可能拒绝超限请求。' if config['mode']=='whole' else 'Large 使用配置预算分包。',
                '不保证所有语义关联均被检出；无规格不判断实际设计或 Corner 完整性。']}


def next_task(db,run,out,session,kind=None,current_input=None):
    config=require_plan(db);profile=config['profile']
    if current_input is not None:
        if current_input<0:raise ValueError('current-input-tokens must be nonnegative')
        if config['mode'] != 'whole':
            # Large only: preserve context headroom protection.
            if current_input+config['budget']+profile['output_reserve']+profile['supplement_reserve']+profile['safety_margin']>profile['context_limit']:
                return {'handoff_required':True,'reason':'Next packet would exceed request headroom; start a fresh context','resume_run':str(Path(run).resolve())}
    # Reserve a session allowance atomically, including concurrent connections.
    db.execute('BEGIN IMMEDIATE')
    try:
        counts=get(db,'review_sessions',{}) or {}
        if counts.get(session,0)>=profile['session_task_limit']:
            db.rollback()
            return {'handoff_required':True,'reason':'Session task allowance consumed; do not rename session without a real context switch',
                    'resume_run':str(Path(run).resolve()),'status':status(db)}
        counts[session]=counts.get(session,0)+1;put(db,'review_sessions',counts);db.commit()
    except Exception:
        db.rollback();raise
    def release_allowance():
        db.execute('BEGIN IMMEDIATE')
        try:
            counts=get(db,'review_sessions',{}) or {}
            counts[session]=max(0,counts.get(session,0)-1);put(db,'review_sessions',counts);db.commit()
        except Exception:
            db.rollback();raise
    e=None
    try:
        if kind is None:
            kind=next((k for k in KINDS if db.execute("SELECT 1 FROM tasks WHERE kind=? AND state!='complete'",(k,)).fetchone()), 'whole' if config['mode']=='whole' else 'branch')
        if kind not in KINDS:raise ValueError('Unsupported review task kind')
        e=claim_task(db,run,session,kind=kind)
        if not e.get('packet'):
            release_allowance()
            return {**e,'status':status(db)}
        write_json(out,e)
    except Exception:
        if e and e.get('receipt'):
            with db:db.execute("UPDATE tasks SET state='pending',claim=NULL,lease=NULL WHERE id=? AND claim=?",(e['receipt']['task_id'],e['receipt']['claim_token']))
        release_allowance();raise
    return {'task_file':str(Path(out).resolve()),'kind':e['packet']['kind'],'records':len(e['packet']['record_keys']),
            'task_id':e['receipt']['task_id'],'next':'Read only this task and review-worker.md; save receipt; submit without echoing full JSON'}


def reset(db):
    with db:
        rows=[dict(r) for r in db.execute("SELECT * FROM tasks WHERE kind IN ('whole','branch','topic','supplement')")]
        if any(r['kind'] in ('local','cross') for r in db.execute('SELECT kind FROM tasks')):
            raise ValueError('Legacy run: use a new run instead of resetting')
        db.execute('INSERT INTO history VALUES(?,?,?,?,?)',(get(db,'epoch'),None,None,js(rows),'explicit v0.5 reset; aliases '+js(aliases(db))))
        db.execute("DELETE FROM tasks WHERE kind IN ('whole','branch','topic','supplement')")
        for k in ('review_plan','review_aliases','review_sessions','topic_index','plan'):put(db,k,None)
    return {'archived_tasks':len(rows)}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run');s=p.add_subparsers(dest='cmd',required=True)
    q=s.add_parser('profile');q.add_argument('--out',required=True)
    q=s.add_parser('plan');q.add_argument('--profile',required=True);q.add_argument('--mode',choices=['auto','whole','large'],default='auto')
    q=s.add_parser('next');q.add_argument('--out',required=True);q.add_argument('--session',required=True);q.add_argument('--kind',choices=KINDS);q.add_argument('--current-input-tokens',type=int)
    q=s.add_parser('submit');q.add_argument('result')
    s.add_parser('topics');s.add_parser('status');s.add_parser('reset')
    q=s.add_parser('requeue');q.add_argument('task_id')
    q=s.add_parser('report');q.add_argument('--directory',required=True)
    q=s.add_parser('handoff');q.add_argument('--out',required=True)
    a=p.parse_args(argv)
    try:
        if a.cmd=='profile':write_json(a.out,PROFILE);result={'profile':a.out,'notice':'Edit overhead/history and counter for your actual runtime; example 204800 context is not auto-detected.'}
        else:
            if not a.run:raise ValueError('--run required')
            with connect(a.run) as db:
                if a.cmd not in ('status','report','handoff'):guard(db,a.run)
                if a.cmd=='plan':result=plan(db,read_json(a.profile),a.mode)
                elif a.cmd=='next':result=next_task(db,a.run,a.out,a.session,a.kind,a.current_input_tokens)
                elif a.cmd=='submit':require_plan(db);result=submit(db,a.run,read_json(a.result))
                elif a.cmd=='topics':result=topics(db)
                elif a.cmd=='status':result=status(db)
                elif a.cmd=='reset':result=reset(db)
                elif a.cmd=='requeue':require_plan(db);requeue(db,a.task_id);result={'requeued':a.task_id}
                elif a.cmd=='report':result=export_report(db,a.run,a.directory)
                elif a.cmd=='handoff':
                    write_json(a.out,{'run':str(Path(a.run).resolve()),'status':status(db),
                        'source_sha256':get(db,'source')['sha256'],'epoch':get(db,'epoch'),
                        'instructions':'在真实新上下文读取当前 SKILL.md 和 review-execution.md，核对源版本和 status；领取未完成任务。不要重新 prepare，不重做 complete 任务；running 等租约过期后重领。'})
                    result={'handoff_file':a.out}
        print(js(result));return 0
    except (ValueError,KeyError,TypeError,OSError,ImportError) as exc:
        print(js({'error':str(exc),'command':a.cmd}),file=sys.stderr);return 2


if __name__=='__main__':sys.exit(main())
