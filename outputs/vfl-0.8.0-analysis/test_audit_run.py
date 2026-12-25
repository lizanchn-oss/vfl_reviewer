import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from audit_run import analyze, memory_slots, union, NS


class Audit(unittest.TestCase):
    def test_overlap(self):
        self.assertEqual(union([(30,40),(1,4),(2,9),(9,11)]),[[1,11],[30,40]])

    def test_limit(self):
        for used, expected in [(80,[9,10,10]),(90,[3,6,10]),(92.6,[1,3,6])]:
            m={}
            for prefix in ('','effective_'):
                m[prefix+'total_mib']=32768
                m[prefix+'available_mib']=int((100-used)*32768/100)
            r=dict(memory=m,cap=10,active=0,unstarted=0)
            self.assertEqual([memory_slots(r,n) for n in (512,256,128)],expected)
            m['pressure']='warning'
            self.assertEqual(memory_slots(r,128),1)

    def test_real_export_layout(self):
        for name in ['native-report','objects/report']:
            folder=Path(__file__).resolve().parent.parent/'vfl-0.8.0'/'demo'/name
            if not folder.exists():
                self.skipTest('Requires adjacent release fixture')
            result=analyze(folder)
            self.assertAlmostEqual(result['timing']['span_s'],result['timing']['recorded_elapsed_s'],delta=.006)
            self.assertEqual(result['phases']['review']['first_collection_pass_pct'],100)

    def test_missing(self):
        attempts=[]
        pieces=[]
        for i,pattern in enumerate(['xxx','oxx','oxo','ooo']):
            attempts.append(dict(token=i,group_id=i,wave=i//2,phase='review',bytes=500,
                                 result='unknown' if i==0 else 'observed',attempt=int(i==3),
                                 reason='MISSING' if i==3 else None,
                                 issued_ns=(i//2*100+1)*NS,received_ns=(i//2*100+85)*NS,
                                 start_ns=(i//2*100+5)*NS,end_ns=(i//2*100+35+10*(i%2))*NS))
            for j,v in enumerate(pattern):
                pieces.append(dict(token=i,lo=j,hi=j+1,error='missing' if v=='x' else None,accepted=int(v=='o')))
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'native-performance.json').write_text('{}')
            for k,v in [('attempts',attempts),('checkpoints',pieces),('memory',[]),('worker-checks',[dict(token=1,parts=3,failed=2)])]:
                (root/('native-'+k+'.jsonl')).write_text(''.join(json.dumps(r)+'\n' for r in v))
            report=analyze(root)
        self.assertEqual(report['timing']['no_outstanding_group_s'],16)
        self.assertEqual(report['timing']['unknown_file_groups'],1)
        self.assertEqual(report['waves'][1]['last_two_write_gap_s'],10)
        self.assertNotIn('last_two_write_gap_s',report['waves'][0])
        self.assertEqual(report['missing']['whole_groups_missing'],1)
        self.assertEqual(report['missing']['suffix_only_segments'],2)
        self.assertEqual(report['missing']['other_partial_segments'],1)
        self.assertEqual(report['missing']['checked_missing_segments'],2)
        self.assertEqual(report['retry_bytes_pct'],25)
        self.assertEqual(report['retry_by_trigger']['MISSING']['bytes'],500)
        self.assertEqual(report['phases']['review']['self_pass_pct_for_checked_first'],33.33)


if __name__=='__main__':
    unittest.main()
