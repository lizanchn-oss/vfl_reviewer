"""Inject one invalid status against a blank G cell, with otherwise identical synthetic answers."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import sys,json
import test_native_064 as h
from test_batch_060 import fixture
from vfl_data import file_hash,write_json
from vfl_diagnose import replay


def compare(baseline,examples=None):
    output={}
    with TemporaryDirectory() as temp:
        root=Path(temp)
        source=root/'sample.xlsx'
        def change(sheet):
            sheet['G8'].value=None
        fixture(source,24,change)
        sha=file_hash(source)
        with ZipFile(baseline) as f:
            f.extractall(root/'prior')
        for label,script in [('0.8.0',root/'prior/vfl-workflow/scripts/vfl_native.py'),('0.8.1',h.SCRIPT)]:
            run=root/label
            extra=[]
            fault=None
            attempts=[]
            for _ in range(30):
                r=json.loads(h.execute(script,'--run',run,'--host','codeagent','--source',source,
                                       '--chunk','32',*extra).stdout)
                if r['action']=='finished':break
                assert r['action']=='delegate'
                if r['phase']=='probe':
                    h.simulate(h.assignments(r)[0],'probe')
                    continue
                extra=['--returned',str(r['wave'])]
                for f in h.assignments(r):
                    doc=h.read(f['request'])
                    empty={x[0] for x in doc['records'] if not x[4].strip()}
                    for c in f['checkpoints']:
                        units=doc['units'][c['first']-1:c['last']]
                        issues=[]
                        marks=[]
                        for j,(u,*keys) in enumerate(units,1):
                            if doc['kind']=='local' and keys[0] in empty:
                                issues.append([j,'T','S' if fault is None else 'P','合成异常，需核实缺失正文'])
                                fault=u
                                marks.append('!')
                            else:
                                marks.append('.')
                            if r['phase']=='review':
                                attempts.append(u)
                        write_json(c['reply'],dict(batch=c['batch'],issues=issues,**({'marks':''.join(marks)} if label=='0.8.0' else {'done':[[1,len(units)]]})))
            assert fault and r['action']=='finished' and r['all_scheduled_reviewed']
            before={p:file_hash(p) for p in run.rglob('*') if p.is_file()}
            result=replay(run,False)
            assert result['errors']=={'EMPTY_EVIDENCE':1},result
            assert before=={p:file_hash(p) for p in run.rglob('*') if p.is_file()}
            assert sha==file_hash(source)
            if examples:
                # Keep only synthetic data necessary for diagnosis, never a real user RUN.
                import shutil
                sample=examples/label
                sample.mkdir(parents=True,exist_ok=False)
                shutil.copyfile(run/'state.sqlite3',sample/'state.sqlite3')
                for reply in (run/'native').glob('*/*.reply.json'):
                    dest=sample/reply.relative_to(run)
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(reply,dest)
                assert replay(sample)==result
            output[label]=dict(repeated_review_units=len(attempts)-len(set(attempts)),
                    initial_review_units=len(set(attempts)),retry_packets=r['native']['performance']['retry_packets'],
                    replay=result,unchanged=True,source_sha256=sha)
        assert output['0.8.1']['repeated_review_units']==1
        assert output['0.8.0']['repeated_review_units']==1
        assert output['0.8.0']['initial_review_units']==output['0.8.1']['initial_review_units']
    return output


if __name__=='__main__':
    print(json.dumps(compare(Path(sys.argv[1]),Path(sys.argv[2]) if len(sys.argv)>2 else None),ensure_ascii=False,indent=2))
