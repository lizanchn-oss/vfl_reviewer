import json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from vfl_index import discover,relation,conditions,behaviors,norm,build,lookup
from vfl_data import connect,get
from vfl_excel import prepare
from vfl_small import confirm_draft,build as prepare_review
from vfl_review import plan,PROFILE
from test_large_vfl import workbook

def record(key,text,mode=None,parent=None,sheet='A',row=4):
 return {'record_key':key,'raw_id':'TP_'+key,'role':'testpoint','role_status':'confirmed','parent_key':parent,'text':text,'fields':{'mode':{'raw_value':mode}} if mode else {},'source_refs':[{'sheet':sheet,'coordinate':'G'+str(row)}]}

def golden():
 rows=[('a','cache_req accepts request when ready','M1'),('b','cache_req accepts request when ready','M1'),('c','当 ready=1 时，mem_rsp 返回有效数据','M1'),('d','当 ready=1 时，mem_rsp 返回无效数据','M1'),('e','if cfg=0 then desc_port accept packet',None),('f','if cfg=1 then desc_port reject packet',None),('g','输出fifo_data结果应有效','M1'),('h','输出fifo_data结果应无效','M1'),('i','scoreboard request accepted in pipe_alpha','M2'),('j','pipe_alpha request accepted by scoreboard','M2'),('k','L2_REQ allow request','M1'),('l','cache_request forbid request','M1'),('m','opaque_pipe request enable','M1'),('n','unknown_bus request disable','M1')]
 rs={k:record(k,t,m,sheet='A' if i%2 else 'B',row=i+4) for i,(k,t,m) in enumerate(rows)}
 positive={tuple(sorted(x)) for x in [('a','b'),('c','d'),('g','h'),('i','j'),('k','l')]}
 controls={('e','f'),('m','n')}
 aliases={'confirmed':{'cache_bus':['L2_REQ','cache_request']},'suspected':{'possible_bus':['opaque_pipe','unknown_bus']}}
 return rs,positive,controls,aliases

class GlobalIndexTests(unittest.TestCase):
 def test_exact_and_preserved_tokens(self):
  rs={'a':record('a','x <= 2 allow'),'b':record('b','x <= 2  allow'),'c':record('c','x < 2 forbid')}
  r=discover(rs);self.assertTrue(any(c['record_keys']==['a','b'] and 'A' in c['paths'] for c in r['candidates']))
  self.assertNotEqual(norm('x < 2'),norm('x <= 2'));self.assertNotEqual(norm('"a  b"'),norm('"a b"'))
 def test_mixed_approximate_and_global_sources(self):
  rs,_,_,a=golden();r=discover(rs,aliases=a)
  c=next(c for c in r['candidates'] if c['record_keys']==['i','j']);self.assertIn('B',c['paths'])
  for c in r['candidates']:
   self.assertEqual(c['source_refs'],[rs[k]['source_refs'] for k in c['record_keys']]);self.assertEqual(c['status'],'pending_review')
 def test_conditions_conservative(self):
  self.assertEqual(relation(record('a','if cfg=0 then allow'),record('b','if cfg=1 then forbid')),'exclusive')
  self.assertEqual(relation(record('a','if cfg=0 then allow'),record('b','if cfg=0 and ready=1 then forbid')),'overlap')
  self.assertEqual(relation(record('a','if cfg=0 then allow'),record('b','if cfg=0 then forbid')),'same')
  self.assertEqual(relation(record('a','output=0'),record('b','output=1')),'unknown')
  self.assertEqual(relation(record('a','if cfg>=0 then allow'),record('b','if cfg=0 then forbid')),'unknown')
 def test_each_opposite_and_parent_object(self):
  from vfl_index import OPPOSITES
  for pos,neg in OPPOSITES:
   r=discover({'a':record('a','gpu_port '+pos,'M1'),'b':record('b','gpu_port '+neg,'M1')})
   self.assertTrue(any('D' in c['paths'] for c in r['candidates']))
  records={'f':{'role':'feature','text':'descriptor_bus interface'},'a':record('a','first wording',parent='f'),'b':record('b','另一个表述',parent='f')}
  self.assertTrue(any('C' in c['paths'] for c in discover(records)['candidates']))
 def test_unparsed_postconditions_remain_unknown(self):
  self.assertEqual(relation(record('a','allow req when ready=0','M1'),record('b','forbid req when ready=1','M1')),'unknown')
 def test_no_negative_substring(self):
  self.assertEqual(behaviors('invalid no-stall 不允许'),{'invalid','no-stall','forbid'})
 def test_aliases_and_dedup(self):
  rs,_,_,a=golden();r=discover(rs,aliases=a)
  pairs=[tuple(c['record_keys']) for c in r['candidates']];self.assertEqual(len(pairs),len(set(pairs)))
  hit=next(c for c in r['candidates'] if c['record_keys']==['k','l']);self.assertIn('D',hit['paths'])
  hit=next(c for c in r['candidates'] if c['record_keys']==['m','n']);self.assertTrue(any(x['evidence']['alias_status']=='suspected' for x in hit['paths']['C']))
 def test_independent_d_retention(self):
  rs={str(i):record(str(i),'if cfg=0 then bus_req '+('allow' if i<8 else 'forbid')) for i in range(10)}
  r=discover(rs,{'top_k':1});self.assertGreater(r['statistics']['by_path']['D'],0);self.assertTrue(r['unreviewed'])
 def test_5000_bounded_candidates_and_gaps(self):
  rs={str(i):record(str(i),'if cfg=0 then global_port '+('accept' if i%2 else 'reject')) for i in range(5000)}
  r=discover(rs);self.assertLess(len(r['candidates']),5000*20);self.assertTrue(any(g['lane']=='D' and len(g['record_keys'])==5000 for g in r['unreviewed']))
 def test_reproducible_ids(self):
  rs,_,_,a=golden();one=discover(rs,aliases=a);two=discover(dict(reversed(list(rs.items()))),aliases=a)
  self.assertEqual({c['candidate_id'] for c in one['candidates']},{c['candidate_id'] for c in two['candidates']})
 def test_route_boundaries(self):
  for rows in (300,500,1000,1001):
   with self.subTest(rows=rows),tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);source=root/'in.xlsx';run=root/'run';workbook(source,rows-3);prepare(source,run)
    mp=confirm_draft(run,'Fixture actual headers',None)
    from vfl_data import normalize,import_corpus
    with connect(run) as db:
     import_corpus(db,normalize(db,json.loads(mp.read_text())))
     if rows<=1000:
      with patch('vfl_index.build',side_effect=AssertionError('Whole invoked index')),patch('vfl_review.budget',side_effect=AssertionError('Whole budget')):r=plan(db,PROFILE)
      self.assertEqual(r['mode'],'whole');self.assertIsNone(get(db,'global_candidates'))
     else:
      r=plan(db,PROFILE);self.assertEqual(r['mode'],'large');self.assertIsNotNone(get(db,'global_candidates'))
      before=get(db,'global_candidates');self.assertEqual(build(db),before)
      with self.assertRaises(ValueError):build(db,{'top_k':1})
      cid=before['candidates'][0]['candidate_id'];data=lookup(db,[cid]);self.assertEqual(len(data['candidates']),1);self.assertEqual(len(data['records']),2)
      with self.assertRaises(ValueError):lookup(db,['nonexistent'])
      self.assertEqual(get(db,'global_candidates'),before)
if __name__=='__main__':unittest.main()
