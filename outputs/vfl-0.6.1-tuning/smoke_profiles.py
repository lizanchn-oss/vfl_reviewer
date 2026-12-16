"""Stress independent processes and a real on-disk queue. No actual OpenCode/model."""
from tempfile import TemporaryDirectory
import subprocess, json, sys, os
from pathlib import Path
from time import monotonic
from openpyxl import Workbook
folder=Path(__file__).resolve().parent
sys.path.insert(0,str(Path(sys.argv[1]).resolve()/'vfl-workflow/tests'))
from test_opencode_061 import fake_exe, ROOT
from vfl_data import file_hash
from vfl_excel import BASE


def benchmark(budget):
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        exe=fake_exe(root)
        source=root/'fixture.xlsx'
        book=Workbook()
        sheet=book.active
        sheet.title='vmm_planner'
        for row in BASE:
            sheet.append(row)
        sheet.append([None,'FL_MAIN','接口功能'])
        for i in range(4997):
            obj=f'port_{i//40:04d}'
            text=f'if cfg=0 then {obj} '+('accept' if i%2 else 'reject')+' transaction; 检查返回数据'
            sheet.append([None,None,None,'FL_'+obj if i%40==0 else None,obj if i%40==0 else None,'TP_'+str(i),text])
        book.save(source)
        sha=file_hash(source)
        env={**os.environ,'FAKE_MODE':''}
        proc=subprocess.run([sys.executable,'-B',str(ROOT/'install_opencode.py'),'--project','.',
                             '--exe',str(exe)],cwd=root,capture_output=True,env=env,check=True)
        wf=root/'.opencode/skills/vfl-workflow'
        cmd=[sys.executable,'-B',str(wf/'scripts/vfl_opencode.py'),'review','--run','test',
             '--exe',str(exe),'--model','internal/test']
        start=monotonic()
        def submit(*opts):
            proc=subprocess.run(cmd+list(opts),cwd=root,capture_output=True,env=env,timeout=300)
            assert proc.returncode==0,proc.stdout[:300]
            return json.loads(proc.stdout)
        first=submit('--source',str(source),'--profile',str(folder/('profile-'+budget+'.json')),'--limit','2')
        assert first['batches']['done']==2
        last=submit('--limit','0')
        if budget=='16k':
            cmd=[sys.executable,str(folder/'preview.py'),'--workflow',str(wf),'--run',str(root/'test')]
            print(subprocess.check_output(cmd,text=True),file=sys.stderr)
        out=root/'test/report'
        sessions=[json.loads(line) for line in (out/'cli-sessions.jsonl').read_text().splitlines()]
        jobs=[s for s in sessions if s['batch']!='probe']
        assert len(sessions)==len({s['hash'] for s in sessions})==len(jobs)+4
        assert len(jobs)==len({s['batch'] for s in jobs})==last['batches']['done']
        assert last['all_scheduled_reviewed'] and sha==file_hash(source)
        return dict(rows=5000,simulator=True,real_opencode=False,model_called=False,source_unchanged=True,
                    seconds=round(monotonic()-start,3),distinct_session_ids=len(sessions),probes=4,
                    batches=len(jobs),resumed_after=2,peak_stdin_bytes=max(s['stdin_bytes'] for s in jobs),
                    coverage=last['coverage'],retrieval_limits=last['retrieval_limits'],
                    declared_review_complete=last['declared_review_complete'])


if __name__=='__main__':
    results=[]
    for budget in ('16k','24k','32k'):
        data=benchmark(budget)
        data['profile']=budget
        results.append(data)
        print(budget,data['batches'],data['distinct_session_ids'],flush=True)
    (folder/'smoke-results.json').write_text(json.dumps(results,indent=2)+chr(10))
