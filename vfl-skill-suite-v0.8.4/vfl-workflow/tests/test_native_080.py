"""Explicit scope, adversarial outputs, throttling and acceptance safety."""
import unittest,sqlite3,json,time
from unittest.mock import patch
from pathlib import Path
from contextlib import closing
import test_native_064 as h
import test_memory_066 as sim
import vfl_execution as execution
import vfl_throttle as throttle
from vfl_data import js,write_json,file_hash
from vfl_receipts import admit,segment,check_request
from vfl_queue import SEMANTICS
from vfl_diagnose import replay
import incident_080


def submit(result):
    for f in h.assignments(result):
        for c in f['checkpoints']:
            write_json(c['reply'],dict(batch=c['batch'],done=[[1,c['last']-c['first']+1]],issues=[]))


class Receipts(unittest.TestCase):
    def setUp(self):
        self.v=dict(kind='pair',records=[[key,None,'testpoint',key,key] for key in 'abcdef'],
                    units=[['P1','a','b'],['P2','c','d'],['P3','a','c']])

    def check(self,done,issues):
        return admit(self.v,'x',js(dict(batch='x',done=done,issues=issues)).encode())

    def test_explicit(self):
        a,e,_=self.check([[1,3]],[[2,'C','S','why'],[2,'T','P','text']])
        self.assertEqual(a['ok'],['P1','P3'])
        self.assertEqual([f['refs'] for f in a['issues']],[['c','d'],['c','d']])
        self.assertEqual(e,[])
        self.assertNotIn('marks',SEMANTICS)
        self.assertNotIn('合写一条',SEMANTICS)

    def test_no_implicit_ok(self):
        for r in [[],[[1,2],[2,3]],[[1,4]],'all',[[True,3]],[[3,1]]]:
            self.assertIsNone(self.check(r,[])[0])
        a,e,_=self.check([[1,1],[3,3]],[])
        self.assertEqual(a['ok'],['P1','P3'])
        self.assertEqual(e[0]['code'],'NOT_DONE')
        a,e,_=self.check([[1,2]],[[3,'D','S','x']])
        self.assertEqual(e[0]['code'],'OUTSIDE_DONE')

    def test_packet_scope(self):
        a,e,_=self.check([[1,3]],[[1,'T','P','why',['e']],[2,'D','S','x',['bad']]])
        self.assertEqual(a['issues'][0]['refs'],['a','b','e'])
        self.assertEqual(e[0]['code'],'BAD_REFS')
        self.assertEqual(e[0]['unit'],'P2')

    def test_grouped_input_does_not_destroy_neighbours(self):
        a,e,_=self.check([[1,3]],[[[1,2],'T','P','x']])
        self.assertEqual(a['ok'],['P3'])
        self.assertEqual([x['code'] for x in e],['INDIVIDUAL']*2)

    def test_trailing_comma_never_changes_string(self):
        a,e,n=admit(self.v,'x',b'{"batch":"x","done":[[1,3],],"issues":[[2,"T","S","x,]y,}"]],}')
        self.assertEqual(a['issues'][0]['reason'],'x,]y,}')
        self.assertTrue(n)
        self.assertIsNone(admit(self.v,'x',b'{"batch":"x","done":[[1,3]],"issues":[],"issues":[],}')[0])

    def test_sample_recovery(self):
        path=Path(__file__).resolve().parents[1]/'scripts'
        r=incident_080.run(path,True)
        self.assertEqual([i['audits'] for i in r['audits']], [1]*13+[3])
        self.assertEqual(r['cases']['bad_group']['valid'],30)


class Queue(unittest.TestCase):
    setUp=h.Native.setUp
    step=sim.Queue.step
    start=sim.Queue.start

    def finish(self,r):
        for i in range(50):
            if r['action']!='delegate':break
            submit(r)
            r=self.step(13000,'--returned',r['wave'])
        self.assertEqual(r['action'],'finished')
        self.assertTrue(r['all_scheduled_reviewed'])
        return r

    def test_rate_cut_and_recover(self):
        r=self.start(661)
        self.assertEqual(len(r['tasks']),8)
        f=h.read(r['tasks'][0])['files'][0]
        c=f['checkpoints'][0]
        write_json(c['reply'],dict(batch=c['batch'],done=[[1,c['last']]],issues=[]))
        kept={u[0] for u in h.read(f['request'])['units'][:c['last']]}
        hold=self.step(12000,'--limited',*r['groups'],'--retry-after',70)
        self.assertEqual(hold['action'],'rate_hold')
        self.assertEqual(hold['rate']['adaptive_cap'],4)
        self.assertGreater(hold['rate']['wait_seconds'],60)
        self.assertEqual(self.step(12000,'--limited',*r['groups'])['rate']['adaptive_cap'],4)
        with patch.object(throttle.time,'time_ns',return_value=time.time_ns()+71*10**9):
            next_=self.step(12000)
        self.assertEqual(len(next_['tasks']),4)
        for f in h.assignments(next_):
            self.assertTrue(kept.isdisjoint(u[0] for u in h.read(f['request'])['units']))
        with patch.object(throttle.time,'time_ns',return_value=time.time_ns()+72*10**9):
            result=self.finish(next_)
        self.assertEqual(result['native']['performance']['throttle']['limited_groups'],8)
        self.assertEqual(set(result['native']['performance']['failed_parts']),{'rate_limit'})
        self.assertEqual(set(replay(self.run)['historical_failures']),{'rate_limit'})

    def test_launch_cap(self):
        r=self.start(100,'--launch-per-minute',2)
        self.assertEqual(len(r['tasks']),2)
        submit(r)
        after=self.step(14000,'--returned',r['wave'])
        self.assertEqual(after['action'],'rate_hold')
        with patch.object(throttle.time,'time_ns',return_value=time.time_ns()+61*10**9):
            self.assertEqual(len(self.step(14000)['tasks']),2)

    def test_partial_reply_with_local_rewrite(self):
        r=self.start(100,'--worker-check')
        submit(r)
        f=h.assignments(r)[0]
        c=f['checkpoints'][0]
        n=c['last']
        write_json(c['reply'],dict(batch=c['batch'],done=[[1,n]],issues=[[1,'T','S','保留'],[2,'T','S','']]))
        check=check_request(Path(f['request']))
        self.assertFalse(check['valid'])
        self.assertEqual(check['errors'][c['batch']][0]['index'],2)
        write_json(c['reply'],dict(batch=c['batch'],done=[[1,n]],issues=[]))
        final=self.finish(self.step(14000,'--returned',1))
        self.assertIn('保留',[f['reason'] for f in h.read(final['json'])['findings']])
        perf=final['native']['performance']
        self.assertEqual(perf['retry_packets'],0)
        self.assertEqual(perf['cost']['worker_checks']['failed'],1)
        metrics=perf['cost']['phases']['review']
        self.assertEqual(metrics['first_self_checked_segments']-metrics['first_self_pass_segments'],1)
        self.assertEqual(metrics['first_segments'],metrics['first_pass_segments'])

    def test_check_probe_fallback(self):
        r=self.start(100)
        self.assertFalse(r['worker_check'])
        self.assertEqual(self.finish(r)['native']['performance']['cost']['worker_checks']['packets'],0)

    def test_check_probe_enabled(self):
        r=self.step(13000,'--source',self.src)
        f=h.assignments(r)[0]
        request=h.read(f['request'])
        h.execute(h.SCRIPT.with_name('vfl_receipts.py'),'--probe','--request',f['request'])
        idx=next(i for i,u in enumerate(request['units'],1) if u[-1]=='R000002')
        write_json(f['reply'],dict(batch=f['batch'],done=[[1,2]],issues=[[idx,'C','D','矛盾']]))
        r=self.step(14000,'--source',self.src)
        self.assertTrue(r['worker_check'])
        self.assertIn('worker_check',h.read(r['tasks'][0]))

    def test_repair_only_missing_units(self):
        r=self.start(100)
        submit(r)
        f=h.assignments(r)[0]
        c=f['checkpoints'][0]
        write_json(c['reply'],dict(batch=c['batch'],done=[[1,18]],issues=[]))
        short=self.step(14000,'--returned',1)
        self.assertEqual(sum(len(h.read(f['request'])['units']) for f in h.assignments(short)),14)
        end=self.finish(short)
        self.assertEqual(end['native']['performance']['recovery']['retry_units'],14)

    def test_unknown_reference_minimal_repair_and_measurement(self):
        r=self.start(100)
        submit(r)
        f=h.assignments(r)[0]
        c=f['checkpoints'][0]
        write_json(c['reply'],dict(batch=c['batch'],done=[[1,c['last']]],issues=[[5,'T','P','待核实',['bad']]]))
        path=self.root/'metrics.json'
        write_json(path,{r['groups'][0]:dict(requests=3,reasoning_tokens=28)})
        next_=self.step(14000,'--returned',1,'--metrics',path)
        request=h.read(h.assignments(next_)[0]['request'])
        self.assertEqual(len(request['units']),1)
        self.assertEqual(request['repair']['previous_positions'],[5])
        final=self.finish(next_)
        perf=final['native']['performance']
        self.assertEqual(perf['cost']['groups']['review_initial']['requests'],3)
        self.assertEqual(perf['cost']['max_retry_generations'],1)
        self.assertEqual(replay(self.run)['recovery']['historically_reaccepted_attempts'],1)
