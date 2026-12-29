"""Scope, evidence, and grouping invariants for the 0.7.2 native path."""
import json,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import test_native_064 as h
import demo_072
from vfl_data import js,write_json
from vfl_objects import pack,unpack,matrix,arrange,evidence,portfolio
from vfl_text_groups import collect
from vfl_execution import slices,audit_seed
from vfl_receipts import inspect_bytes,check_file
from vfl_queue import body


class Objects(unittest.TestCase):
    def setUp(self):
        self.rows=[['R'+str(i),'R0' if i else None,'testpoint','TP_'+str(i),
            'if cfg=1 then DMA_CTRL.value=1 check transaction response' if i%2 else
            'if cfg=2 then DMA_CTRL.value=0 check transaction response',
            ['文档',f'F{i+1}',f'G{i+1}'],'confirmed'] for i in range(12)]
        self.view=dict(records=self.rows,kind='pair',units=[['P'+str(i),'R1','R'+str(i)] for i in range(2,12)])

    def test_exact_coordinate_dictionary(self):
        self.rows[0][4]='输出\u3000\n原文 \t {"t":0}  ①'
        self.rows[1][5]=['不同表','F2','G9']
        self.rows[2][4]=''
        self.rows[3][4]=' '
        self.rows[4][5]=['不同表','AA5','AZ5']
        tables,rows=pack(self.rows)
        self.assertTrue(tables['texts'])
        self.assertEqual(unpack(json.loads(js(dict(tables,records=rows)))),self.rows)

    def test_variant_compression(self):
        doc=json.loads(body(self.view,'test',[]))
        cases=doc['objects'][0][4]
        self.assertEqual(len(cases),2)
        self.assertCountEqual([k for keys,*_ in cases for k in keys],[r[0] for r in self.rows[1:]])
        self.assertEqual(self.view['records'],unpack(doc))

    def test_compact_self_check(self):
        with TemporaryDirectory() as tmp:
            key='e'*20
            p=Path(tmp)/(key+'.request.json')
            p.write_text(body(self.view,key,[dict(part=key,lo=0,hi=10)]),encoding='utf-8')
            write_json(p.with_name(key+'.reply.json'),dict(batch=key,marks='!!' + '.'*8,issues=[[[1,2],'T','S','x']]))
            self.assertTrue(check_file(p,key)['valid'])

    def test_compact_issue_retains_edges(self):
        answer=dict(batch='x',marks='!!' + '.'*8,issues=[[[1,2],'T','S','x'],[2,'D','P','y']])
        ok,errors,_=inspect_bytes(self.view,'x',js(answer).encode())
        self.assertEqual(errors,[])
        self.assertEqual([i['refs'] for i in ok['issues']],[['R1','R2'],['R1','R3'],['R1','R3']])
        self.rows[2][4]=' '
        ok,errors,_=inspect_bytes(self.view,'x',js(answer).encode())
        self.assertEqual(errors,[dict(index=1,unit='P2',code='EMPTY_EVIDENCE')])
        self.assertEqual(len(ok['issues']),2)

    def test_cannot_share_false_or_unrelated_results(self):
        for bad in [[[1,1],'T','S','x'],[[1,2],'D','S','x'],[[1,3],'T','S','x'],
                    [[1,False],'T','P','x'],[[1,2],'T','S','x',['R1']]]:
            a=dict(batch='x',marks='!!' + '.'*8,issues=[bad])
            self.assertIsNone(inspect_bytes(self.view,'x',js(a).encode())[0])
        self.view['units'][1][1]='R4'
        a=dict(batch='x',marks='!!' + '.'*8,issues=[[[1,2],'T','S','x']])
        self.assertIsNone(inspect_bytes(self.view,'x',js(a).encode())[0])

    def test_matrix_retains_variants(self):
        self.rows[3][4]+=' v2'
        mat=matrix(self.view)
        self.assertEqual(mat[0][:4],[1,10,'dma_ctrl','value'])
        self.assertEqual(len(mat[0][4]),11)
        self.assertTrue(any(row[-1] for row in mat[0][4]))
        self.assertEqual({tuple(row[2][0]) for row in mat[0][4]},{('cfg','1'),('cfg','2')})
        self.assertEqual(sorted(arrange(self.view)),sorted(self.view['units']))

    def test_chinese_owner_and_unknown(self):
        for obj in ('ez','draw','b0'):
            self.assertEqual(evidence(dict(text=obj+' 的 value=1'),{})[2][0][:2],(obj,'value'))
        self.assertFalse(evidence(dict(text='value=1'),{})[2])
        self.assertEqual(evidence(dict(text='ez 的 value=1'),{'ez':'ez_ctrl'})[2][0][0],'ez_ctrl')

    def test_multi_axis_coverage_counts_each_pair_once(self):
        records={key:dict(record_key=key,text=text) for key,text in [('a','DMA_CTRL.value=0 DMA_CTRL.width=2'),
                 ('b','DMA_CTRL.value=1 DMA_CTRL.width=2'),('c','其他')]}
        info=portfolio(records,{'p':('a','b'),'q':('a','c')},{'p'},{'p'}, {})
        self.assertEqual(info['fallback'],['q'])
        self.assertEqual(info['summary']['grouped_pairs'],1)
        self.assertGreaterEqual(info['summary']['axes'],2)
        self.assertEqual(info['summary']['fallback_reviewed'],0)

    def test_no_pressure_to_fill_20(self):
        view=dict(self.view,units=[[str(i),'R1','R2'] for i in range(200)])
        self.assertEqual(len(list(slices(view,'review'))),1)
        self.assertEqual(len(list(slices(view,'review',True))),2)
        self.assertLessEqual(max(len(k) for k,_ in slices(view,'audit')),96)
        self.rows[1][4]='当 cfg=1 且 a>=1 且 b!=0 或 c=1 时，' + '检查性能'*150
        self.assertLessEqual(max(len(k) for k,_ in slices(view,'review')),96)

    def test_large_index_keeps_all_findings(self):
        rs=[dict(record_key=str(i),parent_key='p'+str(i%4),role='testpoint',source_refs=[dict(sheet='文档')]) for i in range(653)]
        fs=[dict(finding_key=str(i),record_keys=[str(i)],reason='条件遗漏 '+str(i%3),
            priority='P2',status='suspected' if i%5 else 'definite',type='text_anomaly') for i in range(653)]
        snapshot=js(fs)
        groups=collect(fs,rs)
        self.assertEqual(groups['total'],653)
        self.assertEqual(groups['count'],8)
        self.assertEqual(js(fs),snapshot)
        for g in groups['groups']:
            self.assertEqual(len({int(k)%4 for k in g['members']}),1)
            self.assertEqual({fs[int(k)]['status'] for k in g['members']},{g['status']})

    def test_heterogeneous_text_stays_separate(self):
        rows=[dict(record_key=k,parent_key='p',role='testpoint',source_refs=[dict(sheet='a')]) for k in 'abc']
        findings=[dict(finding_key=k,record_keys=[k],reason=r,priority='P2',status='suspected',
            type='text_anomaly') for k,r in zip('abc',['延迟 -2','延迟 2','单位不明'])]
        self.assertEqual(collect(findings,rows)['count'],3)

    def test_full_native_fixture(self):
        with TemporaryDirectory() as root:
            result=demo_072.generate(Path(root)/'demo')
            self.assertLess(result['wire']['encoded_record_bytes'],result['wire']['original_record_bytes'])
            self.assertTrue(result['wire']['object_tables'])
            self.assertEqual(result['text']['total'],8)
