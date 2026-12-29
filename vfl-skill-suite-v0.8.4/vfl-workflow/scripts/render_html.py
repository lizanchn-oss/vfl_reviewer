#!/usr/bin/env python3
"""Offline VFL report renderer for every size. Rendering never performs review."""
import argparse
import json
import re
import sys
import webbrowser
from collections import Counter
from pathlib import Path



CATEGORY_ORDER = ("描述矛盾", "重复内容", "结构问题", "重复ID", "字段缺失", "疑似历史遗留", "待用户确认", "其他问题")


def _first(item, *names):
    for name in names:
        val = item.get(name)
        if val not in (None, "", []):
            return val
    return None


def _category(value, origin="finding"):
    if origin == "duplicate_id": return "重复ID"
    if origin == "pending_field": return "待用户确认"
    if origin == "field": return "字段缺失"
    if origin == "issue" and "待用户确认" in str(value or ""): return "待用户确认"
    if origin == "issue": return "结构问题"
    v = str(value or "").lower()
    if "duplicate_id" in v or "重复id" in v or "重复标识" in v: return "重复ID"
    if any(w in v for w in ("conflict", "contradict", "inconsisten", "冲突", "矛盾")): return "描述矛盾"
    if any(w in v for w in ("duplicate", "redundan", "重复", "重叠")): return "重复内容"
    if any(w in v for w in ("legacy", "histor", "obsolete", "遗留", "历史", "过时")): return "疑似历史遗留"
    if any(w in v for w in ("missing", "字段", "缺失")): return "字段缺失"
    if any(w in v for w in ("structure", "layout", "parse", "结构", "父级")): return "结构问题"
    return "其他问题"


def _status(item, origin):
    if origin in ("field", "duplicate_id"):
        return "confirmed"  # Factual missing/duplicate field; never design correctness.
    v = str(_first(item, "status", "role_status", "state") or "").strip().lower()
    if v in ("definite", "confirmed", "明确", "已确认", "certain"): return "confirmed"
    if v in ("pending_review", "pending", "not_run", "unknown", "unaudited", "待复核", "未审计"): return "pending"
    return "suspected"


def _priority(item, category, status):
    value = item.get("priority")
    if value in ("P1", "P2", "P3"): return value, False
    if category == "待用户确认": return "P3", True
    if category == "描述矛盾" and status == "confirmed": return "P1", True
    if category in ("描述矛盾", "重复内容", "结构问题", "重复ID"): return "P2", True
    return "P3", True


def _refs(item, index):
    sources = []
    def add(ref):
        if not isinstance(ref, dict): return
        sheet = ref.get("sheet")
        coord = ref.get("coordinate") or (ref.get("data") or {}).get("coordinate")
        if sheet and coord:
            t = {"sheet": str(sheet), "coordinate": str(coord).upper()}
            if t not in sources: sources.append(t)
    # Deterministic duplicate-ID checks point to the ID cells first (B/D/F),
    # not the accompanying descriptive cells (C/E/G).
    if "重复id" in str(item.get('type') or '').casefold():
        for ref in item.get('source_refs') or []: add(ref)
    # Pending mechanical checks should jump first to the ID cell, not a prose cell.
    if item.get('category') == '待用户确认':
        for ref in item.get('source_refs') or []: add(ref)
    for key in item.get("record_keys", []) or []:
        rec = index.get(key, {})
        for ref in rec.get("text_source_refs") or rec.get("source_refs") or []: add(ref)
    for ref in item.get("source_refs") or item.get("display_sources") or []: add(ref)
    add(item)
    return sources


def _problems(findings, issues, fields, index):
    problems = []; seen = set()
    # Prefer factual source-derived ID groups over duplicate model ID claims.
    # Semantic duplicate findings remain independent (category=重复内容).
    mechanical_id_groups={tuple(sorted(x.get('record_keys') or [])) for x in fields
                          if '重复id' in str(x.get('type') or '').casefold() and x.get('record_keys')}
    for origin, items in (("finding", findings), ("issue", issues), ("field", fields)):
        for item in items:
            type_ = str(_first(item, "type", "category") or ("结构疑点" if origin == "issue" else "问题"))
            src = ("duplicate_id" if origin == "field" and "重复id" in type_.lower()
                   else "pending_field" if origin == "field" and item.get('category') == '待用户确认'
                   else origin)
            category = _category(type_, src)
            status = _status(item, src)
            priority, inferred = _priority(item, category, status)
            record_keys = list(dict.fromkeys(k for k in item.get("record_keys", []) or [] if k))
            if origin == 'finding' and category == '重复ID' and tuple(sorted(record_keys)) in mechanical_id_groups:
                continue
            sources = _refs(item, index)
            # A model finding must not duplicate the same mechanically detected
            # repeated-ID group merely because it uses different explanatory prose.
            key = ((category, tuple(sorted(record_keys))) if category == '重复ID' and record_keys
                   else (category, tuple(sorted(record_keys)), tuple((s["sheet"], s["coordinate"]) for s in sources),
                         str(_first(item, "reason", "text", "raw_id") or "")))
            if item.get('finding_key') and type_=='text_anomaly': key=(key,item['finding_key'])
            if key in seen: continue
            seen.add(key)
            title = _first(item, "title") or {
                "结构问题": "结构归属需确认", "重复ID": "测试点 ID 重复", "字段缺失": "测试点字段缺失",
                "描述矛盾": "描述存在矛盾", "重复内容": "测试意图可能重复", "疑似历史遗留": "疑似历史遗留",
                "待用户确认": "自定义标记（可选确认）",
            }.get(category, "发现问题")
            if src == "field" and category == "字段缺失": title = type_
            if category == "待用户确认" and str(item.get('reason') or '').startswith('待用户确认：G列有测试点说明'):
                title = '无 ID 的测试点说明（待确认）'
            reason = _first(item, "reason", "basis", "text")
            if not reason and category == "重复ID" and src == "duplicate_id":
                comparison=item.get('text_comparison_status')
                if comparison=='exact_same':
                    reason='同一 Testpoint ID 对应多条记录，所有非空描述逐字相同。该结果只证明标识与文本重复；仍需结合父级和适用条件判断是否为同一测试意图。'
                elif comparison=='different':
                    reason='同一 Testpoint ID 对应多条记录，但描述存在差异。请结合父级、测试对象和适用条件确认是否为不同测试意图误用了同一 ID；不自动判定必须改名。'
                elif comparison=='incomplete':
                    reason='同一 Testpoint ID 对应多条记录，至少一条描述为空，无法完成逐字文本对照。请用户结合父级和实际意图确认。'
                else:
                    reason='同一标识对应多条原始记录，请结合父级与适用条件确认是否允许。'
            reason = reason or ("同一标识对应多条原始记录，请确认是否允许" if category == "重复ID" else "请查看原文与来源")
            problems.append({
                "id": f"problem-{len(problems) + 1}", "origin": src, "category": category,
                "raw_type": type_, "title": str(title), "reason": str(reason),
                "status": status, "priority": priority, "priority_inferred": inferred,
                "record_keys": record_keys, "sources": sources,
                "questions": _first(item, "questions", "next_step", "missing_information"),
                "evidence": item.get("evidence") or [],
                "conditions_comparison": _first(item, "conditions_comparison", "condition_comparison"), "raw": item,
            })
    problems.sort(key=lambda x: (
        {"P1": 0, "P2": 1, "P3": 2}[x["priority"]],
        {"confirmed": 0, "suspected": 1, "pending": 2}[x["status"]],
        CATEGORY_ORDER.index(x["category"])))
    counts = {
        "total": len(problems),
        "by_priority": {p: sum(x["priority"] == p for x in problems) for p in ("P1", "P2", "P3")},
        "by_status": {v: sum(x["status"] == v for x in problems) for v in ("confirmed", "suspected", "pending")},
        "by_category": [{
            "name": c,
            "count": sum(x["category"] == c for x in problems),
            "confirmed": sum(x["category"] == c and x["status"] == "confirmed" for x in problems),
            "needs_review": sum(x["category"] == c and x["status"] != "confirmed" for x in problems),
        } for c in CATEGORY_ORDER if any(x["category"] == c for x in problems)],
    }
    return problems, counts


def _sheet_view(data):
    sheets = data.get("sheets") or []
    raw = data.get("source_sheet_cells")
    complete = isinstance(raw, list)
    if not complete:
        raw = [dict(
            sheet=a.get("sheet"), coordinate=(a.get("data") or {}).get("coordinate"), row=a.get("row"),
            column=(a.get("data") or {}).get("column"), value=(a.get("data") or {}).get("value"),
            formula=(a.get("data") or {}).get("formula")) for a in data.get("source_audit", []) or []]
    cells = []; seen = set()
    for c in raw:
        if not isinstance(c, dict): continue
        sheet = c.get("sheet"); coord = c.get("coordinate")
        if not sheet or not coord: continue
        key = (sheet, coord)
        if key in seen: continue
        seen.add(key)
        cells.append({k: c.get(k) for k in ("sheet", "coordinate", "row", "column", "value", "formula", "cache_state")})
    meta = []; names = set()
    for s in sheets:
        if not isinstance(s, dict): continue
        name = s.get("name")
        if name and name not in names:
            meta.append({"name": name, "state": s.get("state", "visible"), "max_row": s.get("max_row"),
                         "max_col": s.get("max_col"), "merges": s.get("merges") or []})
            names.add(name)
    for c in cells:
        if c["sheet"] not in names:
            meta.append({"name": c["sheet"], "state": "unknown", "max_row": None, "max_col": None, "merges": []})
            names.add(c["sheet"])
    return {
        "sheets": meta, "cells": cells, "complete": complete,
        "notice": ("完整工作簿的非空单元格，含非 Review 区域" if complete else
                   "仅包含来源审计单元格，无法还原全部工作表；需通过完整 Review 导出获得原表视图"),
    }


def adapt(data):
    if not isinstance(data,dict):raise ValueError('Report root must be an object')
    records=data.get('records')
    if records is None:
        records=[];seen={}
        for name in ('nodes','testpoints','reading_groups'):
            for item in data.get(name,[]) or []:
                key=item.get('record_key')
                if key and key in seen:
                    merged=seen[key]
                    for k,v in item.items():
                        if k in merged and merged[k]!=v:raise ValueError('Conflicting duplicate record: '+key)
                        merged[k]=v
                else:
                    value=dict(item);records.append(value)
                    if key:seen[key]=value
    if not isinstance(records,list):raise ValueError('records must be a list')
    idx={}
    for item in records:
        if not isinstance(item,dict):raise ValueError('Record must be an object')
        k=item.get('record_key')
        if k:
            if k in idx:raise ValueError('Duplicate record key: '+k)
            idx[k]=item
    augmented=[]
    for item in records:
        chain=[];seen={item.get('record_key')};p=item.get('parent_key')
        while p:
            if p in seen:raise ValueError('Cyclic parent chain')
            seen.add(p)
            if p not in idx:chain.append({'record_key':p,'label':'父引用未找到'});break
            r=idx[p];chain.insert(0,{'record_key':p,'label':r.get('raw_id') or r.get('text') or p});p=r.get('parent_key')
        augmented.append({**item,'display_parent_chain':chain})
    meta=data.get('corpus_metadata') or {};discovery=data.get('sheet_discovery') or meta.get('sheet_discovery') or {}
    findings=data.get('review_findings',data.get('findings',[])) or []
    if not isinstance(findings,list) or any(not isinstance(f,dict) for f in findings):raise ValueError('findings must be an array of objects')
    findings=[{**f,'display_sources':[ref for k in f.get('record_keys',[]) for ref in idx.get(k,{}).get('source_refs',[])]} for f in findings]
    raw_mode='review_findings' not in data and ('task_details' in data or str(data.get('schema_version','')).startswith('vfl-large/'))
    issues=list(data.get('issues') or [])
    for a in data.get('source_audit',[]) or []:
        if a.get('category') in ('unknown','unaudited'):
            issues.append({'type':'结构疑点','status':a['category'],'reason':a.get('reason') or '尚未归类',
                           'sheet':a.get('sheet'),'coordinate':(a.get('data') or {}).get('coordinate'),'source_evidence':a.get('data')})
        elif a.get('category') == 'auxiliary' and str(a.get('reason') or '').startswith('待用户确认：'):
            issues.append({'type':'待用户确认','status':'pending_review','priority':'P3',
                           'title':'自定义标记（无需阻断 Review）','reason':a['reason'],
                           'sheet':a.get('sheet'),'coordinate':(a.get('data') or {}).get('coordinate'),
                           'source_evidence':a.get('data')})
    field_issues=[];ids={};feature_ids={}
    def pending_fact(r, title, reason, type_='待用户确认'):
        """Only source-observable facts; no semantic inference about author intent."""
        refs=(r.get('source_refs') or [])[:1]  # B / D / F ID cell
        field_issues.append({'type':type_, 'category':'待用户确认',
                             'status':'pending_review', 'priority':'P3',
                             'title':title, 'reason':reason,
                             'record_keys':[r.get('record_key')], 'source_refs':refs})
    for r in records:
        role=r.get('role')
        if role == 'feature':
            raw_id = r.get('raw_id')
            if raw_id is not None and str(raw_id).strip():
                # Compare only formally parsed B/D IDs (not C/E-only notes).
                feature_ids.setdefault((r.get('level'),str(raw_id).strip()),[]).append(r)
            if not str(r.get('text') or '').strip():
                level_label=('一级' if r.get('level')==1 else '二级' if r.get('level')==2 else '同层级')
                pending_fact(r, level_label+' Feature 缺少配对描述（待确认）',
                             f'{level_label} Feature 的 ID/名称已填写，但同一行的配对描述为空；'
                             '是允许的写法，不属于结构错误。请用户按需确认或补充说明。')
            continue
        if role!='testpoint':continue
        if r.get('raw_id') is None or not str(r.get('raw_id')).strip():
            pending_fact(r, 'Testpoint 缺少配对 ID（待确认）',
                         '已确认的无 ID Testpoint 需要用户按需确认标识；不自动补写或否定其有效性。')
        else:ids.setdefault(str(r['raw_id']),[]).append(r)
        if not str(r.get('text') or '').strip():
            pending_fact(r, 'Testpoint 缺少配对描述（待确认）',
                         'F 列已填写 Testpoint ID/名称，但对应 G 列描述为空；'
                         '仍为正式 Testpoint，不属于布局错误。请用户按需补充说明。')
    duplicate=[]
    for key,rows in ids.items():
        if len(rows)<2:continue
        texts=[r.get('text') if isinstance(r.get('text'),str) and r.get('text').strip() else None for r in rows]
        if any(t is None for t in texts):
            same_text=None;text_status='incomplete'
        else:
            same_text=all(t==texts[0] for t in texts[1:])
            text_status='exact_same' if same_text else 'different'
        id_refs=[]
        members=[]
        for r in rows:
            refs=r.get('source_refs') or []
            first_ref=refs[0] if isinstance(refs,list) and refs else None
            if first_ref:id_refs.append(first_ref)
            members.append({'record_key':r.get('record_key'),'parent_key':r.get('parent_key'),
                            'source_refs':refs,'text_present':bool(isinstance(r.get('text'),str) and r.get('text').strip())})
        duplicate.append({'type':'重复ID（Testpoint，非语义重复）','raw_id':key,
            'record_keys':[r.get('record_key') for r in rows],
            'source_refs':id_refs or [ref for r in rows for ref in r.get('source_refs',[])],
            'members':members,'same_text_exact':same_text,'text_comparison_status':text_status,
            'same_parent':len({r.get('parent_key') for r in rows})==1})
    for (level, raw_id), rows in feature_ids.items():
        if len(rows)<2:continue
        # The first source ref from the baseline parser is the Feature ID
        # cell itself, not its optional descriptive cell.
        id_refs=[r['source_refs'][0] for r in rows if r.get('source_refs')]
        level_label=('一级' if level==1 else '二级' if level==2 else '同层级')
        duplicate.append({'type':'重复ID（Feature，非语义重复）',
                          'title':level_label+' Feature ID 重复',
                          'reason':f'{level_label} Feature 标识「{raw_id}」在 {len(rows)} 条源记录中重复出现。仅报告标识重复；不据此断定业务内容重复，是否有意复用请用户确认。',
                          'raw_id':raw_id,'feature_level':level,
                          'record_keys':[r.get('record_key') for r in rows],
                          'source_refs':id_refs})
    descendant=Counter()
    for t in augmented:
        if t.get('role')=='testpoint' and t.get('role_status')=='confirmed':
            descendant.update(p['record_key'] for p in t['display_parent_chain'])
    branches=[]
    for r in augmented:
        if r.get('role')=='feature':
            key=r.get('record_key')
            n=descendant[key]
            branches.append({**r,'descendant_confirmed_testpoints':n})
            if r.get('role_status')=='confirmed' and n==0:
                # This is a structural count, not a claim that the feature is invalid.
                # Unconfirmed G-only author notes are NOT counted as confirmed TPs.
                level_label=('一级' if r.get('level')==1 else '二级' if r.get('level')==2 else '同层级')
                pending_fact(r, level_label+' Feature 暂无已确认下属 Testpoint（待确认）',
                             'Python 沿已解析的父级树统计到 0 条已确认的下属 Testpoint。'
                             '这不证明不存在未填 ID 的测试说明，也不据描述用词推断 Feature 与 Testpoint 写反。'
                             '请用户确认该分支是否暂未拆分测试点或存在遗漏。')
    groups=[r for r in augmented if r.get('role')=='reading_group']
    summary=data.get('summary')
    if summary is None and 'testpoint_count' in data:
        summary={k:data.get(k) for k in ('testpoint_count','feature_levels','confirmed_counts','unique_nonempty_testpoint_ids','no_id_testpoints','lifecycle_counts','candidate_or_unknown_records','uncertain_parent_records','unknown_or_unaudited_cells')}
    overview={'source':data.get('source'),'sheet_discovery':discovery or None,'summary':summary,
              'review_summary':data.get('review_summary'),'source_integrity':data.get('source_integrity'),
              'rules_integrity':data.get('rules_integrity'),'scope_notice':data.get('scope_notice'),
              'capture':data.get('capture'),'cross_index':data.get('cross_index'),
              're_review':data.get('re_review'),'limits':data.get('limits')}
    views={'findings':findings,'issues':issues,'fields':field_issues+duplicate,
        'proposals':data.get('completion_proposals') or [],'hierarchy':branches+groups,'records':augmented,
        'headers':discovery.get('header_checks',data.get('header_checks',[])) or [],
        'requirements':(data.get('requirements') or [])+(data.get('requirement_mappings') or []),
        'changes':data.get('changes',data.get('change_set',[])) or [],
        'tasks':data.get('task_details') or [],'audit':data.get('source_audit',data.get('cell_audit',[])) or [],'overview':[overview]}
    known={'records','nodes','testpoints','reading_groups','review_findings','issues','completion_proposals','header_checks','requirements','requirement_mappings','changes','change_set','task_details','source_audit','cell_audit','source','sheet_discovery','summary','review_summary','source_integrity','rules_integrity','scope_notice','capture','cross_index','re_review','limits','sheets','source_sheet_cells'}
    if 'review_findings' not in data:known.add('findings')
    views['additional']=[{k:v for k,v in data.items() if k not in known}]
    for name,value in views.items():
        if isinstance(value,dict):views[name]=[value]
        elif not isinstance(value,list):raise ValueError('Invalid report list: '+name)
    problems,problem_counts=_problems(findings,issues,field_issues+duplicate,idx)
    return {'original':data,'views':views,'problems':problems,'problem_counts':problem_counts,
        'sheet_view':_sheet_view(data),'raw_findings':raw_mode,
        'review_status':(data.get('review_summary') or {}).get('status') or ('complete_in_declared_scope' if data.get('declared_review_complete') else 'not_confirmed'),
        'testpoint_count':(summary or {}).get('testpoint_count', (summary or {}).get('explicit_testpoints')),
        'involved_unique_records':len({k for f in findings for k in f.get('record_keys',[])}),'duplicate_id_groups':len(duplicate),'finding_records':len(findings)}


def asset(name):
    import zipfile
    if hasattr(__loader__,'archive'):
        with zipfile.ZipFile(__loader__.archive) as z:return z.read('assets/'+name).decode('utf-8')
    return (Path(__file__).resolve().parents[1]/'assets'/name).read_text(encoding='utf-8')


def page_html(model,link='',session=None,nonce=None):
    template=asset('report.html')
    payload=json.dumps(model,ensure_ascii=False,separators=(',',':')).replace('&','\\u0026').replace('<','\\u003c').replace('>','\\u003e')
    template=template.replace('__DESK_CSS__',asset('desk.css'))
    template=template.replace('__DESK_JS__',asset('desk.js'))
    nav=asset('navigate.js').replace('__VFL_SESSION__',json.dumps(session,ensure_ascii=True).replace('<',r'\u003c'))
    template=template.replace('__NAV_JS__',nav)
    if nonce:
        template=template.replace('<script>',f'<script nonce="{nonce}">')
    return template.replace('__NAV_LINK__',link).replace('__VFL_DATA__',payload)


def portable(output,data):
    """Bundle the reviewed runtime, never an executable command from workbook data."""
    import zipfile,io
    root=Path(__file__).resolve().parent
    dest=output.parent
    archive=io.BytesIO()
    with zipfile.ZipFile(archive,'w') as z:
        def put(key,value):
            z.writestr(zipfile.ZipInfo(key),value,compress_type=zipfile.ZIP_DEFLATED)
        for name in ['render_html.py','vfl_win_excel.py','vfl_navigate.py','vfl_open.py']:
            put(name,(root/name).read_bytes())
        put('__main__.py','''import sys
if sys.argv[1:2]==['--serve']:
    from vfl_open import worker
    sys.exit(worker())
if sys.argv[1:]==['--auto']:
    from vfl_open import portable_demo
    sys.exit(portable_demo())
from vfl_navigate import main
sys.exit(main())
''')
        for name in ('report.html','desk.js','desk.css','navigate.js'):
            put('assets/'+name,asset(name))
    parts=[('VFL-Excel.pyz',archive.getvalue()),('Open-VFL.cmd',asset('Open-VFL.cmd').replace('\n','\r\n').encode('ascii'))]
    report=dest/'review.json'
    if report.is_symlink():return False
    if not report.exists():
        parts.insert(0,('review.json',json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()))
    elif json.loads(report.read_text(encoding='utf-8-sig'))!=data:return False
    for name,body in parts:
        path=dest/name
        if path.is_symlink():return False
        if path.exists():
            if path.read_bytes()!=body:return False
            continue
        with path.open('xb') as f:f.write(body)
    return True


def render(data,output):
    model=adapt(data);output=Path(output)
    link=''
    if output.suffix.lower()=='.html' and model['problems']:
        output.parent.mkdir(parents=True,exist_ok=True)
        from vfl_locator import locator
        if locator(model,output):
            link='<a id="d-xlsx" class="desk-link" href="VFL-locations.xlsx" download title="与原 VFL 放在同一目录，在 Excel 中点地址直达">Excel 定位清单 ↗</a>'
    page=page_html(model,link)
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(page,encoding='utf-8')
    check=validate(output)
    result={'html':str(output.resolve()),'validation':check,'browser_open':'not_requested'}
    if output.name=='review.html' and isinstance(data.get('source'),dict) and data['source'].get('sha256') and model['problems']:
        try:
            if portable(output,data):result['excel_launcher']=str(output.with_name('Open-VFL.cmd').resolve())
        except (OSError,ValueError):
            result['excel_warning']='启动器未生成，仍可使用离线 HTML。'
    return result


def validate(path):
    page=Path(path).read_text(encoding='utf-8')
    match=re.search(r'<script type="application/json" id="data">(.*?)</script>',page,re.S)
    if not match:raise ValueError('Missing embedded report data')
    model=json.loads(match[1]);expected=adapt(model['original'])
    if model!=expected:raise ValueError('Embedded report data mismatch')
    if len(model['problems'])!=model['problem_counts']['total']:raise ValueError('Problem count mismatch')
    known_sheets={s['name'] for s in model['sheet_view']['sheets']}
    if model['sheet_view']['complete']:
        invalid=[(r['sheet'],r['coordinate']) for p in model['problems'] for r in p['sources']
                 if r['sheet'] not in known_sheets or not re.fullmatch(r'[A-Z]+[1-9][0-9]*',r['coordinate'])]
        if invalid:raise ValueError('Problem source references invalid: '+str(invalid[:5]))
    # A missing/blank source cell is a legitimate target (e.g. missing F ID).
    return {'status':'passed','records':len(model['views']['records']),'findings':len(model['views']['findings']),
            'checks':['JSON round-trip','view mapping','source and finding counts'],'problem_count':len(model['problems']),'source_cells':len(model['sheet_view']['cells']),
            'browser_interaction':'not_checked'}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('input');p.add_argument('output',nargs='?')
    p.add_argument('--open',action='store_true');p.add_argument('--check-only',action='store_true');a=p.parse_args(argv)
    try:
        if a.check_only:result=validate(a.input)
        else:
            if not a.output:raise ValueError('output HTML path required')
            if Path(a.input).resolve()==Path(a.output).resolve():raise ValueError('Input JSON must not be overwritten')
            result=render(json.loads(Path(a.input).read_text(encoding='utf-8')),a.output)
            if a.open:
                try:result['browser_open']='request_sent' if webbrowser.open(Path(a.output).resolve().as_uri()) else 'request_failed_or_no_desktop'
                except Exception as e:result['browser_open']='request_failed: '+str(e)
        print(json.dumps(result,ensure_ascii=False));return 0
    except (ValueError,KeyError,OSError,TypeError) as e:
        print(json.dumps({'error':str(e)},ensure_ascii=False),file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
