#!/usr/bin/env python3
"""Default Excel front door for every file size. Interpretation still needs evidence."""
import argparse
import json
import sys
from pathlib import Path
from vfl_data import connect, ingest, inspect, get, put, guard, cell, normalize, import_corpus, write_json
from vfl_jobs import export_report

BASE = [['hvp plan memsys','feature','skip','feature','skip','feature','skip'],
        ['plan',None,'Feature discrption特性描述',None,'Subfeature discrption子特性描述',None,'Testpoint description测试点说明']]
COLS={'l1_id':'B','l1_text':'C','l2_id':'D','l2_text':'E','tp_id':'F','tp_text':'G'}


def discover(db):
    sheets=inspect(db)['sheets'];checks=[];regions=[];candidates=[]
    for sheet in sheets:
        name=sheet['name']; diffs=[]
        for row in (1,2):
            for col in range(1,7):
                coord=chr(65+col)+str(row);c=cell(db,name,coord);value=c['value'] if c else None
                expected=BASE[row-1][col]
                diffs.append({'sheet':name,'coordinate':coord,'expected':expected,'actual':value,
                              'exact_match':value==expected,'formula':c.get('formula') if c else None})
        checks.extend(diffs)
        # Search all populated rows; no first-sheet / first-N-row assumption.
        rows={}
        for item in db.execute('SELECT row,col,data FROM cells WHERE sheet=? AND col<=7 ORDER BY row,col',(name,)):
            c=json.loads(item['data']);rows.setdefault(item['row'],{})[item['col']]=c
        found=[]
        for number,values in rows.items():
            norm=lambda c: str(c.get('value') or '').casefold().replace(' ','').replace('\n','') if c and c.get('formula') is None else ''
            c=norm(values.get(3));e=norm(values.get(5));g=norm(values.get(7))
            if ('feature' in c or '特性描述' in c) and ('subfeature' in e or '子特性描述' in e) and ('testpoint' in g or '测试点' in g):
                found.append(number)
        for i,row in enumerate(found):
            start=row-1 if row>1 and all(str(rows.get(row-1,{}).get(n,{}).get('value') or '').casefold()=='feature' for n in (2,4,6)) else row
            # H+ data never extends the VFL Review region. Only A–G determine the last structural row.
            end=found[i+1]-2 if i+1<len(found) else max(rows,default=row)
            # Repeated headers are separate candidates, never silently inherit across them.
            regions.append({'sheet':name,'start_row':start,'end_row':max(row,end),'columns':COLS.copy(),'field_columns':{},
                'row_overrides':{str(n):{'kind':'auxiliary','reason':'候选表头；须核实'} for n in range(start,row+1)}})
        candidates.append({'sheet':name,'hidden_state':sheet['state'],'preferred_name':name=='vmm_planner',
                           'candidate_header_rows':found,'status':'candidate' if found or name=='vmm_planner' else 'unconfirmed',
                           'reason':'名称或内容候选需模型核查；无命中不证明不存在其他布局'})
    result={'status':'尚未确认','all_sheets':[s['name'] for s in sheets],
        'has_vmm_planner':any(s['name']=='vmm_planner' for s in sheets),'candidates':candidates,
        'scan_scope':'只依据 A–G 识别 VFL 内容；H 列及以后均不参与定位、映射或 Review，仅保存在只读原表中',
        'header_checks':checks}
    mapping={'source_sha256':get(db,'source')['sha256'],'confirmed':False,'basis':'',
             'sheet_discovery':result,'regions':regions}
    with db:put(db,'sheet_discovery',result)
    return result,mapping


def prepare(source,run):
    result=ingest(source,run)
    with connect(run) as db:
        guard(db,run);discovery,mapping=discover(db)
        write_json(Path(run)/'sheet_discovery.json',discovery)
        write_json(Path(run)/'mapping.draft.json',mapping)
        write_json(Path(run)/'source_catalog.json',inspect(db))
    return {**result,'discovery':str(Path(run)/'sheet_discovery.json'),'mapping_draft':str(Path(run)/'mapping.draft.json'),
            'next':'Read discovery and bounded source windows. Confirm mapping with evidence before parse; draft is not an accepted layout.'}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',required=True)
    sub=p.add_subparsers(dest='command',required=True)
    q=sub.add_parser('prepare');q.add_argument('source')
    q=sub.add_parser('inspect');q.add_argument('--sheet');q.add_argument('--start',type=int,default=1);q.add_argument('--end',type=int,default=12);q.add_argument('--out',required=True)
    sub.add_parser('discover')
    q=sub.add_parser('parse');q.add_argument('--mapping',required=True)
    q=sub.add_parser('export');q.add_argument('--directory',required=True)
    a=p.parse_args(argv)
    try:
        if a.command=='prepare':result=prepare(a.source,a.run)
        else:
            with connect(a.run) as db:
                guard(db,a.run)
                if a.command=='inspect':
                    detail=inspect(db,a.sheet,a.start,a.end)
                    if a.sheet:detail['cells']=[c for c in detail['cells'] if c['column']<=7]
                    write_json(a.out,detail);result={'output':a.out,'scope':'A–G structural cells only; H+ excluded'}
                elif a.command=='discover':
                    d,m=discover(db);write_json(Path(a.run)/'sheet_discovery.json',d);write_json(Path(a.run)/'mapping.draft.json',m)
                    result={'discovery':str(Path(a.run)/'sheet_discovery.json'),'mapping_draft':str(Path(a.run)/'mapping.draft.json')}
                elif a.command=='parse':
                    mapping=json.loads(Path(a.mapping).read_text(encoding='utf-8'))
                    corpus=normalize(db,mapping)
                    corpus['sheet_discovery']=mapping.get('sheet_discovery',get(db,'sheet_discovery'))
                    imported=import_corpus(db,corpus);write_json(Path(a.run)/'corpus.json',corpus)
                    result={**imported,**export_report(db,a.run,Path(a.run)/'report')}
                else:result=export_report(db,a.run,a.directory)
        print(json.dumps(result,ensure_ascii=False));return 0
    except (ValueError,KeyError,OSError,json.JSONDecodeError) as exc:
        print(json.dumps({'error':str(exc),'next':'Keep source intact; inspect the error and protocol. Do not bypass validation with an ad-hoc parser.'},ensure_ascii=False),file=sys.stderr);return 2

if __name__=='__main__':sys.exit(main())
