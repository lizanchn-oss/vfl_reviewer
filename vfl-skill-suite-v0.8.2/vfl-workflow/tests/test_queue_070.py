"""Behavioral tests for the host handoff and native checkpoint ledger."""
import unittest
import json
import sqlite3
from pathlib import Path
import test_native_064 as h
import test_memory_066 as sim
import vfl_memory as mem
from vfl_focus import expand,subset
from vfl_data import js,file_hash


class Flow(unittest.TestCase):
    setUp=h.Native.setUp
    step=sim.Queue.step
    start=sim.Queue.start

    def complete(self,r):
        for _ in range(100):
            if r['action']!='delegate':
                return r
            for f in h.assignments(r):
                h.simulate(f,r['phase'])
            r=self.step(13000,'--returned',r['wave'])
        self.fail('unexpected retry loop')

    def test_budget_20_groups_and_recovery(self):
        r=self.start(900,'--parallel',20,'--packets',1,'--slot-mib',512,'--profile',h.SCRIPT.parents[1]/'assets/glm-200k-16k.json')
        first=len(r['groups'])
        self.assertEqual(first,14)
        more=self.step(13000)
        self.assertEqual(len(more['groups']),6)
        self.assertEqual(len(more['active']),14)
        live=self.step(13000,'--progress')
        self.assertEqual(len(live['active']),20)
        self.assertEqual(self.step(13000)['action'],'wait')
        self.assertEqual(self.step(100)['decision']['limit'],0)
        for p in r['tasks'][:2]:
            for f in h.read(p)['files']:
                h.simulate(f,'review')
        next_=self.step(13000,'--returned',*r['groups'][:2])
        self.assertEqual(len(next_['active']),18)
        self.assertEqual(len(next_['tasks']),2)
        self.assertTrue(set(next_['groups']).isdisjoint(live['active']))
        self.assertEqual(self.step(13000,'--returned',r['groups'][0])['action'],'wait')
        self.assertEqual(len(self.step(13000,'--progress')['active']),20)

    def test_95_percent_boundary(self):
        for total in (4096,8192,16384,32768,65536):
            for free in range(0,total,59):
                m=sim.sensor(free)
                m.update(total_mib=total,effective_total_mib=total)
                d=mem.decide(m,20)
                self.assertEqual(d['limit'],min(20,max(0,(free-(total+19)//20)//512)))
                if d['limit']:
                    self.assertLessEqual((total-free+d['limit']*512)*100,total*95)
        for cap in (0,21):
            with self.assertRaises(ValueError):
                mem.decide(sim.sensor(9000),cap)
        m=dict(sim.sensor(12000),effective_total_mib=4096,effective_available_mib=716)
        self.assertEqual(mem.decide(m,20)['limit'],0)
        m.update(effective_available_mib=717)
        self.assertEqual(mem.decide(m,20)['limit'],1)

    def test_partial_invalid_preserves_exact_set(self):
        r=self.start(200)
        before=file_hash(self.src)
        for f in h.assignments(r):
            h.simulate(f,'review')
        spec=h.assignments(r)[0]
        bad=spec['checkpoints'][1]
        good=spec['checkpoints'][0]
        keep=file_hash(Path(good['reply']))
        Path(bad['reply']).write_text('{"bad":')
        expected=h.read(spec['request'])['units'][bad['first']-1:bad['last']]
        repair=self.step(13000,'--returned',1)
        self.assertEqual(repair['failed_checkpoints'],1)
        self.assertEqual(len(h.assignments(repair)),2)
        actual=[u for f in h.assignments(repair) for u in h.read(f['request'])['units']]
        self.assertEqual(sorted(expected),sorted(actual))
        self.assertEqual(file_hash(Path(good['reply'])),keep)
        end=self.complete(repair)
        self.assertEqual(end['action'],'finished')
        self.assertEqual(end['native']['performance']['retry_packets'],2)
        self.assertEqual(end['coverage']['pair']['reviewed'],1148)
        self.assertEqual(before,file_hash(self.src))

    def test_audit_split_and_metrics(self):
        r=self.start(200)
        for f in h.assignments(r):
            h.simulate(f,'review')
        metrics=self.root/'metrics.json'
        metrics.write_text(js({r['groups'][0]:dict(runtime_ms=12345,prompt_tokens=321)}))
        a=self.step(13000,'--returned',1,'--metrics',metrics)
        self.assertEqual(a['phase'],'audit')
        for f in h.assignments(a):
            h.simulate(f,'audit')
        spec=h.assignments(a)[0]
        Path(spec['checkpoints'][-1]['reply']).unlink()
        b=self.step(13000,'--returned',2,'--split',spec['batch'])
        self.assertEqual((b['phase'],b['failed_checkpoints']),('audit',1))
        self.assertLessEqual(len(h.assignments(b)),2)
        end=self.complete(b)
        self.assertEqual(end['action'],'finished')
        perf=end['native']['performance']
        self.assertEqual(perf['host_metrics']['prompt_tokens'],321)
        self.assertIsNone(perf['host_metrics']['completion_tokens'])
        self.assertEqual(perf['failed_parts'],{'overflow':1})
        self.assertEqual(perf['sampled_units'],sum(len(h.read(f['request'])['units']) for f in h.assignments(a)))
        self.assertEqual(h.read(self.run/'report/native-performance.json'),perf)

    def test_isolation_then_explicit_resume(self):
        r=self.start(100,'--chunk',2)
        for j in range(4):
            for f in h.assignments(r):
                h.simulate(f,'review')
            Path(h.assignments(r)[0]['checkpoints'][0]['reply']).unlink()
            r=self.step(13000,'--returned',r['wave'])
        blocked=self.complete(r)
        self.assertEqual(blocked['action'],'blocked')
        self.assertFalse(blocked['declared_review_complete'])
        self.assertEqual(blocked['native']['performance']['queue']['isolated'],1)
        self.assertTrue((self.run/'report/native-isolated.jsonl').stat().st_size)
        done=self.complete(self.step(13000,'--retry-blocked'))
        self.assertEqual(done['action'],'finished')
        self.assertTrue(done['all_scheduled_reviewed'])
        self.assertEqual(done['native']['sample_total'],done['native']['sample_done'])

    def test_compact_strict_evidence(self):
        body={'kind':'pair','units':[['P1','a','b']], 'records':[['a',None,None,None,'one'],['b',None,None,None,'two']]}
        for marks,issues in [('!',[]),('.',[[1,'C','D','x']]),('ok',[]),('!',[[1,'D','D','',[]]]),('!',[[1,'H','D','test']]),('!',[[1,'T','P','why',['c']]])]:
            with self.assertRaises(ValueError):
                expand(body,'t',dict(batch='t',marks=marks,issues=issues))
        reply=expand(body,'t',dict(batch='t',marks='!',issues=[[1,'C','S','why']]))
        self.assertEqual(reply['issues'][0]['refs'],['a','b'])

    def test_disagreement_categories(self):
        r=self.start(100)
        for f in h.assignments(r):
            h.simulate(f,'review')
        a=self.step(13000,'--returned',r['wave'])
        for f in h.assignments(a):
            h.simulate(f,'audit',True)
        result=self.step(13000,'--returned',a['wave'])
        self.assertEqual(result['native']['performance']['disagreement_classes'],{'new':len(h.assignments(a))})
        self.assertFalse(result['declared_review_complete'])

    def test_no_assumed_host_time_or_tokens(self):
        r=self.start(100)
        end=self.complete(r)
        data=end['native']['performance']
        self.assertIsNone(data['file_peak_overlap'])
        self.assertIsNone(data['host_metrics']['prompt_tokens'])
        self.assertEqual(data['host_metrics']['groups'],0)
        self.assertGreater(data['request_bytes'],data['reply_bytes'])

    def test_checked_intervals(self):
        v=dict(kind='local',units=[[k,k] for k in 'abc'],records=[[k,None,None,None,k] for k in 'abc'])
        a=expand(v,'t',dict(batch='t',ranges=[[1,1],[3,3]],issues=[[2,'T','S','why']]))
        self.assertEqual(a['ok'],['a','c'])
        for bad in ([[1,2],[2,3]],[[1,2]],[[1,4]],[[False,3]],[[2,3],[1,1]]):
            with self.assertRaises(ValueError):
                expand(v,'t',dict(batch='t',ranges=bad,issues=[]))

    def test_constrained_ancestor_budget(self):
        m=dict(sim.sensor(12000),cgroup_headroom_mib=511)
        self.assertEqual(mem.decide(m,20)['limit'],0)
