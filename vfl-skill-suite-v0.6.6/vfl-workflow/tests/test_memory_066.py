"""Deterministic sensor and queue tests. No host tools or real model needed."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,Mock
import test_native_064 as h
from benchmark_recall_063 import build
import vfl_memory as mem
import vfl_native as native


def sensor(free,pressure='normal'):
    total=16384
    return dict(total_mib=total,available_mib=free,effective_available_mib=free,effective_total_mib=total,
                used_mib=total-free,used_pct=round((total-free)*100/total,1),source='simulated',
                pressure=pressure,cgroup=None,at_ns=0,python_peak_mib=None)


class Sensors(unittest.TestCase):
    def test_thresholds_and_recovery(self):
        for left,n in [(0,0),(1023,0),(1024,1),(3071,1),(3072,2),(5119,2),(5120,3)]:
            self.assertEqual(mem.decide(sensor(left),3)['limit'],n)
        for prev,threshold in enumerate((1024,3072,5120)):
            self.assertEqual(mem.decide(sensor(threshold+511),3,prev)['limit'],prev)
            self.assertEqual(mem.decide(sensor(threshold+512),3,prev)['limit'],prev+1)
        self.assertEqual(mem.decide(sensor(12000),3,0)['limit'],1)
        self.assertEqual(mem.decide(sensor(12000),2)['limit'],2)
        self.assertEqual(mem.decide(sensor(12000,'warning'),3)['limit'],1)
        self.assertEqual(mem.decide(sensor(12000,'critical'),3)['limit'],0)

    def test_fallback(self):
        for failure in [OSError(),ValueError(),TimeoutError()]:
            with patch.object(mem,'_linux',side_effect=failure),patch.object(mem.sys,'platform','linux'):
                r=mem.sample()
                self.assertIsNone(r['available_mib'])
                self.assertEqual(mem.decide(r,3)['limit'],1)
                self.assertIn('不可用',mem.describe(r))

    def test_windows_api(self):
        def populate(ptr):
            s=ptr._obj
            self.assertEqual(s.length,64)
            s.total,s.available=16*mem.GIB,4*mem.GIB
            return 1
        lib=Mock()
        lib.GlobalMemoryStatusEx.side_effect=populate
        with patch.object(mem.ctypes,'WinDLL',create=True,return_value=lib):
            self.assertEqual(mem._windows()[:2],(16*mem.GIB,4*mem.GIB))

    def test_mac_and_linux(self):
        text='page size of 16384 bytes\nPages free: 400.\nPages inactive: 500.\nFile-backed pages: 300.'
        self.assertEqual(mem.parse_vm(text,mem.GIB)[1],700*16384)
        self.assertEqual(mem.parse_meminfo('MemTotal: 7000 kB\nMemFree: 500 kB\nMemAvailable: 1200 kB')[1],1200*1024)
        self.assertEqual(mem.parse_meminfo('MemTotal: 7000 kB\nMemFree: 500 kB')[1],500*1024)

    def test_cgroup_parents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            child=root/'job'
            child.mkdir()
            for v2 in (True,False):
                cap,used=('memory.max','memory.current') if v2 else ('memory.limit_in_bytes','memory.usage_in_bytes')
                for directory,upper,load in [(child,8000,2000),(root,10000,9300)]:
                    (directory/cap).write_text(str(upper*mem.MIB))
                    (directory/used).write_text(str(load*mem.MIB))
                kind='cgroup2 cm rw' if v2 else 'cgroup cm rw,memory'
                groups='0::/parent/job' if v2 else '7:memory:/parent/job'
                paths=list(mem._paths(groups,'1 2 3 /parent '+tmp+' rw - '+kind))
                self.assertEqual(paths,[(child,v2),(root,v2)])
                total,free,version=mem.container_limit(paths,32*mem.GIB,16*mem.GIB)
                self.assertEqual((total,free,version),(8000*mem.MIB,700*mem.MIB,'v2' if v2 else 'v1'))
                m=dict(sensor(14000),cgroup=version,effective_total_mib=8000,effective_available_mib=700)
                self.assertIn('容器',mem.describe(m))
                self.assertEqual(mem.decide(m,3)['limit'],1)


class Queue(unittest.TestCase):
    setUp=h.Native.setUp

    def step(self,free,*args):
        buf=StringIO()
        with patch.object(mem,'sample',return_value=sensor(free)),redirect_stdout(buf):
            native.main(['--run',str(self.run),'--host',self.host,*map(str,args)])
        result=json.loads(buf.getvalue())
        self.assertNotEqual(result['action'],'stop',result)
        self.assertIn('系统内存',result['user_update'])
        return result

    def start(self,n=300,*args):
        build(self.src,n-3)
        probe=self.step(8000,'--source',self.src)
        h.simulate(h.assignments(probe)[0],'probe')
        return self.step(8000,'--source',self.src,*args)

    def test_no_probe_on_critical(self):
        self.assertEqual(self.step(100,'--source',self.src)['action'],'memory_hold')
        self.assertFalse(self.run.exists())
        self.assertEqual(self.step(8000,'--memory')['action'],'memory')
        self.assertFalse(self.run.exists())

    def test_hold_resume_audit_and_live_status(self):
        r=self.start()
        self.assertEqual(len(r['tasks']),3)
        for f in h.assignments(r):
            h.simulate(f,'review')
        live=self.step(100,'--progress')
        self.assertEqual((live['done'],live['preview_limit']),(0,0))
        hold=self.step(100)
        self.assertEqual((hold['action'],hold['done'],hold['total']),('memory_hold',6,6))
        self.assertNotIn('task_args',hold)
        self.assertIn('暂停',self.step(8000,'--progress')['user_update'])
        for level in (1,2):
            r=self.step(8000)
            self.assertEqual((r['phase'],len(r['tasks']),r['decision']['limit']),('audit',1,level))
            h.simulate(h.assignments(r)[0],'audit')
        result=self.step(8000)
        self.assertEqual(result['action'],'finished')
        self.assertEqual(result['native']['memory_summary']['holds'],1)
        self.assertEqual(result['native']['sample_done'],2)
        rows=[json.loads(t) for t in (self.run/'report/native-memory.jsonl').read_text().splitlines()]
        self.assertEqual([row['limit'] for row in rows],[3,0,1,2])

    def test_partial_deferred_repair(self):
        r=self.start()
        a,b,c=r['tasks']
        for f in h.read(a)['files']:
            h.simulate(f,'review')
        f=h.read(c)['files'][0]
        Path(f['reply']).write_text('{}')
        deferred=self.step(1800)
        self.assertEqual((deferred['tasks'],deferred['done'],deferred['deferred']),([b],2,1))
        for spec in h.assignments(deferred):
            h.simulate(spec,'review')
        retry=self.step(1500)
        self.assertEqual((retry['action'],retry['tasks'],retry['invalid']),('repair',[c],[f['batch']]))
        for spec in h.assignments(retry):
            h.simulate(spec,'review')
        self.assertEqual(self.step(8000)['done'],6)

    def test_multi_wave(self):
        trace=run_trace(self)
        self.assertEqual([x['issued'] for x in trace[:7]],[3,2,1,0,1,2,3])


def run_trace(case):
    r=case.start(300,'--packets',1,'--profile',native.ASSETS/'glm-200k-16k.json')
    trace=[]
    tokens=set()
    for free in [4000,1600,400,9000,9000,9000]+[9000]*40:
        if r['action']=='finished':
            break
        case.assertIn(r['action'],('delegate','memory_hold'))
        n=len(r.get('tasks',[]))
        trace.append(dict(action=r['action'],issued=n,phase=r['phase'],limit=r['decision']['limit'],
                          message=r['user_update'],done=r['done'],total=r['total']))
        case.assertLessEqual(n,r['decision']['limit'])
        if n:
            for spec in h.assignments(r):
                case.assertNotIn(spec['batch'],tokens)
                tokens.add(spec['batch'])
                h.simulate(spec,r['phase'])
        r=case.step(free)
    case.assertEqual(r['action'],'finished')
    case.assertTrue(r['all_scheduled_reviewed'])
    case.assertEqual(len(tokens),r['batches']['done']+r['native']['sample_done'])
    return trace


if __name__=='__main__':
    case=Queue('test_multi_wave')
    case.setUp()
    try:
        print(json.dumps(dict(sensor='simulated',rows=300,packets=1,profile='glm-200k-16k',trace=run_trace(case)),ensure_ascii=False,indent=2))
    finally:
        case.doCleanups()
