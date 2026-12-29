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
        for left,n in [(0,0),(819,0),(820,0),(1331,0),(1332,1),(1844,2),(11060,20)]:
            self.assertEqual(mem.decide(sensor(left),20)['limit'],n)
        self.assertEqual(mem.decide(sensor(12000),20,active=9)['limit'],11)
        self.assertEqual(mem.decide(sensor(12000),3,0)['limit'],3)
        self.assertEqual(mem.decide(sensor(12000),2)['limit'],2)
        self.assertEqual(mem.decide(sensor(12000,'warning'),20)['limit'],1)
        self.assertEqual(mem.decide(sensor(12000,'critical'),20)['limit'],0)

    def test_fallback(self):
        for failure in [OSError(),ValueError(),TimeoutError()]:
            with patch.object(mem,'_linux',side_effect=failure),patch.object(mem.sys,'platform','linux'):
                r=mem.sample()
                self.assertIsNone(r['available_mib'])
                self.assertEqual(mem.decide(r,3)['limit'],0)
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
                self.assertEqual(mem.decide(m,3)['limit'],0)


class Queue(unittest.TestCase):
    setUp=h.Native.setUp

    def step(self,free,*args):
        buf=StringIO()
        with patch.dict('os.environ',VFL_OPEN_REPORT='never'),patch.object(mem,'sample',return_value=sensor(free)),redirect_stdout(buf):
            native.main(['--run',str(self.run),'--host',self.host,*map(str,args)])
        result=json.loads(buf.getvalue())
        self.assertNotEqual(result['action'],'stop',result)
        self.assertIn('系统内存',result['user_update'])
        return result

    def start(self,n=300,*args):
        build(self.src,n-3)
        probe=self.step(8000,'--source',self.src)
        h.simulate(h.assignments(probe)[0],'probe')
        return self.step(8000,'--source',self.src,*(['--level','deep'] if '--level' not in args else []),*args)

    def test_no_probe_on_critical(self):
        self.assertEqual(self.step(100,'--source',self.src)['action'],'memory_hold')
        self.assertFalse(self.run.exists())
        self.assertEqual(self.step(8000,'--memory')['action'],'memory')
        self.assertFalse(self.run.exists())

    def test_hold_resume_audit_and_live_status(self):
        r=self.start(300,'--parallel',20,'--short-packets','--slot-mib',512)
        self.assertEqual(len(r['tasks']),14)
        first_count=len(r['tasks'])
        for f in h.assignments(r):
            h.simulate(f,'review')
        live=self.step(100,'--progress')
        self.assertEqual((live['done'],live['preview_limit']),(0,0))
        extra=self.step(13000,'--returned',1)
        self.assertEqual(extra['phase'],'review')
        for f in h.assignments(extra):
            h.simulate(f,'review')
        hold=self.step(100,'--returned',2)
        self.assertEqual((hold['action'],hold['done'],hold['total']),('memory_hold',6,6))
        self.assertNotIn('task_args',hold)
        self.assertIn('暂停',self.step(8000,'--progress')['user_update'])
        r=self.step(8000)
        self.assertEqual(r['phase'],'audit')
        self.assertGreater(len(r['tasks']),2)
        for f in h.assignments(r):
            h.simulate(f,'audit')
        result=self.step(8000,'--returned',3)
        self.assertEqual(result['action'],'finished')
        self.assertEqual(result['native']['memory_summary']['holds'],1)
        self.assertEqual(result['native']['sample_done'],2)
        rows=[json.loads(t) for t in (self.run/'report/native-memory.jsonl').read_text().splitlines()]
        self.assertEqual([row['issued'] for row in rows],[first_count,len(extra['tasks']),0,len(r['tasks'])])

    def test_partial_deferred_repair(self):
        r=self.start()
        for f in h.assignments(r)[:4]:
            h.simulate(f,'review')
        deferred=self.step(1800,'--returned',1)
        self.assertEqual((len(deferred['tasks']),deferred['done']),(1,1))
        self.assertGreater(deferred['failed_checkpoints'],0)
        self.assertEqual(self.step(100)['action'],'wait')

    def test_multi_wave(self):
        r=self.start(661,'--parallel',3,'--packets',1,'--slot-mib',512)
        for free in (1844,1332,819):
            for spec in h.assignments(r):
                h.simulate(spec,'review')
            r=self.step(free,'--returned',r['wave'])
            self.assertEqual(len(r.get('tasks',[])),{1844:2,1332:1,819:0}[free])
        self.assertEqual(r['action'],'memory_hold')
        self.assertEqual(len(self.step(12000)['tasks']),3)
