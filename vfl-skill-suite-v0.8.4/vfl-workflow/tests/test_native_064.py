"""Exercise the shipped file protocol in a process with no host binaries or third-party modules."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_batch_060 import fixture
from vfl_data import file_hash, js

ROOT=Path(__file__).resolve().parents[2]
SCRIPT=ROOT/'vfl-workflow/scripts/vfl_native.py'


def execute(script,*args,check=True):
    proc=subprocess.run([sys.executable,'-S','-B',script,*args],env={**os.environ,'PATH':'','PYTHONPATH':'','VFL_OPEN_REPORT':'never'},
                        capture_output=True,encoding='utf-8',timeout=120)
    if check and proc.returncode:
        raise RuntimeError(proc.stderr[:400]+proc.stdout[:400])
    return proc


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def assignments(result):
    return [f for task in result['tasks'] for f in read(task)['files']]


def simulate(spec,phase,flag=False):
    body=read(spec['request'])
    assert body['batch']==spec['batch']
    assert 'PRIVATE_H' not in js(body) and 'PRIVATE_A' not in js(body)
    if 'checkpoints' in spec:
        for i,c in enumerate(spec['checkpoints']):
            n=c['last']-c['first']+1
            issue=flag and i==0
            answer=dict(batch=c['batch'],marks=('!' if issue else '.')+'.'*(n-1),
                        issues=[[1,'T','S','模拟分歧']] if issue else [])
            Path(c['reply']).write_text(js(answer),encoding='utf-8')
        return
    ans=dict(batch=body['batch'],ok=[],issues=[])
    for i,(u,*keys) in enumerate(body['units']):
        if phase=='probe' and 'R000002' in keys:
            ans['issues'].append(dict(unit=u,type='conflict',status='definite',refs=keys,reason='模拟同模式相反预期'))
        elif i==0 and flag:
            ans['issues'].append(dict(unit=u,type='text_anomaly',status='suspected',refs=keys,reason='模拟分歧'))
        else:
            ans['ok'].append(u)
    Path(spec['reply']).write_text(js(ans),encoding='utf-8')


def stable(r):
    # A fresh sample and its human-readable rendering change even on a retry.
    return {k:v for k,v in r.items() if k not in ('decision','user_update','memory')}


class Native(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(prefix='vfl 064 任务 ')
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.src=self.root/'原始 VFL.xlsx'
        fixture(self.src,10)
        self.run=self.root/'评审 一'
        self.host='codeagent'
        self.script=SCRIPT
        self.current_wave=None

    def step(self,*args,fail=False):
        if self.current_wave and not args:
            args=('--returned',str(self.current_wave))
        proc=execute(self.script,'--run',self.run,'--host',self.host,'--level','deep','--delivery','sync',*args,check=False)
        self.assertEqual(proc.returncode,2 if fail else 0,proc.stderr+proc.stdout[:200])
        self.assertNotIn('PRIVATE_H',proc.stdout)
        self.assertNotIn('DMA_CTRL',proc.stdout)
        value=json.loads(proc.stdout)
        if value.get('wave') and value['action']=='delegate':
            self.current_wave=value['wave']
        return value

    def ready(self):
        r=self.step('--source',self.src)
        self.assertEqual(r['phase'],'probe')
        self.assertFalse(self.run.exists())
        if self.host=='codeagent':
            self.assertEqual(len(r['task_args']),len(r['tasks']))
            a=r['task_args'][0]
            self.assertEqual(set(a),{'description','prompt','subagent_type'})
            self.assertEqual(a['subagent_type'],'general')
            self.assertIn(js(r['tasks'][0]),a['prompt'])
        else:
            self.assertNotIn('task_args',r)
        self.assertEqual(stable(r),stable(self.step('--probe')))
        simulate(assignments(r)[0],'probe')
        self.assertEqual(self.step('--probe')['action'],'probe_passed')

    def finish(self,r,flag=False):
        rounds=0
        while r['action']=='delegate':
            self.assertLessEqual(len(r['tasks']),2)
            for spec in reversed(assignments(r)):
                simulate(spec,r['phase'],flag and r['phase']=='audit')
            rounds+=1
            self.assertLess(rounds,100)
            r=self.step()
        self.assertEqual(r['action'],'finished')
        self.assertTrue(r['all_scheduled_reviewed'])
        self.assertEqual(r['native']['sample_done'],r['native']['sample_total'])
        return r

    def test_install_without_vendor_cli(self):
        target=self.root/'skills'
        args=[ROOT/'install.py','--skills-dir',target]
        execute(*args,'--check')
        self.assertFalse(target.exists())
        execute(*args)
        self.assertEqual(len(list(target.glob('*/SKILL.md'))),5)
        self.assertFalse((target/'vfl-workflow/tests').exists())
        self.assertNotEqual(execute(*args,check=False).returncode,0)
        self.script=target/'vfl-workflow/scripts/vfl_native.py'
        before=file_hash(self.src)
        self.ready()
        r=self.finish(self.step('--source',self.src))
        self.assertEqual(r['native']['host'],'codeagent')
        self.assertEqual(file_hash(self.src),before)
        self.assertEqual(r['native']['differences'],0)
        self.assertEqual(self.step()['native'],r['native'])
        self.assertFalse((self.run/'report/acp-turns.jsonl').exists())
        self.assertTrue((self.run/'report/native-tickets.jsonl').is_file())

    def test_opencode_native_and_disagreement(self):
        self.host='opencode'
        self.ready()
        r=self.finish(self.step('--source',self.src),flag=True)
        self.assertFalse(r['declared_review_complete'])
        self.assertEqual(r['native']['differences'],2)
        self.assertEqual(len(read(r['json'])['disagreements']),2)
        self.assertIn('原生子代理',Path(r['html']).read_text(encoding='utf-8'))

    def test_no_source_before_probe_or_semantic_failure(self):
        fake=self.root/'missing.xlsx'
        r=self.step('--source',fake)
        f=assignments(r)[0]
        simulate(f,'review')
        self.assertEqual(self.step('--source',fake,fail=True)['reason'],'invalid_or_failed_probe')
        self.assertFalse(self.run.exists())

    def test_missing_partial_and_retry(self):
        self.ready()
        r=self.step('--source',self.src,'--chunk','48')
        self.assertEqual(self.step('--source',self.src)['action'],'wait')
        a,b=assignments(r)
        simulate(b,'review')
        again=self.step()
        self.assertEqual(again['failed_checkpoints'],1)
        self.assertEqual(again['done'],1)
        retry=assignments(again)[0]
        self.assertNotEqual(retry['batch'],a['batch'])
        Path(retry['checkpoints'][0]['reply']).write_text('{}')
        fix=self.step()
        self.assertEqual(fix['failed_checkpoints'],1)
        self.assertEqual(self.step('--report')['action'],'partial')
        self.finish(fix)

    def test_invalid_or_missing_unit(self):
        self.ready()
        r=self.step('--source',self.src)
        for f in assignments(r):
            simulate(f,'review')
        f=assignments(r)[0]['checkpoints'][0]
        data=read(f['reply'])
        data['marks']=data['marks'][:-1]
        Path(f['reply']).write_text(js(data),encoding='utf-8')
        repair=self.step()
        self.assertEqual(repair['failed_checkpoints'],1)
        self.assertEqual(sum(len(read(f['request'])['units']) for f in assignments(repair)),f['last'])

    def test_changed_request_stops(self):
        self.ready()
        f=assignments(self.step('--source',self.src))[0]
        Path(f['request']).write_text('{}',encoding='utf-8')
        self.assertEqual(self.step('--returned','1',fail=True)['reason'],'request_modified')

    def test_block_mixed_transport_and_host(self):
        self.ready()
        self.step('--source',self.src)
        self.host='opencode'
        self.assertIn('different_host',self.step(fail=True)['reason'])
        for cmd in ('run-api','next'):
            p=execute(SCRIPT.with_name('vfl_batch.py'),'--run',self.run,cmd,check=False)
            self.assertIn('vfl_native.py',p.stderr)

    def test_split_and_resume(self):
        self.ready()
        r=self.step('--source',self.src,'--parallel','1','--packets','1','--chunk','48')
        tok=assignments(r)[0]['batch']
        later=self.step('--split',tok)
        self.assertTrue(all(f['batch']!=tok for f in assignments(later)))
        result=self.finish(later)
        self.assertEqual(result['native']['performance']['failed_parts'],{'overflow':1})
        self.assertEqual(result['native']['review_groups'],result['batches']['done']+2)

    def test_bound_and_fresh_audit(self):
        self.ready()
        profile=self.root/'profile.json'
        profile.write_text('{"local_items":2,"pair_items":3}',encoding='utf-8')
        r=self.step('--source',self.src,'--profile',profile,'--parallel','2')
        self.assertEqual(len(r['tasks']),2)
        self.assertTrue(2<=len(assignments(r))<=6)
        self.assertEqual(self.step('--status')['native']['review_groups'],2)
        self.assertEqual(self.step('--packets','1',fail=True)['action'],'stop')
        while r['action']=='delegate':
            for path in r['tasks']:
                f=read(path)['files']
                self.assertLessEqual(len(f),1 if r['phase']=='audit' else 3)
                self.assertEqual(len({read(k['request'])['kind'] for k in f}),1)
                for k in f:
                    simulate(k,r['phase'])
            r=self.step()
        self.assertEqual(r['action'],'finished')

    def test_changed_source(self):
        self.ready()
        self.step('--source',self.src)
        self.src.write_bytes(b'changed')
        self.assertIn('source changed',self.step(fail=True)['reason'])
