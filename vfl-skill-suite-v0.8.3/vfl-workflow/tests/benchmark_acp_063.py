"""Stress persistent ACP transport and a real on-disk queue. No actual OpenCode/model."""
from tempfile import TemporaryDirectory
import subprocess, json, sys, os
from pathlib import Path
from time import monotonic
from openpyxl import Workbook
from test_acp_062 import install
import hashlib
from vfl_data import file_hash
from vfl_excel import BASE


def benchmark(profile,mode):
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        cmd=install(root)
        source=root/'source.xlsx'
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
        wf=root/'.opencode/skills/vfl-workflow'
        start=monotonic()
        opt=['--limit','0','--transport','acp']
        if profile!='16k':
            opt+=['--profile',str(wf/'assets'/('glm-200k-'+profile+'.json'))]
        proc=subprocess.run(cmd+opt,cwd=root,capture_output=True,env={**os.environ,'ACP_TEST':mode},timeout=240)
        assert proc.returncode==0,proc.stdout[:500]
        summary=json.loads(proc.stdout)
        out=root/'run/report'
        turns=[json.loads(line) for line in (out/'acp-turns.jsonl').read_text().splitlines()]
        work=[t for t in turns if t['kind'] in ('local','pair')]
        assert summary['worker_processes']==1
        assert len(work)==summary['calls']==summary['batches']['done']
        assert len(set(t['batch'] for t in work))==len(work)
        assert len(set(t['session_hash'] for t in turns))==summary['sessions_started']
        assert summary['all_scheduled_reviewed'] and file_hash(source)==sha
        assert not summary['declared_review_complete'] and summary['retrieval_limits']>0
        assert summary['acp']['sample_total']==summary['acp']['sample_done']>0
        assert summary['acp']['differences']==0
        assert max(t['turn'] for t in work)<=6
        h=hashlib.sha256()
        seen=set()
        for line in (out/'coverage.jsonl').read_text().splitlines():
            u=json.loads(line)
            assert u['state']=='done' and u['unit'] not in seen
            h.update(json.dumps([u['unit'],*u['keys']],separators=(',',':')).encode())
            seen.add(u['unit'])
        stats=summary['recall']
        assert stats['base_unit_sha256']=='97563f104f7291b3b694dec315ca445580ba0bdcbfc1976ae7edc209dbf98f58'
        assert len(seen)==5123+40052+stats['added_pairs']
        assert stats['added_batches']*20<=stats['base_pair_batches']
        metrics=json.loads((out/'retrieval-coverage.json').read_text())
        metrics.pop('preview')
        assert metrics['reviewed_pairs']==len(seen)-5123
        return dict(retrieval=metrics,rows=5000,profile=profile,usage=mode or 'simulated',model_called=False,
            real_opencode=False,unit_hash=h.hexdigest(),input_unchanged=True,
            simulated_seconds=round(monotonic()-start,3),
            local_turns=sum(t['kind']=='local' for t in work),pair_turns=sum(t['kind']=='pair' for t in work),
            max_turns=max(t['turn'] for t in work),peak_payload_bytes=max(t['input_bytes'] for t in work),
            **{k:summary[k] for k in ('worker_processes','probe_calls','process_prompts','sessions_started',
                     'acp','coverage','retrieval_limits','declared_review_complete')})


if __name__=='__main__':
    baseline=None
    for name,mode in [('16k',''),('16k','no-usage'),('24k',''),('32k','')]:
        result=benchmark(name,mode)
        if not baseline:
            baseline=result['unit_hash']
        assert baseline==result['unit_hash']
        print(json.dumps(result),flush=True)
