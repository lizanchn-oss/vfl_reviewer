"""0.7.1 fault recovery and immutable comparison tests."""
import json,sys,unittest,sqlite3
from pathlib import Path
from contextlib import closing
import test_native_064 as h
import test_memory_066 as sim
from test_batch_060 import fixture
from vfl_data import file_hash,js,write_json
from vfl_receipts import inspect_bytes,check_file
from vfl_diagnose import replay
from vfl_execution import slices
from vfl_queue import body


def serial(view,marks,issues):
    return inspect_bytes(view,'test',js(dict(batch='test',marks=marks,issues=issues)).encode())


class Receipts(unittest.TestCase):
    def setUp(self):
        self.view=dict(kind='pair',units=[['P1','a','b'],['P2','b','c'],['P3','a','c']],
                       records=[[k,None,'testpoint',k,'   ' if k=='c' else 'object=1'] for k in 'abc'])

    def test_empty_evidence_including_extra(self):
        data=json.loads(body(self.view,'test',[]))
        self.assertEqual(data['constraints']['empty_text_keys'],['c'])
        self.assertEqual(data['constraints']['if_any_ref_empty'],['P'])
        for level in ('D','S','P'):
            answer,err,_=serial(self.view,'!!.',[[1,'D',level,'r',['c']],[2,'C',level,'r']])
            if level=='P':
                self.assertFalse(err)
                self.assertEqual(len(answer['issues']),2)
            else:
                self.assertEqual([e['code'] for e in err],['EMPTY_EVIDENCE']*2)
                self.assertEqual(answer['ok'],['P3'])
                self.assertFalse(answer['issues'])

    def test_multi_issue_atomic(self):
        ans,err,_=serial(self.view,'!!. ',[[1,'C','D','r'],[1,'T','D',''],[2,'C','P','check']])
        self.assertEqual(err,[dict(unit='P1',code='BAD_REASON',index=1)])
        self.assertEqual([i['unit'] for i in ans['issues']],['P2'])
        self.assertEqual(ans['ok'],['P3'])

    def test_safe_normalization(self):
        raw=dict(batch='test',marks='! .\n.',issues=[[1,'C','S','r',['a','b']]])
        ans,err,count=inspect_bytes(self.view,'test',('\x60\x60\x60json\n'+js(raw)+'\n\x60\x60\x60').encode())
        self.assertFalse(err)
        self.assertEqual(count,2)
        self.assertEqual(ans['issues'][0]['refs'],['a','b'])
        self.assertEqual(ans['issues'][0]['status'],'suspected')

    def test_bad_identity_or_position_rejects_entire_range(self):
        for raw in (b'{"batch":"test",',b'{"batch":"test","batch":"test","marks":"...","issues":[]}',
                    b'{"batch":"other","marks":"...","issues":[]}'):
            self.assertIsNone(inspect_bytes(self.view,'test',raw)[0])
        for marks,issues in [('..',[]),('!..',[[9,'T','D','r']]),('...',[[1,'T','D','r']])]:
            self.assertIsNone(serial(self.view,marks,issues)[0])

    def test_evidence_and_partial_holes(self):
        a,e,_=serial(self.view,'!!!',[[1,'H','D','r'],[2,'C','P','r',['x']]])
        self.assertIsNone(a)
        self.assertEqual([x['code'] for x in e],['BAD_LEVEL','BAD_REFS','MISSING_ISSUE'])
        answer,errors,_=inspect_bytes(self.view,'test',b'{"batch":"test","ranges":[[1,1],[3,3]],"issues":[]}')
        self.assertEqual(answer['ok'],['P1','P3'])
        self.assertEqual(errors[0]['unit'],'P2')

    def test_balanced_logical_slices(self):
        view=dict(self.view,units=[[f'P{i}','a','b'] for i in range(300)])
        for phase,cap in [('review',144),('audit',96)]:
            jobs=list(slices(view,phase,short=True))
            self.assertLessEqual(max(len(k) for k,_ in jobs),cap)
            self.assertEqual(sorted(x for k,_ in jobs for x in k),sorted(u[0] for u in view['units']))
            self.assertLessEqual(max(len(k) for k,_ in jobs)-min(len(k) for k,_ in jobs),1)


class Recovery(unittest.TestCase):
    setUp=h.Native.setUp
    step=sim.Queue.step
    start=sim.Queue.start

    def finish(self,r):
        for _ in range(50):
            if r['action']!='delegate':
                return r
            for f in h.assignments(r):
                h.simulate(f,r['phase'])
            r=self.step(14000,'--returned',r['wave'])
        self.fail('no convergence')

    def test_single_unit_patch_and_replay(self):
        r=self.start(100,'--worker-check')
        self.assertTrue(h.read(r['tasks'][0])['worker_check'])
        specs=h.assignments(r)
        for f in specs:h.simulate(f,'review')
        spec=specs[0]
        part=spec['checkpoints'][0]
        key=part['batch']
        original=h.read(spec['request'])['units'][4][0]
        d=h.read(part['reply'])
        self.assertEqual(len(d['marks']),32)
        d.update(marks='....!' + '.'*27,issues=[[5,'C','S','']])
        write_json(part['reply'],d)
        checked=check_file(Path(spec['request']),key)
        self.assertEqual(checked['errors'][0]['code'],'BAD_REASON')
        fix=self.step(14000,'--returned',1)
        self.assertEqual(len(h.assignments(fix)),1)
        doc=h.read(h.assignments(fix)[0]['request'])
        self.assertEqual([u[0] for u in doc['units']],[original])
        self.assertIn('依据',doc['repair_hint'])
        end=self.finish(fix)
        self.assertEqual(end['action'],'finished')
        perf=end['native']['performance']
        self.assertEqual(perf['recovery']['preserved_in_partial'],31)
        self.assertEqual(perf['recovery']['retry_units'],1)
        self.assertEqual(perf['accepted_units'],sum(c['total'] for c in end['coverage'].values())+perf['sampled_units'])
        Path(part['reply']).write_text('overwritten after closing')
        before={p:file_hash(p) for p in self.run.rglob('*') if p.is_file()}
        result=replay(self.run,True)
        self.assertEqual(result['error_segments'],{'BAD_REASON':1})
        self.assertEqual(result['recovery']['valid_units_in_failed_attempts'],31)
        self.assertEqual(result['repeated_unit_attempts'] if 'repeated_unit_attempts' in result else result['totals']['repeated_unit_attempts'],1)
        self.assertEqual(result['failed_segments'][0]['later_accepted'],1)
        self.assertEqual(result['recovery']['without_later_acceptance_attempts'],0)
        self.assertEqual(perf['recovery']['group_cost']['retry']['groups'],1)
        self.assertIsNone(perf['recovery']['group_cost']['retry']['prompt_tokens'])
        self.assertNotIn('PRIVATE_H',js(result))
        self.assertEqual(before,{p:file_hash(p) for p in self.run.rglob('*') if p.is_file()})
        proc=h.execute(h.SCRIPT.with_name('vfl_diagnose.py'),'--run',self.run,'--out',self.run/'new.json',check=False)
        self.assertEqual(proc.returncode,2)
        self.assertFalse((self.run/'new.json').exists())

    def test_early_blind_category_keeps_others_inflight(self):
        r=self.start(100)
        local=[g for g,t in zip(r['groups'],r['tasks']) if h.read(h.read(t)['files'][0]['request'])['kind']=='local']
        for g,path in zip(r['groups'],r['tasks']):
            if g in local:
                for spec in h.read(path)['files']:h.simulate(spec,'review')
        early=self.step(14000,'--returned',*local)
        self.assertEqual(early['phase'],'audit')
        self.assertTrue(early['active'])
        for f in h.assignments(early):
            self.assertEqual(h.read(f['request'])['kind'],'local')
            self.assertNotIn('answer',h.read(f['request']))
            h.simulate(f,'audit')
        for g,path in zip(r['groups'],r['tasks']):
            if g not in local:
                for spec in h.read(path)['files']:h.simulate(spec,'review')
        done=self.finish(self.step(14000,'--returned',1,2))
        self.assertEqual(done['action'],'finished')
        self.assertEqual(done['native']['sample_total'],2)

    def test_retry_loop_cutoff_and_resume(self):
        r=self.start(100)
        for i in range(2):
            for f in h.assignments(r):h.simulate(f,r['phase'])
            path=h.assignments(r)[0]['checkpoints'][0]['reply']
            write_json(path,dict(batch='wrong',marks='.',issues=[]))
            r=self.step(14000,'--returned',r['wave'])
        stopped=self.finish(r)
        self.assertEqual(stopped['action'],'blocked')
        self.assertEqual(stopped['native']['performance']['recovery']['error_codes'],{'WRONG_BATCH':2})
        end=self.finish(self.step(14000,'--retry-blocked'))
        self.assertEqual(end['action'],'finished')
        self.assertEqual(end['native']['performance']['retry_packets'],2)

    def test_replay_rejects_active_and_unsafe_files(self):
        self.start(100)
        with self.assertRaises(ValueError):replay(self.run)
        with self.assertRaises(ValueError):replay(self.root/'missing')
