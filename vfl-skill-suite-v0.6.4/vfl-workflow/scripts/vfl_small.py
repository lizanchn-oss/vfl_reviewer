#!/usr/bin/env python3
"""Three-command small VFL review. Deterministic preparation; model judgments only."""
import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from vfl_data import connect, get, guard, inspect, normalize, import_corpus, write_json, cell, colnum
from vfl_excel import prepare, BASE, COLS
from vfl_jobs import claim_task, submit, export_report, rules_fingerprint, validate_result_body, evidence_diagnostics
from vfl_review import plan, PROFILE, require_plan, review_row_stats, WHOLE_ROW_LIMIT, pack_whole_record
from vfl_progress import begin as progress_begin, end as progress_end, measured as progress_measured, snapshot as progress_snapshot, _load as progress_load, record_model_preflight, enter_model_substage


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


class _JSONObjectPairs(list):
    """Marker used to preserve JSON object pairs until duplicate keys are checked."""


class DuplicateJSONKeyError(ValueError):
    def __init__(self, path, duplicates, parsed=None):
        self.path = str(path)
        self.duplicates = duplicates
        self.parsed = parsed
        summary = '; '.join(
            f"{item['json_path']} (occurrences {item['first_occurrence']} and {item['duplicate_occurrence']})"
            for item in duplicates[:8]
        )
        if len(duplicates) > 8:
            summary += f"; and {len(duplicates) - 8} more"
        super().__init__(f"Duplicate JSON object key(s) in {self.path}: {summary}")


def _parse_json_document(text, source='<json>'):
    """Parse JSON while retaining duplicate-key diagnostics.

    The returned Python value intentionally follows stdlib json.loads semantics
    (last occurrence wins) so inspect-answer can show effective values. Callers
    must reject a non-empty duplicate list before trusting or submitting it.
    """
    root = json.loads(text, object_pairs_hook=_JSONObjectPairs)
    duplicates = []

    def pointer(parent, key):
        escaped = str(key).replace('~', '~0').replace('/', '~1')
        return parent + '/' + escaped

    def materialize(node, path='$'):
        if isinstance(node, _JSONObjectPairs):
            result = {}
            seen = {}
            for index, (key, value) in enumerate(node, start=1):
                key_path = pointer(path, key)
                if key in seen:
                    duplicates.append({
                        'key': key, 'json_path': key_path,
                        'first_occurrence': seen[key], 'duplicate_occurrence': index,
                        'effective_value': 'last occurrence (stdlib json.loads behavior)',
                    })
                else:
                    seen[key] = index
                result[key] = materialize(value, key_path)
            return result
        if isinstance(node, list):
            return [materialize(value, f'{path}/{index}') for index, value in enumerate(node)]
        return node

    return materialize(root), duplicates


def _read_json_file(path, reject_duplicates=True):
    path = Path(path)
    parsed, duplicates = _parse_json_document(path.read_text(encoding='utf-8'), str(path))
    if reject_duplicates and duplicates:
        raise DuplicateJSONKeyError(path, duplicates, parsed)
    return parsed


def _answer_effective_summary(answer):
    if not isinstance(answer, dict):
        return {'top_level_type': type(answer).__name__, 'top_level_keys': []}
    findings = answer.get('findings')
    findings = findings if isinstance(findings, list) else []
    evidence_count = 0
    finding_summaries = []
    for index, finding in enumerate(findings):
        if not isinstance(finding, dict):
            continue
        evidence = finding.get('evidence')
        evidence_count += len(evidence) if isinstance(evidence, list) else 0
        finding_summaries.append({
            'finding_index': index, 'finding_key': finding.get('finding_key'),
            'type': finding.get('type'), 'status': finding.get('status'),
            'priority': finding.get('priority'),
            'record_keys_count': len(finding.get('record_keys', [])) if isinstance(finding.get('record_keys'), list) else None,
            'context_record_keys_count': len(finding.get('context_record_keys', [])) if isinstance(finding.get('context_record_keys'), list) else None,
            'evidence_count': len(evidence) if isinstance(evidence, list) else None,
        })
    reviewed_keys = answer.get('reviewed_record_keys')
    return {
        'top_level_type': 'object', 'top_level_keys': list(answer.keys()),
        'effective_top_level_values': {
            key: answer.get(key) for key in ('bundle_id', 'status', 'reviewed_all', 'checks', 'global_check') if key in answer
        },
        'reviewed_record_keys_count': len(reviewed_keys) if isinstance(reviewed_keys, list) else None,
        'findings_count': len(findings), 'evidence_count': evidence_count,
        'findings': finding_summaries,
    }


def _inspect_answer_file(answer_path):
    path = Path(answer_path)
    try:
        parsed, duplicates = _parse_json_document(path.read_text(encoding='utf-8'), str(path))
    except json.JSONDecodeError as exc:
        return {
            'parse_ok': False, 'path': str(path),
            'parse_error': {'message': exc.msg, 'line': exc.lineno, 'column': exc.colno, 'position': exc.pos},
            'duplicate_keys': [], 'effective_summary': None,
        }
    return {
        'parse_ok': True, 'path': str(path), 'duplicate_key_count': len(duplicates),
        'duplicate_keys': duplicates, 'effective_summary': _answer_effective_summary(parsed),
        'acceptance': 'REJECTED' if duplicates else 'No duplicate keys detected; full check-answer validation is still required',
    }


def inspect_answer(run, answer_path):
    """Read-only compact diagnosis of answer.json, including duplicate-key values."""
    _whole_packet_context(run)
    result = _inspect_answer_file(answer_path)
    inspected_name=Path(answer_path).name
    if inspected_name=='answer.json':
        result['next_action']=('answer.json是Python独占写入文件，不允许手工修复。若此文件出现JSON语法/重复键/顶层结构损坏，保留原RUN并新建RUN；不要直接编辑或从batch猜测重建。'
            if (not result.get('parse_ok') or result.get('duplicate_key_count') or result.get('effective_summary',{}).get('top_level_type')!='object')
            else 'answer.json结构正常；继续运行check-answer，摘要不替代完整预检。')
    else:
        result['next_action']=(
            'JSON语法错误：按parse_error.line/column修复当前batch输入文件，再调用apply-answer-batch。'
            if not result.get('parse_ok') else
            '存在重复键：按duplicate_keys的json_path修复当前batch输入，再调用apply-answer-batch；不要追加到answer.json。'
            if result.get('duplicate_key_count') else
            'batch输入顶层必须是JSON object；修复当前输入文件后重新apply-answer-batch。'
            if result.get('effective_summary',{}).get('top_level_type')!='object' else
            '无重复键：继续apply-answer-batch；此摘要不替代check-answer。')
    return result


def layout(db):
    """Structural scan, not a semantic review; G bodies are supplied later exactly once."""
    raw_catalog = inspect(db)
    catalog = {'sheets':[{'name':sh['name'],'state':sh.get('state'),'core_merges':[m for m in sh.get('merges',[])
                            if any(2<=colnum(p.rstrip('0123456789'))<=7 for p in m.split(':'))]}
                         for sh in raw_catalog.get('sheets',[])]}
    lines = ['# 布局核查材料：仅 A–G（H+ 全部排除，不需确认）',
             '此文件为可选详细核查材料；正常先读 layout-summary.txt。C/E单侧按用户标记保留，不需逐条推理。G双侧正文稍后提供。',
             '每行JSON为[工作表,行号,显示单元格,另存正文坐标]。隐藏/合并不代表移除。',
             '工作表与合并/隐藏信息：', compact(catalog)]
    draft = json.loads((Path(get(db,'small_run'))/'mapping.draft.json').read_text(encoding='utf-8'))
    headers = {(r['sheet'], int(n)) for r in draft['regions'] for n in r.get('row_overrides',{})}
    row_metadata=[]
    for row in db.execute('SELECT sheet,number,data FROM rows ORDER BY sheet,number'):
        attrs=json.loads(row['data'])
        if any(k in attrs for k in ('hidden','outlineLevel','collapsed')):
            row_metadata.append([row['sheet'],row['number'],attrs])
    lines += ['行隐藏/折叠元数据：', compact(row_metadata)]
    rows = {}
    for row in db.execute('SELECT sheet,row,col,data FROM cells WHERE relevant=1 AND col<=7 ORDER BY sheet,row,col'):
        rows.setdefault((row['sheet'],row['row']), []).append(json.loads(row['data']))
    for (sheet, number), cells in rows.items():
        bycol = {c['coordinate'].rstrip('0123456789'):c for c in cells}
        # Only defer ordinary paired G text inside a discovered region. All structural exceptions stay visible.
        paired = all(k in bycol and bycol[k].get('formula') is None and bycol[k].get('value') not in (None,'') for k in ('F','G'))
        inside = any(r['sheet']==sheet and r['start_row']<=number<=r['end_row'] for r in draft['regions'])
        shown={}; deferred=[]
        for c in cells:
            if c['coordinate']=='G'+str(number) and paired and inside and (sheet,number) not in headers:
                deferred.append(c['coordinate']);continue
            shown[c['coordinate']] = {'value':c['value'], 'formula':c['formula']} if c.get('formula') is not None else c['value']
        lines.append(compact([sheet,number,shown,deferred]))
    return '\n'.join(lines)+'\n'



def layout_summary(db, diagnosis=None):
    """Bounded evidence for standard layout. Full layout.txt remains available on demand."""
    from collections import Counter
    run=Path(get(db,'small_run'))
    draft=json.loads((run/'mapping.draft.json').read_text(encoding='utf-8'))
    header_rows={(x['sheet'],int(row)) for x in draft['regions'] for row in x.get('row_overrides',{})}
    stats=Counter(); anomalies=[]; samples=[]; note_refs=[]; g_only_refs=[]
    regions=draft['regions']
    rows={}
    for row in db.execute('SELECT sheet,row,col,data FROM cells WHERE relevant=1 AND col<=7 ORDER BY sheet,row,col'):
        c=json.loads(row['data']);rows.setdefault((row['sheet'],row['row']),{})[c['coordinate'].rstrip('0123456789')]=c
    for (sheet,number),cols in rows.items():
        region=next((v for v in regions if v['sheet']==sheet and v['start_row']<=number<=v['end_row']),None)
        if region is None:
            stats['outside_region_rows']+=1
            if len(anomalies)<20:anomalies.append([sheet,number,'outside_region',list(cols)[:10]])
            continue
        if (sheet,number) in header_rows:
            stats['header_rows']+=1
            if len(samples)<5:samples.append([sheet,number,{k:str(cols[k].get('value'))[:120] for k in 'BCDEFG' if k in cols}])
            continue
        def has(key):
            col=region['columns'][key];cell=cols.get(col)
            return cell is not None and (cell.get('value') not in (None,'') or cell.get('formula') is not None)
        b,d,f=has('l1_id'),has('l2_id'),has('tp_id')
        c,e,g=has('l1_text'),has('l2_text'),has('tp_text')
        if b:stats['l1_id_rows']+=1
        if d:stats['l2_id_rows']+=1
        if f:stats['tp_id_rows']+=1
        if f and not g:stats['tp_missing_description_rows']+=1
        if len(samples)<9 and (b or d or f):
            samples.append([sheet,number,{k:str(cols[k].get('value'))[:120] for k in ('B','C','D','E','F') if k in cols}])
        for key,flag,anchor in (('l1_text',c and not b,'C'),('l2_text',e and not d,'E')):
            if flag:
                stats['optional_user_note_cells']+=1
                if len(note_refs)<12:note_refs.append([sheet,anchor+str(number)])
        if g and not f:
            # This is a local author-supplied description, not a column-mapping failure.
            # Only summarize for the final user report; do not request Agent analysis.
            stats['g_only_pending_rows']+=1
            if len(g_only_refs)<20:
                g_only_refs.append([sheet,region['columns']['tp_text']+str(number),str(cols[region['columns']['tp_text']].get('value'))[:160]])
        if any(x.get('formula') is not None for key in region['columns'].values() if (x:=cols.get(key))):
            stats['structural_formula_rows']+=1
            if len(anomalies)<20:anomalies.append([sheet,number,'structural_formula',list(cols)])
    # A short merge list helps detect nonstandard structures without reading whole workbook.
    catalog=inspect(db)
    # Only B–G intersecting merges are relevant to structure. H+ merges never trigger review.
    if diagnosis is None:
        diagnosis=diagnose_core_layout(db,run)
    sheet_meta=[{'name':v['name'],'state':v.get('state'),
                 'blocking_core_merge_examples':[x['range'] for x in (diagnosis or {}).get('reject_reasons',[]) if x['code']=='core_merge_ambiguous' and x['sheet']==v['name']][:6],
                 'nonblocking_core_merge_examples':[x['range'] for x in (diagnosis or {}).get('nonblocking_merges',[]) if x['sheet']==v['name']][:6]}
                for v in catalog.get('sheets',[])]
    regions_view=[{'sheet':v['sheet'],'start_row':v['start_row'],'end_row':v['end_row'],
                   'columns':v['columns']} for v in regions]
    payload={'auto_core_layout_reject_reason_count':diagnosis['reject_reason_count'],
             'auto_core_layout_reject_reason_counts':diagnosis['reject_reason_counts'],
             'auto_core_layout_reject_reasons':diagnosis['reject_reasons'],
             'nonblocking_core_merge_examples':diagnosis['nonblocking_merges'][:12],
             'regions':regions_view,'statistics':dict(stats),'header_and_branch_samples':samples,
             'user_note_examples':note_refs,'g_only_pending_examples':g_only_refs,'high_risk_layout_exceptions':anomalies,
             'review_columns':'B–G only; A is structural context, H onward is excluded',
             'sheet_metadata':sheet_meta,
             'guidance':'When auto_core_layout_confirmed=false, inspect only auto_core_layout_reject_reasons and their coordinates; do NOT guess causes from source line counts, sheet_discovery candidate status, or draft confirmed=false. Confirm only B/C D/E F/G from coordinate-tagged evidence. H+ is excluded. C/E-only and G-only (F empty) are nonblocking author notes to show the user as P3 pending confirmation; never model-review these notes or re-check mapping because of them. If the core mapping matches the established template, stop immediately; only true B–G structural blockers warrant focused review.'}
    return '# 只核对 B–G；标准模板匹配后立即停止。H+ 不确认、不检查、不映射。\n'+compact(payload)+'\n'

def record_timing(run, event, started):
    p=Path(run)/'small.timing.json'
    data=json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}
    data[event]={'finished_at':time.time(),'program_seconds':time.perf_counter()-started}
    if event=='finish' and 'review' in data:
        data['material_to_finish_seconds']=data[event]['finished_at']-data['review']['finished_at']
    data['note']='材料到提交的间隔含模型、工具、排队及人工等待，不是纯模型推理耗时。'
    write_json(p,data)


def confirm_draft(run, basis, edits_path=None):
    if not basis or not basis.strip():raise ValueError('Provide actual layout evidence')
    m=json.loads((Path(run)/'mapping.draft.json').read_text(encoding='utf-8'))
    if not m['regions']:raise ValueError('No baseline regions; inspect and provide an explicit mapping')
    if edits_path:
        edits=json.loads(Path(edits_path).read_text(encoding='utf-8'))
        if set(edits)-{'regions','sheet_discovery'}:raise ValueError('Unsupported layout edit key')
        for index,patch in edits.get('regions',{}).items():
            if not str(index).isdigit() or int(index)>=len(m['regions']):raise ValueError('Invalid region index')
            if set(patch)-{'row_overrides','columns','start_row','end_row'}:raise ValueError('Only B–G structural mapping may be edited; field_columns and H+ are out of scope')
            r=m['regions'][int(index)]
            for k,v in patch.items():
                if k in ('row_overrides','columns'):r[k].update(v)
                else:r[k]=v
        m['sheet_discovery'].update(edits.get('sheet_discovery',{}))
    for region in m['regions']:
        if region.get('field_columns'):
            raise ValueError('H+ must not be mapped or confirmed; remove field_columns')
        if any(not 2<=colnum(v)<=7 for v in region['columns'].values()):
            raise ValueError('Core Review columns must stay within B–G; A is context-only and H+ is excluded')
    m['confirmed']=True;m['basis']=basis
    m['sheet_discovery']['status']='已找到'
    m['sheet_discovery']['confirmation_basis']=basis
    out=Path(run)/'mapping.confirmed.json';write_json(out,m);return out


def diagnose_core_layout(db, run):
    """Deterministic reasons for denying the B–G fast path.

    Only merges intersecting an identified region's core B–G columns matter.
    Single-row A-anchored headings with no B–G content are harmless; they
    must not force the model to re-check otherwise confirmed headers.
    """
    from vfl_data import position
    draft=json.loads((Path(run)/'mapping.draft.json').read_text(encoding='utf-8'))
    reasons=[]; nonblocking_merges=[]
    regions=draft.get('regions') or []
    if not regions:
        reasons.append({'code':'no_core_region','detail':'未发现可确认的 B–G VFL 区域；只需定向检查核心表头或区域边界'})
        return {'reject_reasons':reasons,'reject_reason_count':len(reasons),
                'reject_reason_counts':{'no_core_region':1},'nonblocking_merges':nonblocking_merges}
    sheet_info={s['name']:s for s in inspect(db)['sheets']}
    for region in regions:
        name=region['sheet'];start=region['start_row'];end=region['end_row']
        if name not in sheet_info:
            reasons.append({'code':'missing_sheet','sheet':name,'detail':'映射工作表不存在'})
            continue
        if region['columns']!=COLS or region.get('field_columns'):
            reasons.append({'code':'core_mapping_mismatch','sheet':name,'region':[start,end],
                            'detail':'B–G 列角色不是标准模板，或包含不允许的 H+ 字段映射'})
        for offset in (0,1):
            for i,col in enumerate('BCDEFG',start=1):
                expected=BASE[offset][i]
                entry=cell(db,name,col+str(start+offset))
                value=entry['value'] if entry else None
                if value!=expected:
                    reasons.append({'code':'header_mismatch','sheet':name,'coordinate':col+str(start+offset),
                                    'expected':expected,'actual':str(value)[:120] if value is not None else None,
                                    'actual_truncated':len(str(value))>120 if value is not None else False,
                                    'detail':'核心 B–G 表头与标准模板不一致；只核对该单元格'})
        for merged in sheet_info[name].get('merges',[]):
            a,b=merged.split(':',1) if ':' in merged else (merged,merged)
            r1,c1=position(a);r2,c2=position(b)
            left,right=min(c1,c2),max(c1,c2)
            top,bottom=min(r1,r2),max(r1,r2)
            # Never inspect H+ data or merges wholly outside an identified core region.
            if right<2 or left>7 or bottom<start or top>end:
                continue
            if left==right and left in (2,3,4,5) and top>=start+2 and bottom<=end:
                nonblocking_merges.append({'sheet':name,'range':merged,'kind':'vertical_parent_or_description'})
                continue
            # A4:E4 / A4:G4-style single-row headings are plain auxiliary A
            # when the row has NO core Feature/TP content, including F/G outside
            # the title's merged range. A header-row or multi-row merge is NOT
            # automatically harmless.
            if left==1 and top==bottom and start+2<=top<=end:
                core_data=db.execute('SELECT data FROM cells WHERE sheet=? AND row=? AND col BETWEEN 2 AND 7',
                                     (name,top))
                has_core_content=any(
                    (c.get('value') not in (None,'') or c.get('formula') is not None)
                    for item in core_data for c in [json.loads(item['data'])]
                )
                if not has_core_content:
                    nonblocking_merges.append({'sheet':name,'range':merged,'kind':'auxiliary_a_title'})
                    continue
            core_left=max(2,left);core_right=min(7,right)
            reasons.append({'code':'core_merge_ambiguous','sheet':name,'range':merged,
                            'core_intersection':f'{_excel_col(core_left)}{max(start,top)}:{_excel_col(core_right)}{min(end,bottom)}',
                            'detail':'合并可能跨越核心字段角色或改变 Feature/Testpoint 边界；仅检查该合并区域'})
        # Structural formulas in core data cannot be interpreted from cached text.
        for row in db.execute('SELECT row,col,data FROM cells WHERE sheet=? AND row BETWEEN ? AND ? AND col BETWEEN 2 AND 7 AND relevant=1',
                              (name,start+2,end)):
            data=json.loads(row['data'])
            if data.get('formula') is not None:
                reasons.append({'code':'core_formula','sheet':name,'coordinate':data['coordinate'],
                                'detail':'B–G 结构单元格含公式；只核对该坐标的真实角色'})
    # Bounded model-facing diagnostics: every kind and total remains visible,
    # while a malformed workbook cannot flood the model with thousands of cells.
    from collections import Counter
    counts=dict(Counter(item['code'] for item in reasons))
    total=len(reasons)
    return {'reject_reasons':reasons[:24],'reject_reason_count':total,
            'reject_reason_counts':counts,'nonblocking_merges':nonblocking_merges[:24]}


def _excel_col(n):
    """Column label for a core B–G numeric position (no H+ inspection)."""
    return chr(ord('A')+n-1)


def standard_core_layout(db, run, diagnosis=None):
    """Fast path. Return confirmed mapping path, or None with explicit blockers.

    The prior return contract (Path or None) is retained for existing callers.
    Use diagnose_core_layout for the machine-readable reject reasons.
    """
    if diagnosis is None:
        diagnosis=diagnose_core_layout(db,run)
    if diagnosis['reject_reasons']:
        return None
    return confirm_draft(run,'Python核对真实B–G两行表头及区域；无阻断性合并或结构公式；C/E/G单侧说明不阻断布局；H+完全不参与确认')


def start(source, run):
    started=time.perf_counter()
    with progress_measured(run,'excel'):
        result=prepare(source,run)
        with connect(run) as db:
            with db:
                from vfl_data import put
                put(db,'small_run',str(Path(run).resolve()))
            path=Path(run)/'layout.txt';path.write_text(layout(db),encoding='utf-8')
            diagnosis=diagnose_core_layout(db,run)
            summary_path=Path(run)/'layout-summary.txt';summary_path.write_text(layout_summary(db,diagnosis),encoding='utf-8')
    record_timing(run,'prepare',started)  # Backward-compatible legacy program metric.
    progress_begin(run,'layout','只确认 B–G 核心结构；H+ 不读取、不映射')
    with connect(run) as db:
        auto=standard_core_layout(db,run,diagnosis)
    if auto is not None:
        progress_end(run,'layout',True,'Python 自动确认标准 B–G 布局；无需模型再次核查')
    return {'layout':str(summary_path),'layout_full':str(path),'mapping':result['mapping_draft'],
            'auto_core_layout_confirmed':auto is not None,
            'auto_core_layout_reject_reasons':diagnosis['reject_reasons'],
            'auto_core_layout_reject_reason_count':diagnosis['reject_reason_count'],
            'auto_core_layout_reject_reason_counts':diagnosis['reject_reason_counts'],
            'auto_core_mapping':str(auto) if auto is not None else None,
            'progress_html':str(Path(run)/'progress.html'),
            'progress_json':str(Path(run)/'progress.json'),
            'next':'If true, review --auto-core-layout immediately. If false, use ONLY auto_core_layout_reject_reasons and their B–G source coordinates; do not guess hidden causes or inspect H+. Safe A-title merges and C/E/G-only notes never block.'}


# Column schema is stated once. Values remain lossless, including extended source references.
COLUMNS = ['record_key','role','parent_key','raw_id','text','source_refs','extra']

def whole_tp_duplicate_markers(records):
    """Unbounded deterministic TP-ID groups; exact source facts, never semantic verdicts."""
    from collections import defaultdict
    grouped=defaultdict(list)
    for record in records:
        if record.get('role')!='testpoint':
            continue
        raw_id=record.get('raw_id')
        if raw_id is None or not str(raw_id).strip():
            continue
        # Preserve the literal ID. Do not trim/case-fold distinct source values into one group.
        grouped[str(raw_id)].append(record)
    markers=[]
    for raw_id,members in grouped.items():
        if len(members)<2:
            continue
        texts=[r.get('text') if isinstance(r.get('text'),str) and r.get('text').strip() else None for r in members]
        if any(t is None for t in texts):
            same_text=None;text_status='incomplete'
        else:
            same_text=all(t==texts[0] for t in texts[1:])
            text_status='exact_same' if same_text else 'different'
        parents=[r.get('parent_key') for r in members]
        markers.append({
            'marker_key':f'TPID-{len(markers)+1:04d}',
            'raw_id':raw_id,
            'record_keys':[r['record_key'] for r in members],
            'member_count':len(members),
            'members':[{'record_key':r['record_key'],'parent_key':r.get('parent_key'),
                        'source_refs':r.get('source_refs',[]),
                        'text_present':bool(isinstance(r.get('text'),str) and r.get('text').strip())}
                       for r in members],
            'parent_keys':parents,
            'same_parent':len(set(parents))==1,
            'same_text_exact':same_text,
            'text_comparison_status':text_status,
            'comparison_rule':'Exact character-for-character equality of non-empty B–G text; no whitespace normalization or case folding. Null means at least one member has no non-empty description.'
        })
    return markers


def review_view(packet, extras):
    """Legacy full-packet renderer retained for compatibility tests; production build uses review_index_view."""
    markers=whole_tp_duplicate_markers(packet.get('records',[]))
    lines=['# Legacy Whole full-packet view (not used by the production index-first path)',
           '【核心目标】推理预算用于 GPU 验证业务判断，不用于重复解析、穷尽搜索或模拟 Python。全部已确认 B–G 记录仍须完成 Whole 语义审查。',
           '【4.1→4.3 结论复用】在一次 Review 内维护同一份语义发现清单。4.1 已形成的业务判断、4.2 已复核的候选结论必须直接复用；除非出现新证据，不得在4.3重新扫描并重新推导已排除的正常项。',
           '【4.2 候选复核】候选是优先线索，不是逐对穷举任务。不要打开完整 whole_candidates.json，不研究 hint 为什么入选/缺席，不重复生成全量对象索引。',
           '【单次裁决与锁定】对具体候选按“报告与否→证据→状态→优先级→归组”一次完成；内部标记REPORT/PENDING/IGNORE/ONE_LOOKUP，一次定向读取后必须落结论。没有实质新证据不得反复改判或重开；忽略项不写长篇排除理由。',
           '【证据与机械事实】完整索引预览可直接引用，不为quote单独show-record、不手数空格/字符；Python机械标记的ID/成员/父级/坐标/same_text直接信任，不回Excel逐组复核。H+绝对不读取/推理。',
           '【4.3 有界高风险补查】只核查有具体迹象的四类关系：①同 ID 跨父级/分组；②同对象或字段出现不同描述/取值；③父级 Feature scope 与 TP 主题明显错配；④复制、近似复制或历史遗留痕迹。只扩展到相关记录及必要父级，不重扫全部记录，不证明正常项。没有触发迹象的类别可记录“未发现触发线索”，无需穷尽搜索。候选未列出本身不构成风险触发，也不要求 partial。只有具体高风险关系已触发但未完成核查时才 partial。',
           '【4.3结束强制落盘】完成有界补查后，先生成 findings.draft.input.json（仅发现骨架，不含引文规划），调用 save-findings-draft。该命令保存 findings.draft.json 并自动关闭4.3、启动4.4。4.3不得继续规划全部引文、JSON细节或校验规则。',
           '【4.4职责】只对已落盘的发现逐项补充证据和最终字段；先调用 plan-evidence 一次性汇总全部 finding 的 record_keys/context_record_keys，跨 finding 去重，按 show_record_batches 批量读取尚未展开的长正文。完整短文本/raw_id 直接使用计划中的原文；context 仅在确有语义依赖时展开。新发现追加后重跑 plan-evidence，只读取新增或尚未读取的 key。',
           '【执行停止规则】只推理真实 B–G 业务关系。不要脑内重算 quote 子串/空格、ID 正则、type/priority 枚举或前端映射；不要 grep/read Python 脚本源码。确定性规则与字段由 Python 工具校验。',
           '【预检策略】第一份 answer.json 完成后立即调用 check-answer。禁止把“一次预检/finish 就通过”当作目标；首轮可以零错误，也可以存在错误，两者均正常，不以错误比例为目标。预检失败不代表 Review 失败；只按结构化错误局部修复，不删除真实涉事 record_keys。',
           '【计时】4.1 自动启动；真正开始候选复核、风险补查时分别上报4.2/4.3；save-findings-draft成功保存后由程序自动启动4.4；第一次check-answer自动启动4.5。',
           '下方仅 B–G 记录；H列起全部排除，不得据其类型、版本、状态或任何信息推理。extra仅为 B–G 的结构上下文。null=未知/未提供。',
           '同层级 Feature 重复 ID、TP 重复 ID 均由 Python 在 HTML 自动报告字面事实；模型不重报机械重复ID，只判断是否存在独立的语义重复或 ID 复用/冲突。',
           '配对 B/C、D/E、F/G 中任一侧空白，以及 Feature 下暂无已确认 TP，由 Python 在最终 HTML 的 P3 待用户确认中统一提示；不是模型语义判题。',
           'Feature 描述即使读起来像测试步骤，也不能仅凭语气重新分类。无需为格式缺口回读原 Excel或猜作者意图。',
           'record_field_defaults仅适用于未被record_fields_absent排除的字段。F为ID，text为描述；不能仅按ID/相似正文定论。',
           compact({'columns':COLUMNS,'record_field_defaults':packet.get('record_field_defaults',{}),
                    'primary_count':len(packet['record_keys'])})]
    seen=set()
    for group in ('records','context_records'):
        lines.append('# '+group)
        for r in packet[group]:
            if r['record_key'] in seen:continue
            seen.add(r['record_key'])
            extra={k:v for k,v in r.items() if k not in COLUMNS[:-1]}
            row=[r.get(k) for k in COLUMNS[:-1]]+[extra or None]
            lines.append(compact(row))
    lines+=['# Python机械标记：当前 Whole 包内全部已确认重复 Testpoint ID 组（无候选数量上限；字面事实，不是语义结论）',
            '每组包含全部成员 record_key、父级、来源坐标及描述逐字相等结果。成员完整 text 已在上方 records 中，不重复复制以节省上下文；需要精确原文时调用 show-record --record-key。same_text_exact=true 也不自动等于语义重复；false 也不自动等于 ID 冲突；结合父级和条件裁决。',
            compact({'schema':'whole-mechanical-markers/1','duplicate_testpoint_id_group_count':len(markers),'groups':markers}),
            '# B–G 未归入记录的结构疑点：原文与坐标；H+ 无任何输入',compact(extras),
            '# Python全局关联索引摘要（A精确/B近似/C对象/D逻辑反向）：只读候选引用，不替代完整评审；未列入项本身不触发穷尽式补查',compact(packet.get('review_hints',{}))]
    return '\n'.join(lines)+'\n'


# Index-first Whole transport: complete source records remain in the immutable
# SQLite task packet. Only a compact inventory/preview enters the initial prompt.
INDEX_COLUMNS = ['record_key','role','level','parent_key','raw_id','source_refs',
                 'text_preview','text_chars','text_truncated','is_primary','extra_preview','preview_segment_ids']
INDEX_PREVIEW_HEAD = 40
INDEX_PREVIEW_TAIL = 16
INDEX_PAGE_SIZE = 50
INDEX_PAGE_SIZE_MAX = 50
FINDINGS_SKELETON_REASON_MAX_CHARS = 64


def _index_preview(value):
    text=value if isinstance(value,str) else ''
    if len(text) <= INDEX_PREVIEW_HEAD + INDEX_PREVIEW_TAIL:
        return text, False
    omitted=len(text)-INDEX_PREVIEW_HEAD-INDEX_PREVIEW_TAIL
    return text[:INDEX_PREVIEW_HEAD] + f'…[省略{omitted}字符]…' + text[-INDEX_PREVIEW_TAIL:], True


def _index_source_refs(record):
    packed=pack_whole_record(record)
    return packed.get('source_refs',[])


def _whole_index_entries(packet):
    primary=packet.get('records',[]);context=packet.get('context_records',[])
    entries=[];seen=set()
    for is_primary, group in ((True,primary),(False,context)):
        for record in group:
            key=record['record_key']
            if key in seen:continue
            seen.add(key)
            preview,truncated=_index_preview(record.get('text'))
            extra={}
            for field in ('role_status','parent_status','lifecycle_status','conditions','record_fields_absent'):
                value=record.get(field)
                if value not in (None,{},[], 'confirmed','unknown'):
                    rendered=compact(value)
                    extra[field]=rendered if len(rendered)<=80 else rendered[:77]+'...'
            entries.append([
                key,record.get('role'),record.get('level'),record.get('parent_key'),
                record.get('raw_id'),_index_source_refs(record),preview,
                len(record.get('text') or ''),truncated,is_primary,extra or None,
                ({'head':f'{key}::head','tail':f'{key}::tail'} if truncated else {'full':f'{key}::full'})
            ])
    return entries


def _whole_index_meta(packet, page_size=INDEX_PAGE_SIZE):
    entries=_whole_index_entries(packet)
    total=len(entries)
    pages=(total+page_size-1)//page_size if total else 0
    return {'index_columns':INDEX_COLUMNS,'primary_record_count':len(packet.get('records',[])),
            'context_record_count':len(packet.get('context_records',[])),
            'index_entry_count':total,'page_size':page_size,'page_count':pages,
            'record_field_defaults':packet.get('record_field_defaults',{}),
            'preview_policy':{'head_chars':INDEX_PREVIEW_HEAD,'tail_chars':INDEX_PREVIEW_TAIL,
                              'full_text_in_initial_input':False,'short_text_may_fit_entirely_in_preview':True}}


def review_index_view(packet, extras):
    """Small execution manifest; the full index and optional hints are paged on demand."""
    markers=whole_tp_duplicate_markers(packet.get('records',[]))
    meta=_whole_index_meta(packet)
    candidate_stats=packet.get('review_hints',{}).get('index_statistics',{})
    lines=[
        '# Whole Review：索引优先 / 分页读取 / 按需展开（单个 Whole 任务，不拆分）',
        '【执行顺序】进入步骤4后，先读取 whole-review-efficiency.md，再读取本文件；之后调用 index-status，按页调用 index-page 扫描全部索引。不要直接一次性读取 record-index 全量文件，也不要因工具输出截断而重读 review.txt。',
        '【初始材料边界】本文件只是执行清单，不含完整索引、候选组、重复ID成员或完整正文。所有正式 B–G 记录都保存在当前 RUN 的不可变 Whole 数据包中；完整原文只通过 show-record 按需返回。H+ 不可检索、不进入索引。C/E/G-only作者备注及其他Python可确定的P3待确认项由Python在最终HTML中统一提示，不需要模型重新解释；这不等于跳过业务审查。',
        '【全局索引】index-status 返回记录数与页数；index-page --page N --page-size 50 返回一页紧凑索引。默认每页50条、最多50条；各页互不重叠。按页码顺序读取，每页只读一次，以保证索引覆盖日志准确。必须覆盖全部页。',
        '【检索】search-records/show-record仅允许4.2候选裁决阶段使用；4.4禁止search-records，show-record仅允许读取plan-evidence列出的primary/context keys。show-record默认只返回父级路径与父级短预览，不重复展开父级全文；确实需要父级正文时显式加--include-parent-text。4.1不得搜索或全文读取。',
        '【阶段隔离 v0.5.30】4.1只产出候选清单：只扫描索引并保存candidate-ledger；此阶段禁止search-records/show-record/hints/markers，不形成Finding/status/priority/evidence。save-candidate-ledger成功后Python自动进入4.2。4.2才读取hints/markers并完成全部候选REPORT/PENDING/IGNORE裁决，最后save-candidate-decisions一次锁定；Python自动进入4.3。4.3只提交record_identity，save-findings-draft由Python从锁定决策生成Finding骨架；Python自动进入4.4。4.4只做plan-evidence、计划内show-record和answer.batch最终成稿，禁止新增/重裁Finding。',
        '【覆盖】4.1对每条正式B–G索引记录做一次索引级风险筛选，只记候选信号；不写Finding/状态/优先级/引文。完整索引覆盖由save-candidate-ledger程序验证。',
        '【单次裁决】4.2对每个候选只裁决一次并LOCKED：REPORT/PENDING/IGNORE/ONE_LOOKUP中仅前三者是终态，ONE_LOOKUP仅是一次定向读取的内部动作，不是终态决策或CLI命令，不是CLI命令或answer.json字段。无新证据不得在 definite/suspected、P1/P2 间反复横跳；裁决后不回看；PENDING对应status=pending_review。',
        '【快速排除】覆盖集合包含关系（如测试 0、2 被测试 0、1、2 包含）、编号跳号、普通拼写/命名笔误（如noraml/normal、MANGER/MANAGER）、跨模块通用词碰撞（如saw/realtime/screen/TIB/latitude）、context/primary仅词面相似（如MULTI_screen与CMD ContextId）且无业务关联时，一次IGNORE。若有明确共享对象、跨模块依赖或互斥约束证据，才进入4.2裁决。C/E辅助编号不重建列；H+绝对不读取。',
        '【机械事实】marker返回的raw_id/record_keys/parent_keys/source_refs/same_parent/same_text_exact均为Python事实，直接信任；不回原Excel逐组核验。模型只判断独立语义风险。',
        '【证据引用】index-page返回preview_segment_ids（full/head/tail）；4.4 batch可用{record_key,segment_id}，Python自动解析原文。text_truncated=false的短文本直接使用，不为quote单独show-record；长文本先plan-evidence --index-preview-sufficient。不得手数字符/空格/换行或重算边界。',
        '【Schema】type为非空字符串，不做闭合枚举猜测；为报告一致性沿用duplicate/conflict/mismatch等既有类别名。status只用definite/suspected/pending_review，priority只用P1/P2/P3/null。title等可选字段按已给示例使用或省略，不逆向读校验器、不预演schema。',
        '【身份绑定】4.3只提交whole-findings-persist-input/1与record_identity；不再重复提交Finding字段。Python从candidate-decisions.json生成骨架，并逐项校验raw_id/role/parent_key/source_refs。身份错配时只修record_identity输入后重试；骨架保存后不可修复，必须保留原RUN并新建RUN。',
        '【4.4】先plan-evidence；只读取计划内正文。最终reason/evidence只在batch正式写一次，declaration同批提交；仅用apply-answer-batch写入。checkpoint-evidence仅历史兼容，标准路径使用apply-answer-batch。禁止直接编辑answer.json、预演终稿、搜索新记录或修改锁定Finding。随后check-answer。',
        '【答案Schema】顶层limitations必须是JSON字符串数组；没有限制写[]，一项写["未完成原因"]，多项写["原因1","原因2"]，绝不能写成单个字符串。status只用complete/partial/blocked。',
        '【计时】4.1自动开始；save-candidate-ledger成功自动进入4.2；save-candidate-decisions成功自动进入4.3；save-findings-draft成功自动进入4.4；首次check-answer自动进入4.5。不得手工跳阶段。',
        '【预检】第一版答案写好后立即 check-answer（apply-answer-batch后）；batch重复键/语法错误只修batch并重跑。需要诊断既有答案时只调用一次inspect-answer；仅证据错误才定向补读。',
        '【禁止】4.1不预演Finding/证据/终稿；4.2只裁决不写证据；4.3只身份绑定；4.4只证据和最终解释。阶段输出Schema由Python严格拒绝越权字段。禁止手算字符、模拟check-answer、预演正则、反复改reason；不要脑内重算引文/JSON/正则；不研究 hint 为什么入选/缺席，不为单字段修改创建RUN内临时脚本。',
        '# record_index manifest（索引内容通过 index-page 分页返回）',
        compact(meta),
        '# 辅助材料统计（正文不在此处）',
        compact({'duplicate_testpoint_id_group_count':len(markers),
                 'candidate_group_count':len(packet.get('review_hints',{}).get('candidates',[])) if isinstance(packet.get('review_hints'),dict) else None,
                 'structural_pending_count':len(extras),
                 'candidate_index_statistics':candidate_stats,
                 'commands':{'index_status':'index-status','index_page':'index-page --page N --page-size 50',
                             'candidate_ledger':'save-candidate-ledger --input candidate-ledger.input.json',
                             'candidate_decisions':'save-candidate-decisions --input candidate-decisions.input.json',
                             'findings_persist':'save-findings-draft --input findings.persist.input.json',
                             'checkpoint_evidence':'checkpoint-evidence (legacy compatibility; batch is standard)',
                             'candidate_hints':'show-review-hints','mechanical_markers':'show-mechanical-markers',
                             'structural_pending':'show-structural-pending','evidence_plan':'plan-evidence',
                             'answer_diagnosis':'inspect-answer'}})
    ]
    return '\n'.join(lines)+'\n'

def _retrieval_tokens(value):
    text=str(value or '').casefold()
    tokens=set(re.findall(r'[a-z0-9]+(?:[_./:-][a-z0-9]+)*',text))
    for run in re.findall(r'[\u3400-\u9fff]+',text):
        if len(run)<=6:tokens.add(run)
        if len(run)==1:tokens.add(run)
        for i in range(len(run)-1):tokens.add(run[i:i+2])
    return tokens


def _retrieval_preview(record):
    preview,truncated=_index_preview(record.get('text'))
    return {'record_key':record.get('record_key'),'role':record.get('role'),
            'level':record.get('level'),'raw_id':record.get('raw_id'),
            'parent_key':record.get('parent_key'),'source_refs':_index_source_refs(record),
            'text_preview':preview,'text_chars':len(record.get('text') or ''),
            'text_truncated':truncated}


def _log_retrieval_event(run, event):
    run=Path(run);path=run/'retrieval-events.jsonl'
    fd=os.open(str(path),os.O_APPEND|os.O_CREAT|os.O_WRONLY,0o666)
    try:os.write(fd,(compact(event)+'\n').encode('utf-8'))
    finally:os.close(fd)
    events=[]
    for line in path.read_text(encoding='utf-8').splitlines():
        try:events.append(json.loads(line))
        except json.JSONDecodeError:continue
    full_keys=set();full_chars=0;full_bytes=0;search_calls=0;search_results=0;show_calls=0;parent_text_calls=0
    index_status_calls=0;index_page_calls=0;index_entries=0;index_keys=set();index_pages=set();index_page_bytes=0;index_page_max_bytes=0
    hint_calls=0;hint_candidates=0;hint_same_text=0;marker_calls=0;marker_groups=0;structural_calls=0;structural_items=0
    evidence_plan_calls=0;evidence_plan_primary=0;evidence_plan_context=0;evidence_plan_reads=0;evidence_plan_batches=0
    evidence_plan_preview_sufficient=0
    for item in events:
        kind=item.get('kind')
        if kind=='show-record':
            show_calls+=1;full_keys.update(item.get('full_text_record_keys',item.get('record_keys',[])))
            full_chars+=int(item.get('full_text_chars',0));full_bytes+=int(item.get('full_text_utf8_bytes',0))
            if item.get('parent_text_included'):parent_text_calls+=1
        elif kind=='search-records':
            search_calls+=1;search_results+=int(item.get('result_count',0))
        elif kind=='index-status':
            index_status_calls+=1
        elif kind=='index-page':
            index_page_calls+=1;index_entries+=int(item.get('entry_count',0))
            index_keys.update(item.get('record_keys',[]));index_pages.add(int(item.get('page',0)))
            page_bytes=int(item.get('response_utf8_bytes',0));index_page_bytes+=page_bytes;index_page_max_bytes=max(index_page_max_bytes,page_bytes)
        elif kind=='show-review-hints':
            hint_calls+=1;hint_candidates+=int(item.get('candidate_count',0));hint_same_text+=int(item.get('same_text_group_count',0))
        elif kind=='show-mechanical-markers':marker_calls+=1;marker_groups+=int(item.get('returned_count',0))
        elif kind=='show-structural-pending':structural_calls+=1;structural_items+=int(item.get('returned_count',0))
        elif kind=='evidence-plan':
            evidence_plan_calls+=1;evidence_plan_primary=int(item.get('primary_unique_count',0))
            evidence_plan_context=int(item.get('context_unique_count',0))
            evidence_plan_reads=int(item.get('show_record_required_count',0))
            evidence_plan_batches=int(item.get('show_record_batch_count',0))
            evidence_plan_preview_sufficient=int(item.get('index_preview_sufficient_count',0))
    state=json.loads((run/'retrieval.metrics.json').read_text(encoding='utf-8')) if (run/'retrieval.metrics.json').exists() else {}
    total_index=state.get('index_record_count',0)
    state.update({'search_call_count':search_calls,'search_result_count':search_results,
                  'show_record_call_count':show_calls,'unique_full_text_record_count':len(full_keys),
                  'unique_full_text_record_keys':sorted(full_keys),
                  'full_text_chars_returned':full_chars,'full_text_utf8_bytes_returned':full_bytes,
                  'parent_text_included_call_count':parent_text_calls,'event_count':len(events),
                  'index_status_call_count':index_status_calls,'index_page_call_count':index_page_calls,
                  'index_entries_returned':index_entries,'index_page_utf8_bytes_returned':index_page_bytes,
                  'index_page_max_response_utf8_bytes':index_page_max_bytes,
                  'index_pages_seen':sorted(x for x in index_pages if x>0),
                  'index_record_keys_seen':sorted(index_keys),
                  'index_unique_records_seen':len(index_keys),
                  'index_coverage_ratio':round(len(index_keys)/total_index,4) if total_index else 0.0,
                  'show_review_hints_call_count':hint_calls,'review_hint_candidates_returned':hint_candidates,
                  'review_hint_same_text_groups_returned':hint_same_text,
                  'show_mechanical_markers_call_count':marker_calls,'mechanical_marker_groups_returned':marker_groups,
                  'show_structural_pending_call_count':structural_calls,'structural_pending_items_returned':structural_items,
                  'evidence_plan_call_count':evidence_plan_calls,
                  'evidence_plan_primary_unique_count':evidence_plan_primary,
                  'evidence_plan_context_unique_count':evidence_plan_context,
                  'evidence_plan_show_record_required_count':evidence_plan_reads,
                  'evidence_plan_show_record_batch_count':evidence_plan_batches,
                  'evidence_plan_index_preview_sufficient_count':evidence_plan_preview_sufficient})
    write_json(run/'retrieval.metrics.json',state)
    return state


def _retrieval_events(run):
    path=Path(run)/'retrieval-events.jsonl'
    if not path.exists():return []
    events=[]
    for line in path.read_text(encoding='utf-8').splitlines():
        try:events.append(json.loads(line))
        except json.JSONDecodeError:continue
    return events


def _validate_complete_index_scan(run, packet):
    """Require one ordered, non-overlapping pass over the complete Whole index."""
    events=_retrieval_events(run)
    statuses=[x for x in events if x.get('kind')=='index-status']
    if len(statuses)!=1:
        raise ValueError(f'4.1 cannot close: expected exactly one index-status call, observed {len(statuses)}')
    status=statuses[0]
    page_size=status.get('page_size')
    if type(page_size) is not int or not 1<=page_size<=INDEX_PAGE_SIZE_MAX:
        raise ValueError('4.1 index-status page_size is invalid; rerun the index scan in a fresh RUN')
    expected=_whole_index_meta(packet,page_size)
    if status.get('page_count')!=expected['page_count'] or status.get('index_entry_count')!=expected['index_entry_count']:
        raise ValueError('4.1 index-status metadata does not match the immutable Whole index')
    pages=[x for x in events if x.get('kind')=='index-page']
    expected_pages=list(range(1,expected['page_count']+1))
    actual_pages=[x.get('page') for x in pages]
    if actual_pages!=expected_pages:
        raise ValueError(f'4.1 index scan must read each page exactly once and in order; expected {expected_pages}, observed {actual_pages}')
    expected_keys=[row[0] for row in _whole_index_entries(packet)]
    observed_keys=[]
    for event in pages:
        if event.get('page_count')!=expected['page_count'] or event.get('page_size')!=page_size:
            raise ValueError('4.1 index-page metadata changed during the scan; start a fresh RUN')
        observed_keys.extend(event.get('record_keys',[]))
    if observed_keys!=expected_keys:
        raise ValueError('4.1 index-page keys do not exactly match the immutable Whole index; do not infer or repair coverage manually')
    return {'page_size':page_size,'page_count':expected['page_count'],
            'entry_count':expected['index_entry_count'],'primary_record_count':expected['primary_record_count'],
            'context_record_count':expected['context_record_count']}


def _require_phase(run, expected, action):
    actual=_active_model_substage(run)
    allowed=(expected,) if isinstance(expected,str) else tuple(expected)
    if actual not in allowed:
        raise ValueError(f'{action} is not available in phase {actual}; required phase: {"/".join(allowed)}')
    return actual


def _validate_candidate_entries(items, available, label):
    if not isinstance(items,list):raise ValueError(f'{label} must be an array')
    normalized=[];seen=set()
    allowed={'candidate_key','signal','record_keys','trigger'}
    signals={'possible_duplicate','possible_conflict','scope_mismatch','id_reuse',
             'historical_remnant','text_anomaly','structural_risk','other'}
    for i,item in enumerate(items):
        if not isinstance(item,dict) or set(item)!=allowed:
            raise ValueError(f'{label}[{i}] must contain exactly candidate_key, signal, record_keys and trigger; do not put Finding/status/priority/evidence fields in a candidate')
        key=item.get('candidate_key');signal=item.get('signal');keys=item.get('record_keys');trigger=item.get('trigger')
        if not isinstance(key,str) or not key.strip() or len(key)>64 or key in seen:
            raise ValueError(f'{label}[{i}] has an empty, overlong or duplicate candidate_key')
        if signal not in signals:
            raise ValueError(f'{label}[{i}].signal must be one of {sorted(signals)}')
        if not isinstance(keys,list) or not keys or any(not isinstance(k,str) or k not in available for k in keys):
            raise ValueError(f'{label}[{i}].record_keys must be a non-empty array of available record_key values')
        if len(keys)!=len(set(keys)):
            raise ValueError(f'{label}[{i}].record_keys contains duplicates')
        if not isinstance(trigger,str) or not trigger.strip() or len(trigger)>120:
            raise ValueError(f'{label}[{i}].trigger must be a concise non-empty signal (max 120 characters)')
        seen.add(key);normalized.append({'candidate_key':key,'signal':signal,'record_keys':list(keys),'trigger':trigger.strip()})
    return normalized


def save_candidate_ledger(run, input_path):
    """Persist the 4.1 discovery-only ledger and automatically enter 4.2."""
    run,meta,packet=_whole_packet_context(run)
    phase=_require_phase(run,'4.1','save-candidate-ledger')
    raw=_read_json_file(input_path)
    if not isinstance(raw,dict) or set(raw)!={'schema_version','candidates'} or raw.get('schema_version')!='whole-candidate-ledger-input/1':
        raise ValueError('Candidate ledger input must match whole-candidate-ledger-input/1 and contain only schema_version/candidates')
    available={r['record_key']:r for r in packet.get('records',[])+packet.get('context_records',[])}
    candidates=_validate_candidate_entries(raw.get('candidates'),available,'candidates')
    coverage=_validate_complete_index_scan(run,packet)
    path=run/'candidate-ledger.json'
    payload={'schema_version':'whole-candidate-ledger/1','bundle_id':meta['bundle_id'],
             'saved_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'index_coverage':coverage,
             'candidate_count':len(candidates),'candidates':candidates}
    if path.exists():
        old=_read_json_file(path)
        if old.get('bundle_id')==meta['bundle_id'] and old.get('candidates')==candidates:
            return {'saved':True,'idempotent':True,'candidate_count':len(candidates),
                    'phase_before':phase,'phase_after':_active_model_substage(run),
                    'next_action':'Candidate ledger is already locked; continue 4.2 without rewriting it.'}
        raise ValueError('Candidate ledger is immutable after first save; do not rewrite 4.1 discovery')
    write_json(path,payload)
    enter_model_substage(run,'4.2','Python 自动记录：4.1候选清单已保存，进入候选语义裁决',source='program_auto')
    return {'saved':True,'candidate_count':len(candidates),'index_coverage':coverage,
            'phase_before':phase,'phase_after':'4.2','phase_transition_source':'program_auto',
            'next_action':'4.2：读取候选提示/必要机械标记，对候选完成一次业务裁决。需要全文时只在本阶段定向 show-record。最后一次提交 save-candidate-decisions。'}


def save_candidate_decisions(run, input_path):
    """Lock all candidate dispositions and final short Finding decisions in 4.2."""
    run,meta,packet=_whole_packet_context(run)
    phase=_require_phase(run,'4.2','save-candidate-decisions')
    ledger_path=run/'candidate-ledger.json'
    if not ledger_path.exists():raise ValueError('candidate-ledger.json is missing; 4.1 must save the complete candidate ledger first')
    ledger=_read_json_file(ledger_path)
    if ledger.get('bundle_id')!=meta['bundle_id']:raise ValueError('Candidate ledger belongs to another Whole bundle')
    raw=_read_json_file(input_path)
    required={'schema_version','additional_candidates','decisions','findings'}
    if not isinstance(raw,dict) or set(raw)!=required or raw.get('schema_version')!='whole-candidate-decisions-input/1':
        raise ValueError('Candidate decisions input must match whole-candidate-decisions-input/1 and contain only schema_version/additional_candidates/decisions/findings')
    available={r['record_key']:r for r in packet.get('records',[])+packet.get('context_records',[])}
    initial=ledger.get('candidates',[])
    additions=_validate_candidate_entries(raw.get('additional_candidates'),available,'additional_candidates')
    candidate_keys=[x['candidate_key'] for x in initial]
    if set(candidate_keys)&{x['candidate_key'] for x in additions}:
        raise ValueError('additional_candidates repeats a candidate_key already present in candidate-ledger.json')
    candidates=initial+additions
    decisions=raw.get('decisions');findings=raw.get('findings')
    if not isinstance(decisions,list) or not isinstance(findings,list):
        raise ValueError('decisions and findings must be arrays')
    candidate_map={x['candidate_key']:x for x in candidates}
    decision_map={};finding_refs={}
    for i,item in enumerate(decisions):
        if not isinstance(item,dict):raise ValueError(f'decisions[{i}] must be an object')
        disposition=item.get('disposition');key=item.get('candidate_key')
        if disposition=='IGNORE':
            if set(item)!={'candidate_key','disposition'}:
                raise ValueError(f'decisions[{i}] IGNORE must contain only candidate_key/disposition; do not write exclusion essays')
        elif disposition in ('REPORT','PENDING'):
            if set(item)!={'candidate_key','disposition','finding_key'}:
                raise ValueError(f'decisions[{i}] REPORT/PENDING must contain only candidate_key/disposition/finding_key')
            finding_key=item.get('finding_key')
            if not isinstance(finding_key,str) or not finding_key.strip():
                raise ValueError(f'decisions[{i}] needs a finding_key')
            finding_refs.setdefault(finding_key,[]).append(key)
        else:raise ValueError(f'decisions[{i}].disposition must be REPORT, PENDING or IGNORE')
        if not isinstance(key,str) or key not in candidate_map:
            raise ValueError(f'decisions[{i}] references unknown candidate_key: {key}')
        if key in decision_map:raise ValueError(f'candidate {key} has more than one disposition; single adjudication only')
        decision_map[key]=dict(item)
    expected=set(candidate_map);observed=set(decision_map)
    if expected!=observed:
        missing=sorted(expected-observed);extra=sorted(observed-expected)
        raise ValueError(f'every candidate must receive exactly one terminal decision; missing={missing}, extra={extra}')
    finding_allowed={'finding_key','type','status','priority','record_keys','context_record_keys','reason'}
    normalized_findings=[];finding_map={}
    for i,item in enumerate(findings):
        if not isinstance(item,dict) or set(item)!=finding_allowed:
            raise ValueError(f'findings[{i}] must contain exactly {sorted(finding_allowed)}; evidence/full reason/conditions belong to 4.4')
        value=dict(item);key=value.get('finding_key')
        if not isinstance(key,str) or not key.strip() or key in finding_map:
            raise ValueError(f'findings[{i}] has an empty or duplicate finding_key')
        if not isinstance(value.get('type'),str) or not value['type'].strip():raise ValueError(f'findings[{i}].type must be non-empty')
        if value.get('status') not in ('definite','suspected','pending_review'):raise ValueError(f'findings[{i}].status is invalid')
        if value.get('priority') not in ('P1','P2','P3',None):raise ValueError(f'findings[{i}].priority is invalid')
        if not isinstance(value.get('reason'),str) or not value['reason'].strip() or len(value['reason'])>FINDINGS_SKELETON_REASON_MAX_CHARS:
            raise ValueError(f'findings[{i}].reason must be a short hypothesis of at most {FINDINGS_SKELETON_REASON_MAX_CHARS} characters')
        primary=value.get('record_keys');context=value.get('context_record_keys')
        if not isinstance(primary,list) or not primary or any(not isinstance(k,str) or k not in available for k in primary):
            raise ValueError(f'findings[{i}].record_keys must be a non-empty array of available record keys')
        if len(primary)!=len(set(primary)):raise ValueError(f'findings[{i}].record_keys contains duplicates')
        if not isinstance(context,list) or any(not isinstance(k,str) or k not in available for k in context):
            raise ValueError(f'findings[{i}].context_record_keys must be an array of available record keys')
        if len(context)!=len(set(context)) or set(context)&set(primary):raise ValueError(f'findings[{i}].context_record_keys must be unique and disjoint from record_keys')
        mapped= finding_refs.get(key,[])
        if not mapped:raise ValueError(f'Finding {key} is not referenced by any REPORT/PENDING candidate decision')
        linked_keys=set(k for candidate_key in mapped for k in candidate_map[candidate_key]['record_keys'])
        if not linked_keys.intersection(primary):
            raise ValueError(f'Finding {key} must include at least one record_key from its linked candidate(s)')
        linked_dispositions={decision_map[c]['disposition'] for c in mapped}
        if len(linked_dispositions)!=1:raise ValueError(f'Finding {key} cannot mix REPORT and PENDING candidate dispositions')
        expected_status='pending_review' if 'PENDING' in linked_dispositions else None
        if expected_status and value['status']!='pending_review':raise ValueError(f'Finding {key}: PENDING disposition requires status=pending_review')
        if not expected_status and value['status']=='pending_review':raise ValueError(f'Finding {key}: use PENDING disposition for status=pending_review')
        finding_map[key]=value;normalized_findings.append(value)
    if set(finding_refs)!=set(finding_map):
        raise ValueError(f'Finding references and findings array differ; missing={sorted(set(finding_refs)-set(finding_map))}, unreferenced={sorted(set(finding_map)-set(finding_refs))}')
    path=run/'candidate-decisions.json'
    payload={'schema_version':'whole-candidate-decisions/1','bundle_id':meta['bundle_id'],
             'candidate_ledger_sha256':hashlib.sha256(ledger_path.read_bytes()).hexdigest(),
             'saved_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'candidate_count':len(candidates),
             'candidates':candidates,'decisions':[decision_map[k] for k in candidate_map],
             'findings':normalized_findings}
    if path.exists():
        old=_read_json_file(path)
        if old.get('bundle_id')==meta['bundle_id'] and old.get('candidates')==candidates and old.get('decisions')==payload['decisions'] and old.get('findings')==normalized_findings:
            return {'saved':True,'idempotent':True,'candidate_count':len(candidates),
                    'finding_count':len(normalized_findings),'phase_before':phase,'phase_after':_active_model_substage(run),
                    'next_action':'Candidate decisions are already LOCKED; continue to 4.3 identity persistence.'}
        raise ValueError('Candidate decisions are LOCKED and immutable; no second adjudication without a new RUN')
    write_json(path,payload)
    enter_model_substage(run,'4.3','Python 自动记录：全部候选已单次裁决并锁定，进入身份绑定持久化',source='program_auto')
    return {'saved':True,'candidate_count':len(candidates),'finding_count':len(normalized_findings),
            'ignored_candidate_count':sum(1 for x in payload['decisions'] if x['disposition']=='IGNORE'),
            'phase_before':phase,'phase_after':'4.3','phase_transition_source':'program_auto',
            'next_action':'4.3 只提交 record_identity 身份映射；finding/type/status/priority/participants/reason 均由已锁定 candidate-decisions.json 自动生成。'}


def save_findings_draft(run, input_path):
    """Persist identity bindings only; Python materializes the locked Finding skeleton."""
    run,meta,packet=_whole_packet_context(run)
    phase=_require_phase(run,'4.3','save-findings-draft')
    decisions_path=run/'candidate-decisions.json'
    if not decisions_path.exists():raise ValueError('candidate-decisions.json is missing; 4.2 must lock all candidate decisions first')
    decisions=_read_json_file(decisions_path)
    ledger_path=run/'candidate-ledger.json'
    if (decisions.get('bundle_id')!=meta['bundle_id'] or decisions.get('schema_version')!='whole-candidate-decisions/1'
            or not ledger_path.exists() or hashlib.sha256(ledger_path.read_bytes()).hexdigest()!=decisions.get('candidate_ledger_sha256')):
        raise ValueError('Candidate decisions or their source candidate ledger are missing, stale or changed')
    raw=_read_json_file(input_path)
    if not isinstance(raw,dict) or set(raw)!={'schema_version','record_identity'} or raw.get('schema_version')!='whole-findings-persist-input/1':
        raise ValueError('4.3 persistence input must contain only schema_version=whole-findings-persist-input/1 and record_identity; do not rewrite Finding decisions')
    normalized=[]
    for item in decisions.get('findings',[]):
        value=dict(item);value['evidence']=[];value['context_record_keys']=list(value.get('context_record_keys',[]))
        normalized.append(value)
    available={r['record_key']:r for r in packet.get('records',[])+packet.get('context_records',[])}
    referenced=[]
    for value in normalized:
        referenced.extend(value['record_keys']);referenced.extend(value['context_record_keys'])
    identity_map=_validate_record_identity_map(raw.get('record_identity'),referenced,available)
    answer_path=run/'answer.json';answer=_read_json_file(answer_path)
    if answer.get('bundle_id')!=meta['bundle_id']:raise ValueError('answer.json bundle_id does not match this Whole run')
    if answer.get('findings') not in ([],None):raise ValueError('answer.json already contains findings; do not overwrite a persisted Finding skeleton')
    existing=run/'findings.draft.json'
    decisions_hash=hashlib.sha256(decisions_path.read_bytes()).hexdigest()
    draft={'schema_version':'whole-findings-draft/3','bundle_id':meta['bundle_id'],
           'candidate_decisions_sha256':decisions_hash,
           'saved_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'finding_count':len(normalized),
           'record_identity':identity_map,'findings':normalized}
    if existing.exists():
        old=_read_json_file(existing)
        if old.get('bundle_id')==meta['bundle_id'] and old.get('candidate_decisions_sha256')==decisions_hash and old.get('record_identity')==identity_map and old.get('findings')==normalized:
            return {'saved':True,'idempotent':True,'finding_count':len(normalized),'phase_before':phase,
                    'phase_after':_active_model_substage(run),'next_action':'Finding skeleton is already persisted; proceed to plan-evidence.'}
        raise ValueError('Finding skeleton is immutable after persistence; preserve this RUN and start a new RUN if identity bindings are wrong')
    answer['findings']=normalized
    write_json(existing,draft);write_json(answer_path,answer)
    enter_model_substage(run,'4.4','Python 自动记录：锁定 Finding 骨架已持久化，进入证据与最终答案',source='program_auto')
    return {'saved':True,'draft':str(existing),'answer':str(answer_path),'finding_count':len(normalized),
            'identity_binding_validated_count':len(identity_map),'phase_before':phase,'phase_after':'4.4',
            'phase_transition_source':'program_auto',
            'next_action':'4.4 只执行 plan-evidence、必要的计划内 show-record、一次正式 batch 成稿与 check-answer；不得新增或重新裁决 Finding。'}


def index_status(run, page_size=INDEX_PAGE_SIZE):
    """Return bounded metadata for paginated index reading; never returns all entries."""
    run,meta,packet=_whole_packet_context(run)
    _require_phase(run,'4.1','index-status')
    if type(page_size) is not int or not 1<=page_size<=INDEX_PAGE_SIZE_MAX:
        raise ValueError(f'page_size must be 1..{INDEX_PAGE_SIZE_MAX}')
    prior=[x for x in _retrieval_events(run) if x.get('kind')=='index-status']
    if prior:raise ValueError('index-status is a one-time 4.1 operation; reuse its returned page_count')
    info=_whole_index_meta(packet,page_size)
    result={'bundle_id':meta['bundle_id'],'mode':'paginated_record_index',**info,
            'next_action':f"Read index-page --page 1 through --page {info['page_count']} (page_size={page_size}); each page is compact and non-overlapping."}
    _log_retrieval_event(run,{'kind':'index-status','at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'index_entry_count':info['index_entry_count'],'page_count':info['page_count'],'page_size':page_size})
    return result


def index_page(run, page, page_size=INDEX_PAGE_SIZE):
    """Return exactly one compact, non-overlapping record-index page."""
    run,meta,packet=_whole_packet_context(run)
    _require_phase(run,'4.1','index-page')
    if type(page) is not int or page<1:
        raise ValueError('page is 1-based and must be >=1')
    if type(page_size) is not int or not 1<=page_size<=INDEX_PAGE_SIZE_MAX:
        raise ValueError(f'page_size must be 1..{INDEX_PAGE_SIZE_MAX}')
    entries=_whole_index_entries(packet);total=len(entries)
    page_count=(total+page_size-1)//page_size if total else 0
    if page>page_count:
        raise ValueError(f'page {page} is out of range; valid pages are 1..{page_count}')
    prior=[x for x in _retrieval_events(run) if x.get('kind')=='index-page' and x.get('page')==page]
    if prior:raise ValueError(f'index-page {page} was already read; do not repeat the page')
    start=(page-1)*page_size;selected=entries[start:start+page_size]
    keys=[row[0] for row in selected]
    result={'bundle_id':meta['bundle_id'],'page':page,'page_count':page_count,
            'page_size':page_size,'start_index':start,'end_index':start+len(selected),
            'entry_count':len(selected),'record_keys':keys,'entries':selected,
            'has_next':page<page_count,'next_page':page+1 if page<page_count else None,
            'columns':INDEX_COLUMNS}
    _log_retrieval_event(run,{'kind':'index-page','at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'page':page,'page_count':page_count,'page_size':page_size,
        'entry_count':len(selected),'record_keys':keys,
        'response_utf8_bytes':len(compact(result).encode('utf-8'))})
    return result


def show_review_hints(run):
    run,meta,packet=_whole_packet_context(run)
    _require_phase(run,'4.2','show-review-hints')
    if not (Path(run)/'candidate-ledger.json').exists():raise ValueError('4.2 requires candidate-ledger.json from 4.1')
    if any(x.get('kind')=='show-review-hints' for x in _retrieval_events(run)):
        raise ValueError('show-review-hints is a one-time 4.2 operation; reuse the first result')
    hints=packet.get('review_hints',{})
    result={'bundle_id':meta['bundle_id'],'hints':hints,
            'note':'Bounded A/B/C/D candidate clues only; not semantic conclusions and not a complete relationship inventory.'}
    _log_retrieval_event(run,{'kind':'show-review-hints','at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'candidate_count':len(hints.get('candidates',[])) if isinstance(hints,dict) else 0,
        'same_text_group_count':len(hints.get('same_text_groups',[])) if isinstance(hints,dict) else 0})
    return result


def show_mechanical_markers(run, limit=20, offset=0):
    run,meta,packet=_whole_packet_context(run)
    _require_phase(run,'4.2','show-mechanical-markers')
    if not (Path(run)/'candidate-ledger.json').exists():raise ValueError('4.2 requires candidate-ledger.json from 4.1')
    if type(limit) is not int or not 1<=limit<=50 or type(offset) is not int or offset<0:
        raise ValueError('limit must be 1..50 and offset must be nonnegative')
    if any(x.get('kind')=='show-mechanical-markers' and x.get('offset')==offset for x in _retrieval_events(run)):
        raise ValueError(f'show-mechanical-markers offset {offset} was already read; do not re-confirm it')
    groups=whole_tp_duplicate_markers(packet.get('records',[]));selected=groups[offset:offset+limit]
    result={'bundle_id':meta['bundle_id'],'group_count':len(groups),'offset':offset,
            'limit':limit,'returned_count':len(selected),'groups':selected,
            'has_more':offset+len(selected)<len(groups)}
    _log_retrieval_event(run,{'kind':'show-mechanical-markers','at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'offset':offset,'limit':limit,'returned_count':len(selected)})
    return result


def show_structural_pending(run, limit=40, offset=0):
    run,meta,packet=_whole_packet_context(run)
    _require_phase(run,'4.2','show-structural-pending')
    if not (Path(run)/'candidate-ledger.json').exists():raise ValueError('4.2 requires candidate-ledger.json from 4.1')
    if type(limit) is not int or not 1<=limit<=50 or type(offset) is not int or offset<0:
        raise ValueError('limit must be 1..50 and offset must be nonnegative')
    if any(x.get('kind')=='show-structural-pending' and x.get('offset')==offset for x in _retrieval_events(run)):
        raise ValueError(f'show-structural-pending offset {offset} was already read; do not repeat it')
    path=Path(run)/'structural-pending.json'
    payload=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'items':[]}
    items=payload.get('items',[]);selected=items[offset:offset+limit]
    result={'bundle_id':meta['bundle_id'],'total_count':len(items),'offset':offset,
            'limit':limit,'returned_count':len(selected),'items':selected,
            'has_more':offset+len(selected)<len(items)}
    _log_retrieval_event(run,{'kind':'show-structural-pending','at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'offset':offset,'limit':limit,'returned_count':len(selected)})
    return result

def search_records(run, query=None, related_to=None, role=None, parent_key=None, limit=20, offset=0):
    """Model-driven local retrieval over the immutable Whole packet; returns previews, not full text."""
    run,meta,packet=_whole_packet_context(run)
    _require_phase(run,'4.2','search-records')
    if not (Path(run)/'candidate-ledger.json').exists():raise ValueError('4.2 requires candidate-ledger.json from 4.1')
    if type(limit) is not int or not 1<=limit<=50 or type(offset) is not int or offset<0:
        raise ValueError('limit must be 1..50 and offset must be nonnegative')
    if role not in (None,'feature','testpoint'):
        raise ValueError('role must be feature or testpoint')
    if not query and not related_to and not role and not parent_key:
        raise ValueError('Provide --query, --related-to, --role, or --parent-key')
    primary=packet.get('records',[]);context=packet.get('context_records',[])
    available={r['record_key']:r for r in primary+context}
    for key in related_to or []:
        if key not in available:raise ValueError('Unknown related_to record_key: '+key)
    if parent_key and parent_key not in available:
        raise ValueError('Unknown parent_key: '+parent_key)
    candidate_links={}
    if related_to:
        index_path=Path(run)/'whole_candidates.json'
        if index_path.exists():
            full_index=json.loads(index_path.read_text(encoding='utf-8'))
            for candidate in full_index.get('candidates',[]):
                members=candidate.get('record_keys',[])
                matched=set(members)&set(related_to)
                if not matched:continue
                for member in members:
                    if member in matched:continue
                    item=candidate_links.setdefault(member,{'related_to':set(),'candidate_ids':set(),'paths':set()})
                    item['related_to'].update(matched);item['candidate_ids'].add(candidate.get('candidate_id'))
                    item['paths'].update(candidate.get('paths',{}).keys())
    qtext=str(query or '').strip().casefold();qterms=_retrieval_tokens(qtext)
    signature={'query':query,'related_to':related_to or [],'role':role,'parent_key':parent_key,'limit':limit,'offset':offset}
    if any(x.get('kind')=='search-records' and all(x.get(k)==v for k,v in signature.items()) for x in _retrieval_events(run)):
        raise ValueError('This exact search-records query/page was already executed; reuse its result instead of repeating it')
    scored=[]
    for order,record in enumerate(primary+context):
        key=record.get('record_key')
        if role and record.get('role')!=role:continue
        if parent_key and record.get('parent_key')!=parent_key:continue
        link=candidate_links.get(key)
        if related_to and not link:continue
        matched_fields=[];score=0.0;matched_terms=[]
        if qtext:
            rid=str(record.get('raw_id') or '').casefold();body=str(record.get('text') or '').casefold()
            conditions_blob=compact(record.get('conditions') or {}).casefold()
            parent_text=[];p=record.get('parent_key');seen=set()
            while p and p not in seen and p in available:
                seen.add(p);pr=available[p];parent_text.extend([str(pr.get('raw_id') or ''),str(pr.get('text') or '')]);p=pr.get('parent_key')
            parent_blob=' '.join(parent_text).casefold()
            if qtext in rid:score+=40;matched_fields.append('raw_id_phrase')
            if qtext in body:score+=24;matched_fields.append('text_phrase')
            if qtext in conditions_blob:score+=18;matched_fields.append('conditions_phrase')
            if qtext in parent_blob:score+=8;matched_fields.append('parent_phrase')
            rid_terms=_retrieval_tokens(rid);body_terms=_retrieval_tokens(body);condition_terms=_retrieval_tokens(conditions_blob);parent_terms=_retrieval_tokens(parent_blob)
            for term in qterms:
                if term in rid_terms:score+=8;matched_terms.append(term);matched_fields.append('raw_id')
                elif term in body_terms:score+=4;matched_terms.append(term);matched_fields.append('text')
                elif term in condition_terms:score+=3.5;matched_terms.append(term);matched_fields.append('conditions')
                elif term in parent_terms:score+=1.5;matched_terms.append(term);matched_fields.append('parent')
            if not score:continue
        if related_to:
            score+=10+len(link['paths'])*2
            matched_fields.append('candidate_relation')
        if not qtext and not related_to and (role or parent_key):score=1
        scored.append((score,order,record,matched_fields,matched_terms,link))
    scored.sort(key=lambda x:(-x[0],x[1]))
    total=len(scored);selected=scored[offset:offset+limit];results=[]
    for score,order,record,fields,terms,link in selected:
        item=_retrieval_preview(record);item.update(score=round(score,3),matched_fields=sorted(set(fields)),matched_terms=sorted(set(terms)))
        if link:item['candidate_links']={'related_to':sorted(link['related_to']),
            'candidate_ids':sorted(x for x in link['candidate_ids'] if x), 'paths':sorted(link['paths'])}
        results.append(item)
    result={'bundle_id':meta['bundle_id'],'mode':'local_lexical_and_candidate_retrieval',
            'query':query,'related_to':related_to or [],'role_filter':role,'parent_key_filter':parent_key,
            'total_hits':total,'offset':offset,'limit':limit,'returned_count':len(results),'results':results,
            'note':'Search returns compact previews only. It is lexical/ID/parent/A-B-C-D candidate retrieval, not embedding-based semantic search. Zero hits do not prove no relationship; try synonyms, Chinese/English variants, opposite actions, or inspect the global index. Use show-record for exact full B–G source text.'}
    _log_retrieval_event(run,{'kind':'search-records','at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'query':query,'related_to':related_to or [],'role':role,'parent_key':parent_key,
        'record_keys':[x['record_key'] for x in results],'result_count':len(results)})
    return result


def layout_retry(run, reason):
    # Preserve the failed Agent attempt; the re-check starts a fresh attempt.
    try:
        stage=next(x for x in progress_load(run)['stages'] if x['id']=='layout')
        if stage['status']=='running':
            progress_end(run,'layout',False,str(reason))
            progress_begin(run,'layout','修正布局映射后重试')
    except (ValueError,OSError,KeyError):
        pass  # Preserve the original mapping error without fabricating progress.


def build(run, mapping_path):
    run=Path(run)
    # The Agent stage ends only after it has supplied an explicitly confirmed mapping.
    try:
        mapping=json.loads(Path(mapping_path).read_text(encoding='utf-8'))
        if not mapping.get('confirmed') or not mapping.get('basis'):
            raise ValueError('Layout mapping is not confirmed with evidence')
    except (ValueError, OSError, KeyError) as exc:
        layout_retry(run,exc)
        raise
    state=next(x for x in progress_load(run)['stages'] if x['id']=='layout')['status']
    if state=='failed':progress_begin(run,'layout','重试布局确认')
    if state=='running':progress_end(run,'layout',True,'已提交确认的布局映射')
    started=time.perf_counter()
    with progress_measured(run,'materials'):
        result=_build_impl(run,mapping_path)
    record_timing(run,'review',started)  # Legacy compatibility.
    if result['route']=='whole':
        progress_begin(run,'model','Agent 正在读取全局索引并按需检索 B–G 原文，进行 Whole 语义评审')
    result['progress_html']=str(run/'progress.html')
    result['progress_json']=str(run/'progress.json')
    return result


def _build_impl(run, mapping_path):
    run=Path(run)
    with connect(run) as db:
        guard(db,run)
        if get(db,'batch_plan'):raise ValueError('0.6 batch run: use vfl_batch.py status')
        if get(db,'review_plan'):
            raise ValueError('Review already prepared; reuse review.txt/answer.json. Do not rebuild or discard results.')
        mapping=json.loads(Path(mapping_path).read_text(encoding='utf-8'))
        corpus=normalize(db,mapping)
        corpus['sheet_discovery']=mapping.get('sheet_discovery',get(db,'sheet_discovery'))
        import_corpus(db,corpus);write_json(run/'corpus.json',corpus)
        stats=review_row_stats(db,{r['record_key']:r for r in corpus['records']})
        if stats['source_content_rows']>WHOLE_ROW_LIMIT:
            return {'route':'large','row_stats':stats,'next':'Already parsed; use vfl_review.py plan. Do not prepare/parse again.'}
        plan(db,PROFILE,'whole')
        task=db.execute("SELECT id,packet,packet_hash FROM tasks WHERE kind='whole'").fetchone()
        packet=json.loads(task['packet'])
        extras=[]
        # Only true B–G structural unknowns are sent to the model. C/E/G-only
        # author notes have been classified as auxiliary and remain in the HTML.
        # A and H+ remain in the immutable source and HTML original grid.
        for c in db.execute('SELECT c.data,a.category,a.reason FROM cells c LEFT JOIN audit a ON c.key=a.cell_key WHERE c.relevant=1 AND c.col BETWEEN 2 AND 7 AND (a.category IS NULL OR a.category=\'unknown\') ORDER BY c.sheet,c.row,c.col'):
            raw=json.loads(c['data'])
            extras.append([raw['sheet'],raw['coordinate'],raw['value'],raw.get('formula'),c['category'] or 'unaudited',c['reason']])
        content=review_index_view(packet,extras)
        # Review manifest and bundle identity use the exact same UTF-8 + LF bytes.
        # Index pages, candidate hints, mechanical markers and structural pending
        # items are fetched through bounded commands, not copied into review.txt.
        review_bytes=content.encode('utf-8')
        (run/'review.txt').write_bytes(review_bytes)
        bundle=hashlib.sha256(review_bytes).hexdigest()
        meta={'task_id':task['id'],'packet_sha256':task['packet_hash'],'bundle_id':bundle,
              'rules_fingerprint':rules_fingerprint(),'source_sha256':get(db,'source')['sha256'],
              'review_schema_version':'whole-index-manifest/2'}
        write_json(run/'small.meta.json',meta)
        answer={'bundle_id':bundle,'status':'blocked','reviewed_all':False,'reviewed_record_keys':[],
                'checks':{'duplicate':'not_run','conflict':'not_run','historical_remnant':'not_run'},
                'global_check':'not_run','scope_notes':'','conclusion':'','limitations':['尚未执行模型评审'],'findings':[]}
        write_json(run/'answer.json',answer)
        write_json(run/'structural-pending.json',{'bundle_id':bundle,'items':extras,'item_count':len(extras)})
        index_entries=_whole_index_entries(packet)
        index_page_count=(len(index_entries)+INDEX_PAGE_SIZE-1)//INDEX_PAGE_SIZE if index_entries else 0
        source_text_chars=sum(len(r.get('text') or '') for r in packet.get('records',[])+packet.get('context_records',[]))
        preview_chars=sum(len(row[6] or '') for row in index_entries)
        metrics={'whole_records':len(packet['record_keys']),'review_input_utf8_bytes':len(review_bytes),
                 'review_input_mode':'index_manifest_plus_paginated_index',
                 'review_index_entry_count':len(index_entries),'review_index_page_size':INDEX_PAGE_SIZE,
                 'review_index_page_count':index_page_count,
                 'index_preview_head_chars':INDEX_PREVIEW_HEAD,'index_preview_tail_chars':INDEX_PREVIEW_TAIL,
                 'source_text_chars_total':source_text_chars,
                 'index_preview_chars_total':preview_chars,
                 'full_record_bodies_in_initial_input':False,'short_text_may_fit_entirely_in_preview':True,
                 'candidate_hints_in_initial_input':False,'mechanical_markers_in_initial_input':False,
                 'v053_packet_utf8_bytes':len(json.dumps(packet,ensure_ascii=False,indent=2).encode('utf-8')),
                 'v053_compact_packet_utf8_bytes':len(compact(packet).encode('utf-8')),
                 'layout_utf8_bytes':(run/'layout.txt').stat().st_size if (run/'layout.txt').exists() else None,
                 'layout_summary_utf8_bytes':(run/'layout-summary.txt').stat().st_size if (run/'layout-summary.txt').exists() else None,
                 'whole_candidate_statistics':packet.get('review_hints',{}).get('index_statistics',{}),
                 'whole_candidate_display_count':packet.get('review_hints',{}).get('shown',0),
                 'extra_unclassified_cells':len(extras),'row_stats':stats,
                 'note':'review.txt仅是小型执行清单；record_index通过index-page分页返回，候选/机械标记/结构疑点按阶段调用。UTF-8字节不是token数。'}
        write_json(run/'small.metrics.json',metrics)
        write_json(run/'retrieval.metrics.json',{'schema_version':'whole-retrieval-metrics/2',
            'bundle_id':bundle,'index_record_count':len(index_entries),'index_page_size':INDEX_PAGE_SIZE,
            'index_page_count':index_page_count,'index_status_call_count':0,'index_page_call_count':0,
            'index_entries_returned':0,'index_pages_seen':[],'index_record_keys_seen':[],
            'index_unique_records_seen':0,'index_coverage_ratio':0.0,
            'index_page_utf8_bytes_returned':0,'index_page_max_response_utf8_bytes':0,
            'search_call_count':0,'search_result_count':0,'show_record_call_count':0,
            'unique_full_text_record_count':0,'unique_full_text_record_keys':[],
            'full_text_chars_returned':0,'full_text_utf8_bytes_returned':0,
            'parent_text_included_call_count':0,'show_review_hints_call_count':0,
            'review_hint_candidates_returned':0,'review_hint_same_text_groups_returned':0,
            'show_mechanical_markers_call_count':0,'mechanical_marker_groups_returned':0,
            'show_structural_pending_call_count':0,'structural_pending_items_returned':0,'event_count':0})
        write_json(run/'answer-edit.metrics.json',{'schema_version':'whole-answer-edit-metrics/1',
            'batch_count':0,'updated_finding_count':0,'evidence_count_submitted':0,'automatic_checkpoint_count':0})
        (run/'retrieval-events.jsonl').write_bytes(b'')
        (run/'answer-edit-events.jsonl').write_bytes(b'')
    return {'route':'whole','read':str(run/'review.txt'),'edit':str(run/'answer.json'),
            'retrieval_metrics':str(run/'retrieval.metrics.json'),'metrics':metrics,
            'index_status_command':f'python "WF/scripts/vfl_small.py" --run "{run}" index-status',
            'next':'First read whole-review-efficiency.md, then this short review.txt manifest. In 4.1 run index-status and every index-page once, then save-candidate-ledger. Python auto-enters 4.2; only there use hints/markers/search-records/show-record and save-candidate-decisions. Python auto-enters 4.3; submit only record_identity to save-findings-draft. Python auto-enters 4.4 for evidence and final batch.'}



def _whole_packet_context(run):
    run=Path(run)
    with connect(run) as db:
        guard(db,run);require_plan(db)
        meta=json.loads((run/'small.meta.json').read_text(encoding='utf-8'))
        task=db.execute('SELECT packet,packet_hash,state FROM tasks WHERE id=?',(meta['task_id'],)).fetchone()
        if not task or task['packet_hash']!=meta['packet_sha256'] or task['state']=='complete':
            raise ValueError('Current Whole task is missing, stale, or already complete')
        if rules_fingerprint()!=meta['rules_fingerprint']:
            raise ValueError('Rules changed; preserve this run and start a new run with current rules')
        packet=json.loads(task['packet'])
    if packet.get('kind')!='whole':raise ValueError('This command is only for Whole review runs')
    return run,meta,packet


def _active_model_substage(run):
    state=progress_load(run)
    model=next(x for x in state['stages'] if x['id']=='model')
    if model['status']!='running' or not model.get('attempts'):
        raise ValueError('Whole model stage is not running')
    segments=model['attempts'][-1].get('substages',[])
    if not segments or segments[-1].get('ended_epoch') is not None:
        raise ValueError('No active Whole model substage')
    return segments[-1]['phase']


def show_records(run, record_keys, include_parent_text=False):
    run,meta,packet=_whole_packet_context(run)
    phase=_require_phase(run,('4.2','4.4'),'show-record')
    if not record_keys or len(record_keys)>25:
        raise ValueError('Supply between 1 and 25 record_key values per lookup')
    available={r['record_key']:r for r in packet.get('records',[])+packet.get('context_records',[])}
    missing=[k for k in record_keys if k not in available]
    if missing:raise ValueError('Unknown record_key(s): '+', '.join(missing))
    if phase=='4.2':
        if not (Path(run)/'candidate-ledger.json').exists():raise ValueError('4.2 show-record requires candidate-ledger.json from 4.1')
        previously=set()
        for event in _retrieval_events(run):
            if event.get('kind')=='show-record' and event.get('phase')=='4.2':
                previously.update(event.get('full_text_record_keys',event.get('record_keys',[])))
        repeated=sorted(set(record_keys)&previously)
        if repeated:raise ValueError('4.2 full records are one-read only; reuse the previously returned text: '+', '.join(repeated))
    else:
        plan_path=Path(run)/'evidence-plan.json'
        if not plan_path.exists():raise ValueError('4.4 show-record requires a saved plan-evidence result first')
        evidence_plan=_read_json_file(plan_path)
        allowed=set(evidence_plan.get('show_record_required_keys',[]))
        allowed.update(x.get('record_key') for x in evidence_plan.get('context_records',[]) if isinstance(x,dict))
        outside=sorted(set(record_keys)-allowed)
        if outside:raise ValueError('4.4 show-record is restricted to plan-evidence primary/context keys: '+', '.join(outside))
        previously=set()
        for event in _retrieval_events(run):
            if event.get('kind')=='show-record':
                previously.update(event.get('full_text_record_keys',event.get('record_keys',[])))
        repeated=sorted(set(record_keys)&previously)
        if repeated:raise ValueError('show-record is one-read per record across 4.2/4.4; reuse the previously returned text: '+', '.join(repeated))
    def parent_chain(record):
        chain=[];seen={record['record_key']};parent=record.get('parent_key')
        while parent:
            if parent in seen:raise ValueError('Cyclic parent chain for '+record['record_key'])
            seen.add(parent)
            item=available.get(parent)
            if item is None:
                chain.append({'record_key':parent,'missing_from_packet':True});break
            parent_text=item.get('text') or ''
            # Never echo a short parent description in full for every child.
            # A teaser is shown only when it is strictly shorter than the source.
            preview=(parent_text[:24]+'…') if len(parent_text)>24 else None
            node={'record_key':item.get('record_key'),'role':item.get('role'),
                  'raw_id':item.get('raw_id'),'source_refs':item.get('source_refs'),
                  'text_preview':preview,'text_chars':len(parent_text),
                  'text_available':bool(parent_text)}
            if include_parent_text:node['text']=item.get('text')
            chain.append(node);parent=item.get('parent_key')
        return chain
    result=[];full_text_keys=set();full_chars=0;full_bytes=0
    for key in record_keys:
        r=available[key]
        result.append({'record_key':key,'role':r.get('role'),'level':r.get('level'),
            'raw_id':r.get('raw_id'),'text':r.get('text'),'parent_key':r.get('parent_key'),
            'source_refs':r.get('source_refs'),'record_fields_absent':r.get('record_fields_absent',[]),
            'parent_chain':parent_chain(r)})
        full_text_keys.add(key);full_chars+=len(r.get('text') or '');full_bytes+=len((r.get('text') or '').encode('utf-8'))
        if include_parent_text:
            for parent in result[-1]['parent_chain']:
                if parent.get('record_key') and not parent.get('missing_from_packet'):
                    full_text_keys.add(parent['record_key']);full_chars+=len(parent.get('text') or '');full_bytes+=len((parent.get('text') or '').encode('utf-8'))
    _log_retrieval_event(run,{'kind':'show-record','at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'phase':phase,'requested_record_keys':list(record_keys),'record_keys':sorted(full_text_keys),
        'full_text_record_keys':sorted(full_text_keys),'full_text_chars':full_chars,
        'full_text_utf8_bytes':full_bytes,
        'parent_text_included':bool(include_parent_text)})
    return {'bundle_id':meta['bundle_id'],'record_count':len(result),'records':result,
            'parent_text_included':bool(include_parent_text),
            'note':'Exact full B–G text is returned only for requested records. Parent chain defaults to IDs, locations and short previews; use --include-parent-text only when parent wording is needed. H+ is unavailable.'}


def _retrieved_full_text_keys(run):
    path = Path(run) / 'retrieval-events.jsonl'
    found = set()
    if not path.exists():
        return found
    for line in path.read_text(encoding='utf-8').splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get('kind') == 'show-record':
            found.update(k for k in event.get('full_text_record_keys', event.get('record_keys', [])) if isinstance(k, str))
    return found



def _record_identity_projection(record):
    """Minimal authoritative identity tuple used to bind record_key to source metadata."""
    return {'raw_id': record.get('raw_id'), 'role': record.get('role'),
            'parent_key': record.get('parent_key'), 'source_refs': record.get('source_refs')}


def _validate_record_identity_map(record_identity, required_keys, available, label='record_identity'):
    """Reject key/raw_id/role/parent mismatches before a finding skeleton is persisted."""
    if not isinstance(record_identity, dict):
        raise ValueError(f'{label} must be an object keyed by record_key')
    required=set(required_keys); supplied=set(record_identity)
    missing=sorted(required-supplied); extra=sorted(supplied-required)
    if missing or extra:
        details=[]
        if missing: details.append('missing keys: '+', '.join(missing))
        if extra: details.append('unreferenced keys: '+', '.join(extra))
        raise ValueError(f'{label} must cover exactly all primary/context record_keys ('+'; '.join(details)+')')
    canonical={}; fields={'raw_id','role','parent_key','source_refs'}
    for key in sorted(required):
        submitted=record_identity.get(key)
        if not isinstance(submitted,dict) or set(submitted)!=fields:
            raise ValueError(f'{label}[{key}] must contain exactly raw_id, role, parent_key and source_refs copied from index-page')
        expected=_record_identity_projection(available[key])
        if submitted != expected:
            mismatch={name:{'submitted':submitted.get(name),'authoritative':expected.get(name)}
                      for name in sorted(fields) if submitted.get(name)!=expected.get(name)}
            raise ValueError(f'record_identity_mismatch for {key}: {compact(mismatch)}; correct this key-to-source binding from the authoritative index-page before saving')
        canonical[key]=expected
    return canonical


def _answer_has_evidence(answer_findings):
    return any(isinstance(f,dict) and isinstance(f.get('evidence'),list) and bool(f.get('evidence'))
               for f in answer_findings)


def _evidence_checkpoint_has_evidence(path):
    if not path.exists(): return False
    try: saved=_read_json_file(path)
    except (ValueError,OSError,TypeError): return True
    if any(int(item.get('evidence_count',0) or 0)>0 for item in saved.get('checkpoints',[]) if isinstance(item,dict)):
        return True
    return any(isinstance(item,dict) and bool(item.get('evidence')) for item in saved.get('latest',[]))


def plan_evidence(run, batch_size=25, index_preview_sufficient=None):
    """Build one deduplicated evidence-read plan, allowing explicit use of sufficient index fragments."""
    run, meta, packet = _whole_packet_context(run)
    phase = _active_model_substage(run)
    if phase != '4.4':
        raise ValueError('plan-evidence is available only after the findings skeleton is saved in 4.4')
    if type(batch_size) is not int or not 1 <= batch_size <= 25:
        raise ValueError('batch_size must be between 1 and 25 (show-record limit)')
    draft_path = run / 'findings.draft.json'
    if not draft_path.exists():
        raise ValueError('findings.draft.json is missing; save the 4.3 findings skeleton first')
    draft = _read_json_file(draft_path)
    if draft.get('bundle_id') != meta['bundle_id']:
        raise ValueError('Findings draft belongs to another Whole bundle')
    findings = draft.get('findings')
    if not isinstance(findings, list):
        raise ValueError('findings.draft.json must contain a findings array')
    if draft.get('schema_version') != 'whole-findings-draft/3':
        raise ValueError('findings.draft.json uses an obsolete schema; persist the v0.5.30 candidate-decisions-derived skeleton first')
    decisions_path=run/'candidate-decisions.json'
    ledger_path=run/'candidate-ledger.json'
    decisions=_read_json_file(decisions_path) if decisions_path.exists() else {}
    if (not decisions_path.exists() or hashlib.sha256(decisions_path.read_bytes()).hexdigest()!=draft.get('candidate_decisions_sha256')
            or not ledger_path.exists() or hashlib.sha256(ledger_path.read_bytes()).hexdigest()!=decisions.get('candidate_ledger_sha256')):
        raise ValueError('Locked candidate decisions/ledger are missing or changed; do not reconstruct findings in 4.4')

    preview_sufficient_keys = list(dict.fromkeys(index_preview_sufficient or []))
    if any(not isinstance(key, str) or not key for key in preview_sufficient_keys):
        raise ValueError('index_preview_sufficient must contain non-empty record_key strings')

    available = {r['record_key']: r for r in packet.get('records', []) + packet.get('context_records', [])}
    referenced_keys=[]
    for finding in findings:
        if isinstance(finding,dict):
            referenced_keys.extend(finding.get('record_keys',[]) if isinstance(finding.get('record_keys'),list) else [])
            referenced_keys.extend(finding.get('context_record_keys',[]) if isinstance(finding.get('context_record_keys'),list) else [])
    _validate_record_identity_map(draft.get('record_identity'),referenced_keys,available,
                                  label='findings.draft.json record_identity')
    answer=_read_json_file(run/'answer.json')
    answer_findings=answer.get('findings',[])
    if not isinstance(answer_findings,list) or len(answer_findings)!=len(findings):
        raise ValueError('answer.json participant skeleton count differs from findings.draft.json; restore through save-findings-draft')
    for i,(saved,answer_finding) in enumerate(zip(findings,answer_findings)):
        if not isinstance(answer_finding,dict) or any(answer_finding.get(field)!=saved.get(field) for field in ('finding_key','type','status','priority','record_keys','context_record_keys')):
            raise ValueError(f'answer.json participant binding differs from findings.draft.json at finding[{i}]; do not edit either file manually')
    primary_order = []
    context_order = []
    primary_seen = set()
    context_seen = set()
    finding_map = []
    for index, finding in enumerate(findings):
        if not isinstance(finding, dict):
            raise ValueError(f'findings[{index}] must be an object')
        key = finding.get('finding_key') or f'F{index + 1:04d}'
        primary = finding.get('record_keys', [])
        context = finding.get('context_record_keys', [])
        if not isinstance(primary, list) or not isinstance(context, list):
            raise ValueError(f'{key}: record_keys/context_record_keys must be arrays')
        missing = [x for x in primary + context if x not in available]
        if missing:
            raise ValueError(f'{key}: unknown record_key(s): ' + ', '.join(dict.fromkeys(missing)))
        if set(primary).intersection(context):
            raise ValueError(f'{key}: primary and context keys must be separate')
        for record_key in primary:
            if record_key not in primary_seen:
                primary_seen.add(record_key)
                primary_order.append(record_key)
        for record_key in context:
            if record_key not in context_seen:
                context_seen.add(record_key)
                context_order.append(record_key)
        finding_map.append({'finding_key': key, 'record_keys': list(dict.fromkeys(primary)),
                            'context_record_keys': list(dict.fromkeys(context))})

    # If a key is primary in any finding, it remains primary in the global plan.
    context_order = [key for key in context_order if key not in primary_seen]
    unknown_preview_keys = [key for key in preview_sufficient_keys if key not in available]
    if unknown_preview_keys:
        raise ValueError('Unknown index-preview-sufficient record_key(s): ' + ', '.join(unknown_preview_keys))
    non_primary_preview_keys = [key for key in preview_sufficient_keys if key not in primary_seen]
    if non_primary_preview_keys:
        raise ValueError('index-preview-sufficient keys must be primary record_keys in findings: ' + ', '.join(non_primary_preview_keys))
    empty_preview_keys = [key for key in preview_sufficient_keys
                          if not isinstance(available[key].get('text'), str) or not available[key].get('text').strip()]
    if empty_preview_keys:
        raise ValueError('index-preview-sufficient requires non-empty source text; use raw_id evidence or resolve the missing source: ' + ', '.join(empty_preview_keys))
    already_read = _retrieved_full_text_keys(run)
    primary_items = []
    read_required = []
    for key in primary_order:
        record = available[key]
        text = record.get('text') if isinstance(record.get('text'), str) else ''
        raw_id = record.get('raw_id') if isinstance(record.get('raw_id'), str) else ''
        _, truncated = _index_preview(text)
        item = {
            'record_key': key, 'role': record.get('role'), 'level': record.get('level'),
            'parent_key': record.get('parent_key'), 'raw_id_present': bool(raw_id.strip()),
            'text_chars': len(text), 'text_truncated_in_index': truncated,
            'preview_segment_ids': ({'head':f'{key}::head','tail':f'{key}::tail'} if truncated else {'full':f'{key}::full'}),
        }
        if text.strip() and not truncated:
            item.update({'evidence_source': 'full_text_in_index', 'source_field': 'text',
                         'source_available_in_index_page': True, 'show_record_required': False,
                         'reread_only_if_exact_source_text_is_no_longer_available': True})
        elif not text.strip() and raw_id.strip():
            item.update({'evidence_source': 'raw_id_in_index', 'source_field': 'raw_id',
                         'source_available_in_index_page': True, 'show_record_required': False,
                         'reread_only_if_exact_raw_id_is_no_longer_available': True})
        elif key in already_read:
            item.update({'evidence_source': 'previously_retrieved_full_text', 'source_field': 'text',
                         'already_retrieved': True, 'show_record_required': False,
                         'reread_only_if_original_text_is_no_longer_available': True})
        elif key in preview_sufficient_keys:
            item.update({'evidence_source': 'visible_index_preview_fragment', 'source_field': 'text',
                         'source_available_in_index_page': True, 'preview_sufficient_by_model': True,
                         'show_record_required': False,
                         'quote_must_be_a_contiguous_fragment_visible_in_index_page': True,
                         'final_check_answer_must_validate_exact_source_substring': True})
        elif text.strip():
            item.update({'evidence_source': 'show_record_required', 'source_field': 'text',
                         'show_record_required': True})
            read_required.append(key)
        else:
            item.update({'evidence_source': 'no_nonempty_text_or_raw_id', 'source_field': None,
                         'show_record_required': False,
                         'warning': '该记录没有可引用的非空 text/raw_id；不要编造引文。'})
        primary_items.append(item)

    context_items = []
    for key in context_order:
        record = available[key]
        text = record.get('text') if isinstance(record.get('text'), str) else ''
        _, truncated = _index_preview(text)
        context_items.append({
            'record_key': key, 'role': record.get('role'), 'level': record.get('level'),
            'parent_key': record.get('parent_key'), 'raw_id_present': bool(isinstance(record.get('raw_id'), str) and record.get('raw_id').strip()),
            'text_chars': len(text), 'text_truncated_in_index': truncated,
            'already_retrieved': key in already_read,
            'read_full_text_only_if_context_is_needed_for_the_semantic_explanation': True,
        })

    batches = [read_required[i:i + batch_size] for i in range(0, len(read_required), batch_size)]
    result = {
        'schema_version': 'whole-evidence-plan/1', 'bundle_id': meta['bundle_id'],
        'finding_count': len(findings), 'findings': finding_map,
        'primary_unique_count': len(primary_items), 'context_unique_count': len(context_items),
        'primary_records': primary_items, 'context_records': context_items,
        'index_preview_sufficient_record_keys': [x['record_key'] for x in primary_items if x.get('preview_sufficient_by_model')],
        'index_preview_sufficient_count': sum(1 for x in primary_items if x.get('preview_sufficient_by_model')),
        'already_retrieved_primary_record_keys': [x['record_key'] for x in primary_items if x.get('already_retrieved')],
        'show_record_required_count': len(read_required),
        'show_record_required_keys': read_required,
        'show_record_batch_size': batch_size, 'show_record_batches': batches,
        'no_source_record_keys': [x['record_key'] for x in primary_items if x.get('evidence_source') == 'no_nonempty_text_or_raw_id'],
        'policy': 'Primary participants are deduplicated globally. Short complete text/raw_id are already present in the previously scanned index pages and are not repeated in this plan. For a long record whose visible 40-char head/16-char tail already supports the finding and quote, the model may explicitly mark its key index-preview-sufficient; only a contiguous fragment actually visible in the index may be quoted and check-answer validates it against source. Other long unread primary text is fetched once in batches of at most 25. Context records are not auto-expanded.',
    }
    plan_path = run / 'evidence-plan.json'
    write_json(plan_path, result)
    _log_retrieval_event(run, {
        'kind': 'evidence-plan', 'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'primary_unique_count': len(primary_items), 'context_unique_count': len(context_items),
        'show_record_required_count': len(read_required), 'show_record_batch_count': len(batches),
        'index_preview_sufficient_count': sum(1 for x in primary_items if x.get('preview_sufficient_by_model')),
        'already_retrieved_primary_count': sum(1 for x in primary_items if x.get('already_retrieved')),
    })
    return {**result, 'path': str(plan_path),
            'next_action': ('仅按 show_record_batches 顺序读取仍然必需的 key；index_preview_sufficient_record_keys 已明确免于全文读取，引用时只能复制索引页中实际可见的连续片段。每个 key 最多读取一次。context_records 仅在预览不足且其全文会改变业务解释时定向展开。'
                            if read_required else
                            '没有必需的全文读取批次；不要为了安心而 show-record。仅当 context 预览不足且全文会改变业务解释时才展开 context_records。')}


def checkpoint_evidence(run, answer_path):
    """Persist an evidence snapshot without running the final strict validator."""
    run,meta,packet=_whole_packet_context(run)
    phase=_active_model_substage(run)
    if phase!='4.4':raise ValueError('checkpoint-evidence is only available during 4.4')
    answer=_read_json_file(answer_path)
    if answer.get('bundle_id')!=meta['bundle_id']:
        raise ValueError('answer.json bundle_id does not match this Whole run')
    findings=answer.get('findings')
    if not isinstance(findings,list):raise ValueError('answer.json findings must be an array')
    latest=[];evidence_count=0
    for i,f in enumerate(findings):
        if not isinstance(f,dict):raise ValueError(f'finding[{i}] must be an object')
        evidence=f.get('evidence',[])
        if not isinstance(evidence,list):raise ValueError(f'finding[{i}] evidence must be an array')
        evidence_count+=len(evidence)
        latest.append({'finding_index':i,'finding_key':f.get('finding_key') or f'F{i+1:04d}',
                       'record_keys':f.get('record_keys',[]),'evidence':evidence})
    path=run/'evidence.draft.json'
    previous=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {
        'schema_version':'whole-evidence-draft/1','bundle_id':meta['bundle_id'],'checkpoints':[]}
    if previous.get('bundle_id')!=meta['bundle_id']:
        raise ValueError('Existing evidence checkpoint belongs to another bundle')
    old_count=previous['checkpoints'][-1]['evidence_count'] if previous.get('checkpoints') else 0
    batch=len(previous.get('checkpoints',[]))+1
    previous['latest']=latest
    previous['checkpoints'].append({'batch':batch,'saved_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'finding_count':len(findings),'evidence_count':evidence_count,
        'new_evidence_since_previous':evidence_count-old_count})
    write_json(path,previous)
    return {'saved':True,'path':str(path),'batch':batch,'finding_count':len(findings),
            'evidence_count':evidence_count,'new_evidence_since_previous':evidence_count-old_count,
            'next_action':'继续补充下一批证据；全部完成后运行 check-answer。此命令只做持久化，不代替 quote 或 answer 校验。'}



def apply_answer_batch(run, input_path):
    """Merge a batch of final finding fields by finding_key and checkpoint evidence once."""
    run,meta,packet=_whole_packet_context(run)
    phase=_active_model_substage(run)
    if phase!='4.4':raise ValueError('apply-answer-batch is only available during 4.4')
    if not (run/'evidence-plan.json').exists():raise ValueError('apply-answer-batch requires plan-evidence first; do not bypass the evidence plan')
    # Strictly reject duplicate keys in the batch itself; never accept ambiguous JSON.
    raw=_read_json_file(input_path)
    updates=raw.get('updates') if isinstance(raw,dict) else None
    declaration=raw.get('declaration') if isinstance(raw,dict) else None
    if not isinstance(updates,list):
        raise ValueError('Batch input must contain an updates array (use [] for declaration-only updates)')
    if not updates and declaration is None:
        raise ValueError('Batch input must contain updates or a declaration object')
    if declaration is not None:
        if not isinstance(declaration,dict):
            raise ValueError('declaration must be an object')
        declaration_allowed={'status','reviewed_all','reviewed_record_keys','checks','global_check',
                             'scope_notes','conclusion','limitations'}
        unknown=set(declaration)-declaration_allowed
        if unknown:raise ValueError('declaration contains unsupported fields: '+', '.join(sorted(unknown)))
        if 'status' in declaration and declaration['status'] not in ('complete','partial','blocked'):
            raise ValueError('declaration.status must be complete, partial or blocked')
        if 'reviewed_all' in declaration and type(declaration['reviewed_all']) is not bool:
            raise ValueError('declaration.reviewed_all must be boolean')
        if 'reviewed_record_keys' in declaration and (not isinstance(declaration['reviewed_record_keys'],list) or not all(isinstance(x,str) for x in declaration['reviewed_record_keys'])):
            raise ValueError('declaration.reviewed_record_keys must be an array of strings')
        if 'checks' in declaration and (not isinstance(declaration['checks'],dict) or set(declaration['checks'])-{'duplicate','conflict','historical_remnant'}):
            raise ValueError('declaration.checks must contain only duplicate/conflict/historical_remnant')
        if 'global_check' in declaration and declaration['global_check'] not in ('not_run','done','partial','blocked'):
            raise ValueError('declaration.global_check has an unsupported value')
        for field in ('scope_notes','conclusion'):
            if field in declaration and not isinstance(declaration[field],str):
                raise ValueError(f'declaration.{field} must be a string')
        if 'limitations' in declaration and (not isinstance(declaration['limitations'],list) or not all(isinstance(x,str) for x in declaration['limitations'])):
            raise ValueError('declaration.limitations must be an array of strings')
    answer_path=run/'answer.json'
    answer=_read_json_file(answer_path)
    if answer.get('bundle_id')!=meta['bundle_id']:
        raise ValueError('answer.json bundle_id does not match this Whole run')
    findings=answer.get('findings')
    if not isinstance(findings,list):raise ValueError('answer.json findings must be an array')
    draft_path=run/'findings.draft.json';decisions_path=run/'candidate-decisions.json'
    ledger_path=run/'candidate-ledger.json'
    if not draft_path.exists() or not decisions_path.exists() or not ledger_path.exists():raise ValueError('4.4 requires the persisted v0.5.30 Candidate Ledger, locked decisions and Finding skeleton')
    locked_draft=_read_json_file(draft_path);locked_decisions=_read_json_file(decisions_path)
    if (locked_draft.get('schema_version')!='whole-findings-draft/3'
            or hashlib.sha256(decisions_path.read_bytes()).hexdigest()!=locked_draft.get('candidate_decisions_sha256')
            or hashlib.sha256(ledger_path.read_bytes()).hexdigest()!=locked_decisions.get('candidate_ledger_sha256')):
        raise ValueError('Locked candidate decisions/draft integrity check failed; do not edit semantic Finding fields in 4.4')
    locked_findings=locked_draft.get('findings',[])
    immutable_fields=('finding_key','type','status','priority','record_keys','context_record_keys')
    if len(findings)!=len(locked_findings) or any(any(current.get(f)!=locked.get(f) for f in immutable_fields) for current,locked in zip(findings,locked_findings)):
        raise ValueError('answer.json semantic Finding skeleton differs from the 4.2 LOCKED decisions; 4.4 may only add final explanation/evidence')
    by_key={f.get('finding_key'):f for f in findings if isinstance(f,dict) and f.get('finding_key')}
    available={r['record_key']:r for r in packet.get('records',[])+packet.get('context_records',[])}
    evidence_plan_path=run/'evidence-plan.json'
    preview_sufficient_keys=set()
    if evidence_plan_path.exists():
        evidence_plan=_read_json_file(evidence_plan_path)
        if evidence_plan.get('bundle_id')!=meta['bundle_id']:
            raise ValueError('Evidence plan belongs to another Whole bundle; rerun plan-evidence')
        preview_sufficient_keys=set(evidence_plan.get('index_preview_sufficient_record_keys',[]))
    fully_retrieved_keys=_retrieved_full_text_keys(run)
    allowed={'finding_key','reason','evidence','evidence_mode','title','recommendation',
             'conditions_comparison','possible_explanations','questions'}
    seen=set();updated=0;evidence_added=0
    for i,patch in enumerate(updates):
        if not isinstance(patch,dict):raise ValueError(f'updates[{i}] must be an object')
        unknown=set(patch)-allowed
        if unknown:raise ValueError(f'updates[{i}] contains immutable or unsupported fields: '+', '.join(sorted(unknown)))
        key=patch.get('finding_key')
        if not isinstance(key,str) or key not in by_key:raise ValueError(f'updates[{i}] references unknown finding_key: {key}')
        if key in seen:raise ValueError(f'Duplicate update for finding_key: {key}')
        seen.add(key);target=by_key[key]
        if 'reason' in patch:
            if not isinstance(patch['reason'],str) or not patch['reason'].strip():
                raise ValueError(f'updates[{i}].reason must be non-empty text')
            target['reason']=patch['reason']
        for field in ('title','recommendation','conditions_comparison','possible_explanations','questions'):
            if field in patch:target[field]=patch[field]
        if 'evidence' in patch:
            evidence=patch['evidence']
            if not isinstance(evidence,list):raise ValueError(f'updates[{i}].evidence must be an array')
            mode=patch.get('evidence_mode','append')
            if mode not in ('append','replace'):raise ValueError(f'updates[{i}].evidence_mode must be append or replace')
            resolved_evidence=[]
            for j,item in enumerate(evidence):
                if not isinstance(item,dict):raise ValueError(f'updates[{i}].evidence[{j}] must be an object')
                if set(item)-{'record_key','quote','field','segment_id'}:
                    raise ValueError(f'updates[{i}].evidence[{j}] contains unsupported fields')
                record_key=item.get('record_key');quote=item.get('quote');field=item.get('field','text');segment_id=item.get('segment_id')
                if record_key not in available:raise ValueError(f'updates[{i}].evidence[{j}] has unknown record_key: {record_key}')
                if field not in ('text','raw_id'):raise ValueError(f'updates[{i}].evidence[{j}].field must be text or raw_id')
                if segment_id is not None:
                    if quote is not None or field!='text' or not isinstance(segment_id,str):
                        raise ValueError(f'updates[{i}].evidence[{j}] segment_id must be used alone with field=text; omit quote')
                    source_text=available[record_key].get('text')
                    if not isinstance(source_text,str) or not source_text:
                        raise ValueError(f'updates[{i}].evidence[{j}] has no text source for segment_id')
                    if len(source_text)<=INDEX_PREVIEW_HEAD+INDEX_PREVIEW_TAIL:
                        expected_segment=f'{record_key}::full';resolved_quote=source_text
                    elif segment_id==f'{record_key}::head':
                        expected_segment=segment_id;resolved_quote=source_text[:INDEX_PREVIEW_HEAD]
                    elif segment_id==f'{record_key}::tail':
                        expected_segment=segment_id;resolved_quote=source_text[-INDEX_PREVIEW_TAIL:]
                    else:
                        expected_segment='(head/tail/full as advertised by index-page)';resolved_quote=None
                    if segment_id!=expected_segment or not resolved_quote:
                        raise ValueError(f'unknown_preview_segment_id for {record_key}: {segment_id}; use only the segment IDs returned by index-page')
                    if len(source_text)>INDEX_PREVIEW_HEAD+INDEX_PREVIEW_TAIL and record_key not in fully_retrieved_keys and record_key not in preview_sufficient_keys:
                        raise ValueError(f'preview_segment_requires_index_preview_sufficient for {record_key}; mark the visible preview sufficient in plan-evidence or retrieve the full record')
                    quote=resolved_quote
                if not isinstance(quote,str) or not quote:
                    raise ValueError(f'updates[{i}].evidence[{j}] needs record_key and non-empty quote or a valid segment_id')
                if field=='text' and record_key in preview_sufficient_keys and record_key not in fully_retrieved_keys:
                    source_text=available[record_key].get('text')
                    if isinstance(source_text,str) and len(source_text)>INDEX_PREVIEW_HEAD+INDEX_PREVIEW_TAIL:
                        visible_fragments=(source_text[:INDEX_PREVIEW_HEAD],source_text[-INDEX_PREVIEW_TAIL:])
                        if not any(quote in fragment for fragment in visible_fragments):
                            raise ValueError(f'preview_quote_not_visible for {record_key}: quote is not a contiguous fragment of the visible index head/tail; do not count characters. Use an index-page segment_id or retrieve this record with show-record.')
                resolved_item={'record_key':record_key,'quote':quote}
                if field!='text':resolved_item['field']=field
                resolved_evidence.append(resolved_item)
            evidence=resolved_evidence
            if mode=='replace':
                target['evidence']=list(evidence)
                evidence_added+=len(evidence)
            else:
                current=target.get('evidence',[])
                if not isinstance(current,list):raise ValueError(f'Existing evidence for {key} is not an array')
                seen_evidence={(e.get('record_key'),e.get('field','text'),e.get('quote')) for e in current if isinstance(e,dict)}
                for item in evidence:
                    identity=(item.get('record_key'),item.get('field','text'),item.get('quote'))
                    if identity not in seen_evidence:
                        current.append(item);seen_evidence.add(identity);evidence_added+=1
                target['evidence']=current
        updated+=1
    # Top-level declaration is merged through this API; the model must never hand-edit answer.json.
    if declaration is not None:
        answer.update(declaration)
    write_json(answer_path,answer)
    checkpoint=checkpoint_evidence(run,answer_path)
    metrics_path=run/'answer-edit.metrics.json'
    metrics=json.loads(metrics_path.read_text(encoding='utf-8')) if metrics_path.exists() else {
        'schema_version':'whole-answer-edit-metrics/1','batch_count':0,'updated_finding_count':0,
        'evidence_count_submitted':0,'automatic_checkpoint_count':0}
    metrics['batch_count']=int(metrics.get('batch_count',0))+1
    metrics['updated_finding_count']=int(metrics.get('updated_finding_count',0))+updated
    metrics['evidence_count_submitted']=int(metrics.get('evidence_count_submitted',0))+evidence_added
    metrics['automatic_checkpoint_count']=int(metrics.get('automatic_checkpoint_count',0))+1
    metrics['last_batch_at']=time.strftime('%Y-%m-%dT%H:%M:%S%z')
    metrics['last_batch_finding_keys']=sorted(seen)
    metrics['last_checkpoint_batch']=checkpoint['batch']
    write_json(metrics_path,metrics)
    with (run/'answer-edit-events.jsonl').open('a',encoding='utf-8',newline='\n') as stream:
        stream.write(compact({'at':metrics['last_batch_at'],'finding_keys':sorted(seen),
                              'updated_finding_count':updated,'evidence_added':evidence_added,
                              'checkpoint_batch':checkpoint['batch']})+'\n')
    return {'saved':True,'answer':str(answer_path),'updated_finding_count':updated,
            'evidence_added':evidence_added,'checkpoint':checkpoint,
            'metrics':str(metrics_path),
            'declaration_updated':bool(declaration),'next_action':'本批已合并并自动保存 evidence checkpoint；若声明字段已一并提交，直接 check-answer；否则只提交一次 declaration batch。不要手工编辑 answer.json，也不要再为本批单独调用 checkpoint-evidence。'}


def check_quotes(run, quotes_path):
    """Cheap batch-only quote check against the exact current Whole packet."""
    run,meta,packet=_whole_packet_context(run)
    raw=json.loads(Path(quotes_path).read_text(encoding='utf-8'))
    quotes=raw.get('quotes') if isinstance(raw,dict) else raw
    if not isinstance(quotes,list):raise ValueError('Quote input must be a list or an object with a quotes array')
    available={r['record_key']:r for r in packet.get('records',[])+packet.get('context_records',[])}
    errors=[];checked=0
    for i,item in enumerate(quotes):
        if not isinstance(item,dict):
            errors.append({'quote_index':i,'code':'invalid_quote','detail':'Quote entry must be an object'});continue
        key=item.get('record_key');field=item.get('field','text');quote=item.get('quote')
        if key not in available:
            errors.append({'quote_index':i,'finding_key':item.get('finding_key'),'record_key':key,
                           'code':'unknown_record_key','detail':'Record key is not in the current Whole packet'});continue
        if field not in ('text','raw_id'):
            errors.append({'quote_index':i,'finding_key':item.get('finding_key'),'record_key':key,
                           'code':'invalid_field','detail':'field must be text or raw_id'});continue
        source=available[key].get(field)
        valid=(isinstance(quote,str) and bool(quote) and
               (quote in source if field=='text' and isinstance(source,str) else
                quote==source if field=='raw_id' and isinstance(source,str) else False))
        checked+=1
        if not valid:
            errors.append({'quote_index':i,'finding_key':item.get('finding_key'),'record_key':key,
                           'code':'quote_not_found','detail':'Quote must exactly match the source text substring or the complete raw_id.'})
    return {'valid':not errors,'checked_count':checked,'error_count':len(errors),'errors':errors,
            'submission':'NOT submitted; no task claim or review receipt created',
            'note':'Batch quote check only validates source matching. It does not validate finding semantics, participant completeness, or the final answer contract.'}

def _answer_preflight(run, answer_path):
    """Read-only preview of exactly the same identity/coverage/evidence rules as finish.

    Never claims, submits, requeues or changes the SQLite task or source workbook.
    """
    run=Path(run)
    answer=_read_json_file(answer_path)
    if not isinstance(answer, dict):
        raise ValueError('answer.json top-level JSON value must be an object')
    meta=json.loads((run/'small.meta.json').read_text(encoding='utf-8'))
    with connect(run) as db:
        guard(db,run);require_plan(db)
        if answer.get('bundle_id')!=meta['bundle_id'] or hashlib.sha256((run/'review.txt').read_bytes()).hexdigest()!=meta['bundle_id']:
            raise ValueError('Review bundle mismatch; never reuse answers from another source/run.')
        task=db.execute('SELECT * FROM tasks WHERE id=?',(meta['task_id'],)).fetchone()
        if not task or task['packet_hash']!=meta['packet_sha256'] or rules_fingerprint()!=meta['rules_fingerprint']:
            raise ValueError('Stale task/rules; preserve outputs and restart with current rules.')
        if task['state']=='complete':raise ValueError('Already submitted; preview is not needed')
        packet=json.loads(task['packet'])
        if type(answer.get('reviewed_all')) is not bool:
            raise ValueError('reviewed_all must be an explicit boolean')
        if answer.get('status')=='complete' and not answer['reviewed_all']:
            raise ValueError('Complete requires explicit reviewed_all=true after actual whole review')
        required=packet['record_keys']
        keys=required if answer['reviewed_all'] else answer.get('reviewed_record_keys',[])
        if not isinstance(keys,list):raise ValueError('reviewed_record_keys must be a list')
        available_reviewed=set(keys)|{r['record_key'] for r in packet['context_records']}
        for f in answer.get('findings',[]):
            if set(f.get('record_keys',[]))-available_reviewed:raise ValueError('Finding includes unreviewed primary records')
        result={k:v for k,v in answer.items() if k not in ('bundle_id','reviewed_all')}
        result.update(reviewed_record_keys=keys,objects=[])
        errors,_=evidence_diagnostics(packet,result)
        try:
            validate_result_body(packet,result)
        except (ValueError,KeyError,TypeError,IndexError) as exc:
            if not errors or str(exc) != errors[0]['code']+': '+errors[0]['detail']:
                errors.append({'code':'validation_error','finding_index':None,'record_key':None,'detail':str(exc)})
        return {'valid':not errors,'error_count':len(errors),'errors':errors,
            'warning_count':0,'warnings':[],
            'finding_count':len(answer.get('findings',[])),
            'evidence_count':sum(len(f.get('evidence',[])) for f in answer.get('findings',[])),
            'submission':'NOT submitted; no task claim or review receipt created',
            'source':'Same validation contract used by finish/submit; JSON is not proof of semantic correctness'}


# Presentation-only hints; the authoritative validation remains shared with finish.
_PREFLIGHT_FIX_HINTS = {
    'quote_not_found': '从该 record_key 的真实 text 逐字复制一段；如 text 为空，引用完整 raw_id 并设置 field=raw_id。不要脑内推演空格、换行或正则。',
    'unquoted_involved_record': '为此 record_key 补一条真实原文证据；不能为通过校验而删除实际涉事 record_keys。',
    'evidence_missing': '为实际涉事各方补充真实来源的 evidence；缺描述时可用完整 raw_id 证明条目身份。',
    'empty_quote': '用原文非空短引文或完整 raw_id；不要填写猜测文本。',
    'invalid_evidence_field': 'field 仅允许 text（默认）或 raw_id。',
    'id_only_in_reason': '核对这个原始 ID 是真正涉事者还是仅作背景；分别放入 record_keys（配独立引文）或确实背景的 context_record_keys，不能为了过检随意转移。',
    'invalid_status_priority': 'status 只用 definite/suspected/pending_review；priority 只用 P1/P2/P3/null；按业务依据选择，不推导脚本实现。',
    'invalid_record_keys': '每组 finding 必须列出真实涉事记录的 record_keys，不能用 reason 替代。',
    'invalid_context_record_keys': 'context_record_keys 只可引用材料中真实存在、仅作背景的记录。',
    'unknown_record_key': '使用本次 review.txt 中的真实 record_key，不新造键。',
    'unknown_evidence_record': '引文 record_key 必须来自当前任务的真实记录。',
    'duplicate_json_key': 'answer.json由Python独占写入；不要编辑。运行inspect-answer --answer RUN/answer.json诊断；若答案文件本身损坏，保留原RUN并新建RUN，不直接修复。不要补读原始记录。',
    'invalid_json': 'answer.json是Python管理文件；运行inspect-answer诊断。若文件本身语法损坏，保留原RUN并新建RUN，不直接重写。此错误不需要读取原始记录。',
    'invalid_answer_root': 'answer.json顶层必须是JSON object且由Python生成；若它被外部修改破坏，保留原RUN并新建RUN，不直接编辑。无需补读原文。',
    'preflight_failed': '先运行inspect-answer检查batch输入的JSON语法/重复键；answer.json只能由Python写入。只有JSON正常后才排查bundle/任务身份。禁止编辑review.txt或弱化bundle哈希。',
    'validation_error': '只按 detail 所指的合同字段修改草稿，再次预检；不要阅读校验器源码。',
}


def _decorate_preflight(result):
    for issue in result.get('errors', []):
        if issue.get('code') == 'validation_error' and 'limitations' in str(issue.get('detail', '')).lower():
            issue['fix_hint'] = 'limitations 必须是 JSON 数组，不是字符串；没有限制写 []，有一项写 ["未完成原因"]，有多项写 ["原因1", "原因2"]。只改该字段，不读取原文。'
        else:
            issue['fix_hint'] = _PREFLIGHT_FIX_HINTS.get(issue.get('code'),
                '依据错误 code/detail 定向修正当前 finding，之后重跑 check-answer；不逆向校验脚本。')
    codes = {x.get('code') for x in result.get('errors', [])}
    if 'duplicate_json_key' in codes:
        result['next_action'] = '先运行inspect-answer --answer RUN/answer.json；answer.json由Python独占写入，不得编辑。若答案文件本身损坏，保留原RUN并新建RUN；禁止补读record。'
    elif 'invalid_json' in codes:
        result['next_action'] = 'answer.json是Python管理文件；先inspect-answer诊断。若文件本身语法损坏，保留原RUN并新建RUN，不直接编辑，无需补读原文。'
    elif 'invalid_answer_root' in codes:
        result['next_action'] = 'answer.json顶层必须是JSON object且由Python生成；若它被外部修改破坏，保留原RUN并新建RUN，不直接编辑。'
    elif result.get('valid'):
        result['next_action'] = 'valid=true：直接调用 finish；预检只证明格式/来源合法，业务结论仍须来自真实 B–G 判断。'
    elif any(x.get('code') == 'validation_error' and 'limitations' in str(x.get('detail', '')).lower()
             for x in result.get('errors', [])):
        result['next_action'] = 'limitations schema error：将 limitations 改为 JSON string array（无限制用 []），不要补读 records；然后重新 check-answer。'
    else:
        result['next_action'] = 'valid=false：先按错误类别分流；只有 quote/evidence/record_key 错误才定向读取相关记录。不得先无差别补读原文，不读脚本源码。'
    return result


def _validate_locked_whole_artifacts(run, answer, require_evidence_plan=False):
    """Verify the v0.5.30 immutable chain whenever the staged workflow has begun."""
    run=Path(run)
    ledger_path=run/'candidate-ledger.json'
    decisions_path=run/'candidate-decisions.json'
    draft_path=run/'findings.draft.json'
    paths=(ledger_path,decisions_path,draft_path)
    if not any(path.exists() for path in paths):
        return {'enforced':False}
    missing=[path.name for path in paths if not path.exists()]
    if missing:raise ValueError('v0.5.30 Whole workflow chain is incomplete; missing '+', '.join(missing))
    meta=json.loads((run/'small.meta.json').read_text(encoding='utf-8'))
    ledger=_read_json_file(ledger_path);decisions=_read_json_file(decisions_path);draft=_read_json_file(draft_path)
    if any(item.get('bundle_id')!=meta['bundle_id'] for item in (ledger,decisions,draft)):
        raise ValueError('v0.5.30 Candidate Ledger/Decisions/Finding draft belong to a different Whole bundle')
    if hashlib.sha256(ledger_path.read_bytes()).hexdigest()!=decisions.get('candidate_ledger_sha256'):
        raise ValueError('Candidate Ledger hash changed after 4.1 lock')
    if hashlib.sha256(decisions_path.read_bytes()).hexdigest()!=draft.get('candidate_decisions_sha256'):
        raise ValueError('Candidate Decisions hash changed after 4.2 lock')
    if draft.get('schema_version')!='whole-findings-draft/3':
        raise ValueError('Finding draft schema is not the v0.5.30 locked schema')
    expected=[]
    for item in decisions.get('findings',[]):
        value=dict(item);value['evidence']=[];value['context_record_keys']=list(value.get('context_record_keys',[]));expected.append(value)
    if draft.get('findings')!=expected:
        raise ValueError('Finding draft differs from the locked 4.2 candidate decisions; do not edit/recreate the skeleton')
    _,_,packet=_whole_packet_context(run)
    available={r['record_key']:r for r in packet.get('records',[])+packet.get('context_records',[])}
    referenced=[]
    for finding in expected:
        referenced.extend(finding.get('record_keys',[]));referenced.extend(finding.get('context_record_keys',[]))
    normalized_identity=_validate_record_identity_map(draft.get('record_identity'),referenced,available)
    if normalized_identity!=draft.get('record_identity'):
        raise ValueError('Persisted record_identity no longer matches authoritative index identity')
    answer_findings=answer.get('findings')
    if not isinstance(answer_findings,list) or len(answer_findings)!=len(expected):
        raise ValueError('answer.json Finding count differs from the locked candidate decisions')
    immutable=('finding_key','type','status','priority','record_keys','context_record_keys')
    for i,(current,locked) in enumerate(zip(answer_findings,expected)):
        if not isinstance(current,dict) or any(current.get(field)!=locked.get(field) for field in immutable):
            raise ValueError(f'answer.json Finding {i+1} changed a locked semantic field; 4.4 may only add explanation/evidence')
    if require_evidence_plan and not (run/'evidence-plan.json').exists():
        raise ValueError('v0.5.30 Whole answer requires plan-evidence before check-answer/finish')
    return {'enforced':True,'candidate_count':ledger.get('candidate_count'),
            'finding_count':len(expected),'identity_count':len(normalized_identity)}


def check_answer(run, answer_path):
    # The first actual preflight is an observable 4.5 boundary. Do it BEFORE
    # validation so failed preflights and ensuing corrections are also timed.
    # Do not alter the model stage when called outside an active Whole review.
    stage=next(x for x in progress_load(run)['stages'] if x['id']=='model')
    if stage['status']=='running':
        enter_model_substage(run,'4.5','Python 自动记录：开始答案预检/定向修正',source='program_auto')
    started=time.perf_counter()
    try:
        inspection = _inspect_answer_file(answer_path)
        if not inspection.get('parse_ok'):
            error = inspection['parse_error']
            result = {'valid':False,'error_count':1,'errors':[{
                'code':'invalid_json','finding_index':None,'record_key':None,
                'detail':f"{error['message']} (line {error['line']}, column {error['column']})",
                'parse_error':error}],
                'warning_count':0,'warnings':[],'finding_count':None,'evidence_count':None,
                'submission':'NOT submitted; no task claim or review receipt created'}
        elif inspection.get('duplicate_key_count', 0):
            result = {'valid':False,'error_count':inspection['duplicate_key_count'],'errors':[{
                'code':'duplicate_json_key','finding_index':None,'record_key':None,
                'detail':f"Duplicate JSON key at {item['json_path']}; later value overrides earlier value when parsed.",
                'duplicate':item} for item in inspection['duplicate_keys']],
                'warning_count':0,'warnings':[],'finding_count':inspection['effective_summary'].get('findings_count'),
                'evidence_count':inspection['effective_summary'].get('evidence_count'),
                'answer_inspection':inspection['effective_summary'],
                'submission':'NOT submitted; no task claim or review receipt created'}
        elif inspection.get('effective_summary', {}).get('top_level_type') != 'object':
            result = {'valid':False,'error_count':1,'errors':[{
                'code':'invalid_answer_root','finding_index':None,'record_key':None,
                'detail':'answer.json top-level JSON value must be an object.'}],
                'warning_count':0,'warnings':[],'finding_count':None,'evidence_count':None,
                'answer_inspection':inspection.get('effective_summary'),
                'submission':'NOT submitted; no task claim or review receipt created'}
        else:
            locked_answer=_read_json_file(answer_path)
            lock_result=_validate_locked_whole_artifacts(run,locked_answer,require_evidence_plan=True)
            result = _answer_preflight(run, answer_path)
            result['answer_inspection'] = inspection.get('effective_summary')
            if lock_result.get('enforced'):result['whole_stage_lock']=lock_result
    except (ValueError, KeyError, TypeError, IndexError, json.JSONDecodeError, OSError) as exc:
        result={'valid':False,'error_count':1,'errors':[{'code':'preflight_failed',
            'finding_index':None,'record_key':None,'detail':str(exc)}],
            'warning_count':0,'warnings':[],'finding_count':None,'evidence_count':None,
            'submission':'NOT submitted; no task claim or review receipt created'}
    seconds=time.perf_counter()-started
    result['preflight_program_seconds']=round(seconds,6)
    _decorate_preflight(result)
    record_model_preflight(run,result['valid'],result['error_count'],result['warning_count'],seconds,
        result.get('finding_count'),result.get('evidence_count'))
    return result


def finish(run, answer_path, open_browser=False):
    started=time.perf_counter()
    run=Path(run)
    # Agent/model wall clock ends at the submit event; no inference-only time is asserted.
    model_state=next(x for x in progress_load(run)['stages'] if x['id']=='model')['status']
    if model_state=='running':progress_end(run,'model',True,'Agent 已生成答案，提交程序校验')
    with connect(run) as db:
        already=db.execute("SELECT state FROM tasks WHERE kind='whole'").fetchone()
        already_complete=bool(already and already['state']=='complete')
    if not already_complete:
        try:
            with progress_measured(run,'verify'):
                answer=_read_json_file(answer_path)
                _validate_locked_whole_artifacts(run,answer,require_evidence_plan=True)
                meta=json.loads((run/'small.meta.json').read_text(encoding='utf-8'))
                with connect(run) as db:
                    guard(db,run);require_plan(db)
                    if answer.get('bundle_id')!=meta['bundle_id'] or hashlib.sha256((run/'review.txt').read_bytes()).hexdigest()!=meta['bundle_id']:
                        raise ValueError('Review bundle mismatch; never reuse answers from another source/run.')
                    task=db.execute('SELECT * FROM tasks WHERE id=?',(meta['task_id'],)).fetchone()
                    if not task or task['packet_hash']!=meta['packet_sha256'] or rules_fingerprint()!=meta['rules_fingerprint']:
                        raise ValueError('Stale task/rules; preserve outputs and restart with current rules.')
                    if task['state']=='complete':
                        raise ValueError('Already submitted; use report export instead of resubmitting.')
                    packet=json.loads(task['packet']);required=packet['record_keys']
                    if type(answer.get('reviewed_all')) is not bool:raise ValueError('reviewed_all must be an explicit boolean')
                    if answer.get('status')=='complete' and not answer['reviewed_all']:
                        raise ValueError('Complete requires explicit reviewed_all=true after actual whole review')
                    keys=required if answer['reviewed_all'] else answer.get('reviewed_record_keys',[])
                    available_reviewed=set(keys)|{r['record_key'] for r in packet['context_records']}
                    for f in answer.get('findings',[]):
                        if set(f.get('record_keys',[]))-available_reviewed:raise ValueError('Finding includes unreviewed primary records')
                        quoted={e.get('record_key') for e in f.get('evidence',[])}
                        if set(f.get('record_keys',[]))-quoted:raise ValueError('Quote each involved record; preserve both sides of comparison')
                    if task['state'] in ('partial','blocked'):
                        from vfl_jobs import requeue
                        requeue(db,task['id'])
                    if task['state']=='running' and task['lease'] >= time.time():
                        saved=run/'small.receipt.json'
                        if not saved.exists():raise ValueError('Task running elsewhere; wait for its lease or use existing workflow.')
                        receipt=json.loads(saved.read_text(encoding='utf-8'))
                    else:
                        claimed=claim_task(db,run,'small-finish',kind='whole')
                        if 'receipt' not in claimed:raise ValueError('Cannot claim Whole task')
                        receipt=claimed['receipt'];write_json(run/'small.receipt.json',receipt)
                    result={k:v for k,v in answer.items() if k not in ('bundle_id','reviewed_all')}
                    result.update(receipt=receipt,reviewed_record_keys=keys,objects=[])
                    accepted=submit(db,run,result)
                    write_json(run/'small.result.json',result)
        except Exception:
            # Rejecting an invalid answer is stage-5 failure. The next agent edit is
            # measured as a fresh stage-4 attempt, not hidden in a program timer.
            try:progress_begin(run,'model','复核或修正上次被拒的 answer.json',retry_completed=True,initial_substage='4.5')
            except ValueError:pass
            raise
    else:
        report_stage=next(x for x in progress_load(run)['stages'] if x['id']=='report')
        if report_stage['status']=='completed':
            raise ValueError('Already submitted and reported; use vfl_review.py report to re-render')
        accepted={'accepted':True,'status':'complete','already_submitted':True}
    with progress_measured(run,'report'):
        with connect(run) as db:
            guard(db,run)
            outputs=export_report(db,run,run/'report')
    if open_browser:
        import webbrowser
        outputs['browser_open_requested']=bool(webbrowser.open(Path(outputs['html']).resolve().as_uri()))
    record_timing(run,'finish',started)
    full=progress_snapshot(progress_load(run))
    summary={'status':full['status'],'total_elapsed_seconds':full['total_elapsed_seconds'],
             'completed_count':full['completed_count'],
             'stages':[{k:s[k] for k in ('name','started_at','ended_at','status','duration_seconds',
                        'retry_count','failed_attempts','share_percent')}
                       for s in full['stages']]}
    return {**accepted,**outputs,'timing':str(run/'small.timing.json'),
            'progress_json':str(run/'progress.json'),'progress_html':str(run/'progress.html'),
            'performance':summary}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',required=True)
    s=p.add_subparsers(dest='cmd',required=True)
    q=s.add_parser('prepare');q.add_argument('source')
    q=s.add_parser('review');g=q.add_mutually_exclusive_group(required=True);g.add_argument('--mapping');g.add_argument('--confirm-layout');g.add_argument('--auto-core-layout',action='store_true');q.add_argument('--edits')
    q=s.add_parser('check-answer');q.add_argument('--answer',required=True)
    q=s.add_parser('inspect-answer');q.add_argument('--answer',required=True)
    q=s.add_parser('plan-evidence');q.add_argument('--batch-size',type=int,default=25)
    q.add_argument('--index-preview-sufficient',nargs='*',default=[],metavar='RECORD_KEY',
                   help='Primary record keys whose visible index preview is sufficient for both judgment and a contiguous quote; skips full-text retrieval for these keys.')
    q=s.add_parser('index-status');q.add_argument('--page-size',type=int,default=INDEX_PAGE_SIZE)
    q=s.add_parser('index-page');q.add_argument('--page',type=int,required=True);q.add_argument('--page-size',type=int,default=INDEX_PAGE_SIZE)
    s.add_parser('show-review-hints')
    q=s.add_parser('show-mechanical-markers');q.add_argument('--limit',type=int,default=20);q.add_argument('--offset',type=int,default=0)
    q=s.add_parser('show-structural-pending');q.add_argument('--limit',type=int,default=40);q.add_argument('--offset',type=int,default=0)
    q=s.add_parser('search-records');q.add_argument('--query');q.add_argument('--related-to',nargs='+');q.add_argument('--role',choices=['feature','testpoint']);q.add_argument('--parent-key');q.add_argument('--limit',type=int,default=20);q.add_argument('--offset',type=int,default=0)
    q=s.add_parser('show-record');q.add_argument('--record-key',nargs='+',required=True);q.add_argument('--include-parent-text',action='store_true')
    q=s.add_parser('save-candidate-ledger');q.add_argument('--input',required=True)
    q=s.add_parser('save-candidate-decisions');q.add_argument('--input',required=True)
    q=s.add_parser('save-findings-draft');q.add_argument('--input',required=True)
    q=s.add_parser('apply-answer-batch');q.add_argument('--input',required=True)
    q=s.add_parser('checkpoint-evidence');q.add_argument('--answer',default=None)
    q=s.add_parser('check-quotes');q.add_argument('--quotes',required=True)
    q=s.add_parser('finish');q.add_argument('--answer',required=True);q.add_argument('--open',action='store_true')
    a=p.parse_args(argv)
    try:
        if a.cmd=='review' and a.edits and not a.confirm_layout:
            layout_retry(a.run,'--edits requires --confirm-layout')
            raise ValueError('--edits requires --confirm-layout')
        if a.cmd=='review' and a.auto_core_layout:
            a.mapping=Path(a.run)/'mapping.confirmed.json'
            if not a.mapping.exists() or 'Python核对真实B–G' not in json.loads(a.mapping.read_text(encoding='utf-8')).get('basis',''):
                raise ValueError('Standard B–G auto confirmation unavailable; inspect only core structural anomalies and use --confirm-layout')
        if a.cmd=='review' and a.confirm_layout:
            try:a.mapping=confirm_draft(a.run,a.confirm_layout,a.edits)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                layout_retry(a.run,exc)
                raise
        result=(start(a.source,a.run) if a.cmd=='prepare' else
                build(a.run,a.mapping) if a.cmd=='review' else
                check_answer(a.run,a.answer) if a.cmd=='check-answer' else
                inspect_answer(a.run,a.answer) if a.cmd=='inspect-answer' else
                plan_evidence(a.run,a.batch_size,a.index_preview_sufficient) if a.cmd=='plan-evidence' else
                index_status(a.run,a.page_size) if a.cmd=='index-status' else
                index_page(a.run,a.page,a.page_size) if a.cmd=='index-page' else
                show_review_hints(a.run) if a.cmd=='show-review-hints' else
                show_mechanical_markers(a.run,a.limit,a.offset) if a.cmd=='show-mechanical-markers' else
                show_structural_pending(a.run,a.limit,a.offset) if a.cmd=='show-structural-pending' else
                search_records(a.run,a.query,a.related_to,a.role,a.parent_key,a.limit,a.offset) if a.cmd=='search-records' else
                show_records(a.run,a.record_key,a.include_parent_text) if a.cmd=='show-record' else
                save_candidate_ledger(a.run,a.input) if a.cmd=='save-candidate-ledger' else
                save_candidate_decisions(a.run,a.input) if a.cmd=='save-candidate-decisions' else
                save_findings_draft(a.run,a.input) if a.cmd=='save-findings-draft' else
                apply_answer_batch(a.run,a.input) if a.cmd=='apply-answer-batch' else
                checkpoint_evidence(a.run,a.answer or (Path(a.run)/'answer.json')) if a.cmd=='checkpoint-evidence' else
                check_quotes(a.run,a.quotes) if a.cmd=='check-quotes' else
                finish(a.run,a.answer,a.open))
        print(compact(result))
        return 2 if a.cmd in ('check-answer','check-quotes') and not result['valid'] else 0
    except (ValueError,KeyError,TypeError,OSError) as exc:
        print(compact({'error':str(exc),'command':a.cmd}),file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
