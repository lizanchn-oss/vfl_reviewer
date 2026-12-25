"""Controlled retrieval comparisons. Planted pairs measure scheduling, never model accuracy."""
from contextlib import closing
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from openpyxl import Workbook
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import vfl_batch as api
import vfl_batch_store as store
from vfl_excel import BASE
from vfl_jobs import export_report
from vfl_data import connect, get, load_records, file_hash, write_json
from vfl_packets import compact_records, candidate_units
from render_html import render

PROFILE=json.loads((Path(__file__).resolve().parents[1]/'assets/glm-200k-16k.json').read_text())

def build(path,n=40,conflict=9,duplicate=15):
    w=Workbook()
    s=w.active
    s.title='vmm_planner'
    for row in BASE:
        s.append(row)
    s.append([None,'FL_MAIN','接口功能'])
    targets={}
    for i in range(n):
        j=i%40
        obj=f'port_{i//40:04d}'
        offset=conflict if j==39 else duplicate if j==38 else None
        value=offset if offset is not None else j
        if offset is not None:
            targets[(f'TP_{i-j+offset}',f'TP_{i}')]='conflict' if j==39 else 'duplicate'
        if j<20:
            text=f'if cfg={value} then {obj} response_code=0x00; check the transaction response'
        else:
            code='0x00' if j==38 and duplicate is not None else '0xFF'
            text=f'当 cfg={value} 时，检查端口 {obj} 的应答字段 response_code={code}，确认返回数据'
        s.append([None,None,None,'FL_'+obj if j==0 else None,obj if j==0 else None,
                  'TP_'+str(i),text,'PRIVATE_H'])
    s.freeze_panes='B3'
    for col in 'BCDEFG':
        s.column_dimensions[col].width=80 if col=='G' else 19
    w.save(path)
    return targets

def experiment(path,n,conflict,duplicate,demo=None):
    targets=build(path,n,conflict,duplicate)
    sha=file_hash(path)
    with TemporaryDirectory() as temp:
        run=Path(temp)/'run'
        assert store.prepare(run,path)['auto_core_layout_confirmed']
        with closing(connect(run)) as db:
            store.plan(db,run,PROFILE)
            cfg=store.verify(db,run)
            stats=cfg['recall']
            rec=compact_records(load_records(db))
            byid={r['raw_id']:k for k,r in rec.items()}
            goals={tuple(sorted(byid[x] for x in ab)):kind for ab,kind in targets.items()}
            original,_,_=candidate_units(rec,None)
            actual=list(map(tuple,db.execute('SELECT id,a,b FROM links ORDER BY rowid')))
            assert actual[:len(original)]==original
            base={(a,b) for _,a,b in original}
            planned={(a,b) for _,a,b in actual}
            assert len(actual)==len(planned)
            assert stats['added_batches']*20<=stats['base_pair_batches']
            assert sha==file_hash(path)
            out=dict(rows=n+3,baseline_pairs=len(base),planned_pairs=len(planned),
                     base_batches=stats['base_batches'],planned_batches=stats['planned_batches'],
                     added_pct=stats['added_pct'],waiting=stats['unassigned_high_risk'],
                     sample_pairs=stats['sample_pairs'],high_risk=stats['high_risk'])
            for kind in ('duplicate','conflict'):
                g={k for k,v in goals.items() if v==kind}
                if g:
                    out[kind]=dict(planted=len(g),base=len(base&g),now=len(planned&g))
                    if n==40:
                        out[kind]['source_rows']=[4+int(x.split('_')[1]) for x in next(k for k,v in targets.items() if v==kind)]
            if demo:
                while item:=store.job(db,cfg):
                    ans=dict(batch=item['id'],ok=[],issues=[])
                    for u,*keys in item['view']['units']:
                        kind=goals.get(tuple(keys))
                        if not kind:
                            ans['ok'].append(u)
                        else:
                            msg=('相同 cfg 下 response_code 要求 0x00 与 0xFF，请核对适用条件。' if kind=='conflict'
                                 else '相同 cfg 下两种描述均检查 response_code 为 0x00，请核对是否有不同意图。')
                            ans['issues'].append(dict(unit=u,refs=keys,type=kind,status='suspected',reason='【合成回执】'+msg))
                    store.submit(db,cfg,ans,'simulation')
                export_report(db,run,demo)
                api.audit_files(db,demo)
                f=demo/'review.json'
                report=json.loads(f.read_text(encoding='utf-8').replace(str(path.resolve()),path.name).replace(str(run.resolve()),'demo'))
                report['source']['file_name']=path.name+' · 合成样表与模拟回执 · 未调用模型'
                report['review_summary']['simulation']=True
                write_json(f,report)
                render(report,demo/'review.html')
                assert len(report['findings'])==len(goals)
            return out

def main(dest):
    data=dict(model_called=False,profile='glm-200k-16k',small=[])
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/'test.xlsx'
        for pos in (0,4,9,12,15,19):
            for kind in ('conflict','duplicate'):
                case=experiment(path,40,pos if kind=='conflict' else None,pos if kind=='duplicate' else None)
                data['small'].append(case)
        data['large']=experiment(path,4997,9,15)
    data['summary']={kind:{k:sum(case[kind][k] for case in data['small'] if kind in case)
                          for k in ('planted','base','now')} for kind in ('conflict','duplicate')}
    if dest:
        dest.mkdir(parents=True,exist_ok=True)
        data['demo']=experiment(dest/'RECALL.xlsx',40,9,15,dest/'recall-report')
    print(json.dumps(data,ensure_ascii=False,indent=2))

if __name__=='__main__':
    main(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None)
