"""0.8.1 receipt durability, evidence, synchronous pacing and tier boundaries."""
import json
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch
import test_native_080 as base
from test_native_080 import h,submit,check_request,write_json
from test_memory_066 import sensor
from vfl_receipts import read_doc,admit
from vfl_pacing import slot,estimate,feedback
from vfl_levels import visible
from vfl_data import js
import vfl_queue


class Policy(unittest.TestCase):
    def test_visibility(self):
        def report(level,t,s):
            return visible(level,dict(type=t,status=s))
        for t in ('duplicate','historical_remnant'):
            self.assertFalse(report('light',t,'definite'))
        for t in ('conflict','mismatch','text_anomaly'):
            self.assertTrue(report('light',t,'definite'))
            self.assertFalse(report('light',t,'suspected'))
        self.assertTrue(report('medium','conflict','pending_review'))
        self.assertFalse(report('medium','text_anomaly','pending_review'))
        self.assertTrue(report('deep','text_anomaly','pending_review'))

    def test_single_range_flat(self):
        view=dict(kind='local',units=[['a','a'],['b','b']],records=[['a',None,'tp','1','abc'],['b',None,'tp','2','def']])
        for span in ([1,2],[1,1],[0,1],[True,2],[1,3]):
            a,err,n=admit(view,'x',js(dict(batch='x',done=span,issues=[])).encode())
            if span[0] is True or span[0]==0 or span[-1]==3:
                self.assertIsNone(a)
            elif span[-1]==1:
                self.assertEqual(err[0]['code'],'NOT_DONE')
            else:
                self.assertEqual(n,1)
                self.assertEqual(a['ok'],['a','b'])

    def test_adaptive_memory(self):
        opts={'adaptive_memory':True}
        self.assertEqual(slot(opts,None,sensor(2100)),256)
        prev=dict(slot_mib=256,memory=sensor(4000),issued=4)
        self.assertEqual(slot(opts,prev,sensor(4000)),192)
        self.assertEqual(slot(opts,prev,sensor(1200)),875)
        self.assertGreaterEqual(slot(opts,prev,sensor(4000,'warning')),512)
        self.assertEqual(slot(dict(slot_mib=512),prev,sensor(4000)),512)
        prev.update(slot_mib=128)
        self.assertEqual(slot(opts,prev,sensor(4000)),128)

    def test_avoid_singleton_wave(self):
        from vfl_execution import distribute
        opts=dict(delivery='sync',rows=661,packets=3,unit_cap=200)
        profile=dict(context_tokens=200000,reserved_tokens=40000)
        items=[(i,'pair',35000,75,False) for i in range(8)]
        items += [(i,'local',45000,76 if i==14 else 100,False) for i in range(8,15)]
        assigned=distribute(items,opts,profile,14,'review')
        self.assertEqual(len(assigned),15)
        for slot_id in set(assigned.values()):
            jobs=[items[i] for i,v in assigned.items() if v==slot_id]
            self.assertLessEqual(sum(j[3] for j in jobs),160)
            self.assertEqual(len(set(j[1] for j in jobs)),1)
        self.assertEqual(len(distribute(items,dict(opts,unit_cap=128),profile,14,'review')),14)
        self.assertEqual(len(distribute(items,opts,dict(profile,context_tokens=100000),14,'review')),14)

    def test_throughput_cut(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""CREATE TABLE pacing(wave,phase,cap);CREATE TABLE native_groups(group_id,wave,result,start_ns,end_ns);
        CREATE TABLE native_tickets(group_id,token);CREATE TABLE work(token,attempt);
        CREATE TABLE pieces(token,accepted,error);CREATE TABLE limits_state(cap,healthy);
        INSERT INTO limits_state VALUES(12,0);""")
        for wave,size,span in [(1,8,100),(2,10,220)]:
            db.execute("INSERT INTO pacing VALUES(?,'review',?)",(wave,size))
            for i in range(size):
                key=wave*100+i
                db.execute("INSERT INTO native_groups VALUES(?,?,'observed',1,?)",(key,wave,span*10**9+1))
                db.execute('INSERT INTO native_tickets VALUES(?,?)',(key,key))
                db.execute('INSERT INTO work VALUES(?,0)',(key,))
                db.execute('INSERT INTO pieces VALUES(?,32,NULL)',(key,))
        self.assertEqual(feedback(db,dict(delivery='sync',adaptive_cap=True)),'lower_throughput')
        self.assertEqual(db.execute('SELECT cap FROM limits_state').fetchone()[0],8)


class Native(unittest.TestCase):
    setUp=base.Queue.setUp
    start=base.Queue.start
    step=base.Queue.step
    finish=base.Queue.finish

    def test_deleted_file_self_check_copy(self):
        r=self.start(100,'--worker-check')
        submit(r)
        f=h.assignments(r)[0]
        self.assertTrue(check_request(Path(f['request']))['valid'])
        Path(f['checkpoints'][0]['reply']).unlink()
        done=self.finish(self.step(13000,'--returned',1))
        perf=done['native']['performance']
        self.assertEqual(perf['retry_packets'],0)
        self.assertEqual(perf['pacing']['rescued']['checked_copy'],1)

    def test_original_handle_frozen(self):
        r=self.start(100)
        submit(r)
        f=h.assignments(r)[0]
        c,d=f['checkpoints'][:2]
        write_json(c['reply'],dict(batch=c['batch'],done=[[1,c['last']]],issues=[[1,'T','S','不可覆盖']]))
        pending=Path(d['reply'])
        raw=pending.read_bytes()
        pending.unlink()
        req=self.step(13000,'--returned',1,'--resume-missing')
        self.assertEqual(req['action'],'resume_missing')
        self.assertEqual(len(req['resume']),1)
        spec=h.read(req['resume'][0]['manifest'])
        self.assertEqual(spec['files'][0]['checkpoints'],[d])
        pending.write_bytes(raw)
        Path(c['reply']).write_text('{}')
        done=self.finish(self.step(13000,*req['return_again']))
        self.assertIn('不可覆盖',[x['reason'] for x in h.read(done['json'])['findings']])
        self.assertEqual(done['native']['performance']['retry_packets'],0)

    def test_resume_only_once(self):
        r=self.start(100)
        submit(r)
        Path(h.assignments(r)[0]['checkpoints'][0]['reply']).unlink()
        self.assertEqual(self.step(13000,'--returned',1,'--resume-missing')['action'],'resume_missing')
        r=self.step(13000,'--returned',1,'--resume-missing')
        self.assertEqual(r['action'],'delegate')
        self.assertEqual(self.finish(r)['native']['performance']['retry_packets'],1)

    def test_repair_access_and_validation(self):
        r=self.start(100,'--worker-check')
        submit(r)
        target=next(f for f in h.assignments(r) if h.read(f['request'])['kind']=='pair')
        c=target['checkpoints'][0]
        write_json(c['reply'],dict(batch=c['batch'],done=[[1,c['last']]],issues=[[1,'C','S','why',['bad']]]))
        fix=self.step(14000,'--returned',1)
        f=h.assignments(fix)[0]
        path=Path(f['request'])
        doc=h.read(path)
        self.assertEqual(len(doc['units']),1)
        extra=path.with_name(doc['evidence_file'])
        evidence=extra.read_bytes()
        key=json.loads(evidence.splitlines()[0])[0]
        extra.write_text('[]\n')
        with self.assertRaises(ValueError):read_doc(path)
        extra.write_bytes(evidence)
        c=f['checkpoints'][0]
        write_json(c['reply'],dict(batch=c['batch'],done=[[1,1]],issues=[[1,'C','S','why',[key]]]))
        self.assertTrue(check_request(path)['valid'])
        done=self.finish(self.step(14000,'--returned',fix['wave']))
        wire=done['native']['performance']['pacing']['recovery_wire']
        self.assertLess(wire['sent_bytes'],wire['full_bytes'])

    def test_first_missing_bundle(self):
        r=self.start(100)
        submit(r)
        f=next(f for f in h.assignments(r) if len(f['checkpoints'])>=2)
        for c in f['checkpoints'][:2]:
            Path(c['reply']).unlink()
        fix=self.step(13000,'--returned',1)
        self.assertEqual(len(h.assignments(fix)),1)
        done=self.finish(fix)
        self.assertEqual(done['native']['performance']['failed_parts'],{'missing':2})

    def test_adaptive_split_only_unissued(self):
        r=self.start(661,'--packets',1)
        self.assertEqual(r['group_limit'],128)
        submit(r)
        with patch.object(vfl_queue.pacing,'estimate',return_value=(48,6,18)):
            after=self.step(13000,'--returned',1)
        self.assertTrue(all(len(h.read(f['request'])['units'])<=48 for f in h.assignments(after)))
        end=self.finish(after)
        self.assertEqual(end['coverage']['pair']['reviewed'],4401)
        self.assertGreater(end['native']['performance']['pacing']['sizing']['extra_packets'],0)

    def test_light_scope(self):
        r=self.start(100,'--level','light')
        submit(r)
        f=next(f for f in h.assignments(r) if h.read(f['request'])['kind']=='pair')
        c=f['checkpoints'][0]
        write_json(c['reply'],dict(batch=c['batch'],done=[[1,c['last']]],issues=[
            [1,'C','D','矛盾'],[2,'D','D','重复'],[3,'T','S','可疑'],[4,'T','D','错误']]))
        end=self.finish(self.step(13000,'--returned',1))
        data=h.read(end['json'])
        self.assertEqual({x['reason'] for x in data['findings']},{'矛盾','错误'})
        self.assertEqual(data['review_scope']['filtered_issue_instances'],2)
        self.assertFalse(end['declared_review_complete'])
        self.assertEqual(end['native']['sample_total'],0)
        self.assertGreater(end['scope']['excluded_pairs'],0)

    def test_medium_clean(self):
        r=self.start(100,'--level','medium')
        self.assertEqual(self.finish(r)['native']['sample_total'],0)

    def test_async_opt_in(self):
        r=self.start(661,'--delivery','async')
        self.assertEqual(r['group_limit'],200)
        self.assertEqual(r['delivery'],'async')

    def test_probe_cache_does_not_carry_permissions(self):
        r=self.step(13000,'--source',self.src,'--model','m1','--level','light')
        h.simulate(h.assignments(r)[0],'probe')
        new=self.step(13000,'--source',self.src,'--model','m1','--worker-check')
        self.assertEqual(new['scope']['level'],'light')
        self.finish(new)
        old=self.run
        self.run=old.with_name('reuse')
        result=self.step(13000,'--source',self.src,'--model','m1','--reuse-probe',old)
        self.assertEqual(result['phase'],'review')
        self.assertTrue(result['probe_reused'])
        self.assertFalse(result['worker_check'])
        self.run=old.with_name('different')
        result=self.step(13000,'--source',self.src,'--model','m2','--reuse-probe',old)
        self.assertEqual(result['phase'],'probe')
