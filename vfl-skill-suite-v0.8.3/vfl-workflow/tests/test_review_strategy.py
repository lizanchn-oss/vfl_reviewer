"""Strategy/protocol tests. Synthetic receipts are not a model-quality evaluation."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from test_large_vfl import workbook, mapping
from vfl_data import ingest, connect, normalize, import_corpus, get, js, load_records, read_json
from vfl_jobs import audit, claim_task, submit, export_report
from vfl_templates import receipt
from vfl_review import (PROFILE, plan, topics, next_task, status, reset, budget,
                        review_row_stats, WHOLE_ROW_LIMIT, pack_whole_record,
                        unpack_whole_record, whole_hints, compact_index, eligible)


def completed(e,objects=False):
    r=receipt(e);p=e['packet']
    r.update(status='complete',reviewed_record_keys=p['record_keys'],
             conclusion='Synthetic protocol-only receipt',limitations=['Synthetic: not an actual semantic review'],
             checks={k:'done' for k in p['review_checks']},scope_notes='Fixture scope')
    if p['kind']=='whole':r['global_check']='done'
    if p['kind']=='supplement':r['relationship_check']='done'
    if p['kind']=='branch':
        r['relation_gaps']=[]
        r['object_extraction']=[]
        for item in p['records']:
            k=item['record_key'];found=objects and 'mode' in item['text']
            r['object_extraction'].append({'record_key':k,'status':'done' if found else 'no_object','reason':'Fixture annotation'})
            if found:r['objects'].append({'record_key':k,'name':'mode','quote':'mode','attribute':None})
    return r


class ReviewStrategy(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.source=self.root/'input.xlsx';workbook(self.source,12)
        self.run=self.root/'run';ingest(self.source,self.run);self.db=connect(self.run)
        self.corpus=normalize(self.db,mapping(self.db,12));import_corpus(self.db,self.corpus)

    def tearDown(self):self.db.close();self.tmp.cleanup()

    def finish(self,kind,objects=False):
        while True:
            e=claim_task(self.db,self.run,'fixture',kind=kind)
            if not e.get('packet'):break
            submit(self.db,self.run,completed(e,objects))

    def plan_large_fixture(self, profile):
        # This small synthetic fixture exercises Large internals by temporarily
        # treating it as over the production Whole threshold. Production threshold stays 1000.
        with patch('vfl_review.WHOLE_ROW_LIMIT', 0):
            return plan(self.db, profile, 'large')

    def test_whole_single_task_and_source_key_report(self):
        result=plan(self.db,PROFILE)
        self.assertEqual(result['mode'],'whole');self.assertEqual(result['tasks'],{'whole':{'pending':1}})
        e=claim_task(self.db,self.run,'x',kind='whole')
        self.assertTrue(all(k.startswith('R') for k in e['packet']['record_keys']))
        raw=load_records(self.db)
        self.assertEqual({x['text'] for x in raw.values()}, {x['text'] for x in e['packet']['records']})
        submit(self.db,self.run,completed(e))
        a=audit(self.db);self.assertTrue(a['declared_review_complete'])
        self.assertEqual(a['locally_reviewed_unique_records'],14)
        saved=json.loads(self.db.execute('SELECT result FROM tasks').fetchone()[0])
        self.assertEqual(set(saved['reviewed_record_keys']),set(raw))
        self.assertFalse(any(saved['reviewed_record_keys'][0]==k for k in e['packet']['record_keys']))
        with self.assertRaises(ValueError):topics(self.db)
        out=self.root/'report';export_report(self.db,self.run,out)
        self.assertEqual(read_json(out/'review.json')['review_summary']['mode'],'whole')
        self.assertIn('complete_in_declared_scope',(out/'review.html').read_text())

    def test_whole_transport_roundtrip_preserves_source_fields(self):
        plan(self.db,PROFILE)
        p=json.loads(self.db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()[0])
        original=compact_index(self.db)
        self.assertEqual(p['record_field_defaults']['role_status'],'confirmed')
        self.assertIsInstance(p['records'][0]['source_refs'],dict)
        for r in p['records'] + p['context_records']:
            self.assertEqual(unpack_whole_record(r,p['record_field_defaults']),original[r['record_key']])
        self.assertEqual(p['review_checks'],['duplicate','conflict','historical_remnant'])
        self.assertEqual(set(p['record_keys']),{r['record_key'] for r in p['records']})

    def test_whole_source_extras_and_missing_status_fields_are_lossless(self):
        r={'record_key':'R000001','role':'testpoint','raw_id':'TP_ID','text':'value 1 or 2',
           'source_refs':[{'sheet':'vmm_planner','coordinate':'G4','merge_anchor':'G3'}],
           'parent_status':None,'role_status':'confirmed','conditions':[{'mode':'A'}],
           'fields':{'bitwidth':32}}
        packed=pack_whole_record(r)
        self.assertIsInstance(packed['source_refs'],list)
        self.assertIn('record_fields_absent',packed)
        self.assertEqual(unpack_whole_record(packed),r)
        r['source_refs']=[{'sheet':'vmm!planner','coordinate':'G4'},
                          {'sheet':'other','coordinate':'C55'},
                          {'sheet':'vmm!planner','coordinate':'F4'}]
        self.assertEqual(unpack_whole_record(pack_whole_record(r)),r)
        # A known default is omitted, but an explicit unknown value is retained.
        self.assertNotIn('role_status',pack_whole_record(r))
        self.assertIsNone(pack_whole_record(r)['parent_status'])

    def test_whole_hints_bounded_without_discarding_any_review_records(self):
        index={}
        for i in range(260):
            key=f'R{i:06d}'
            index[key]={'record_key':key,'role':'testpoint','role_status':'confirmed',
                        'raw_id':f'ID{i%30}', 'text':f'  Buffer {i%40}  VALID  '}
        keys=list(index)
        hints=whole_hints(index,keys,max_groups=12,max_members=4)
        self.assertEqual(hints['groups_found'],70)
        self.assertEqual(len(hints['groups']),12)
        self.assertEqual(hints['groups_not_listed'],58)
        self.assertTrue(all(len(g['record_keys'])<=4 for g in hints['groups']))
        self.assertTrue(all(g['member_count']==len(g['record_keys'])+g['undisplayed_members'] for g in hints['groups']))
        self.assertEqual(len(keys),260)
        # Hint generation never edits records or invents semantic findings.
        self.assertEqual(len(index),260)
        self.assertNotIn('findings',hints)

    def test_whole_protocol_evidence_receipt_survives_compact_transport(self):
        plan(self.db, PROFILE)
        e=claim_task(self.db,self.run,'fixture',kind='whole')
        r=completed(e)
        keys=[x['record_key'] for x in e['packet']['records'] if x['role']=='testpoint']
        self.assertGreaterEqual(len(keys),2)
        text=e['packet']['records'][2]['text']
        self.assertTrue(text)
        r['findings']=[{'type':'duplicate','status':'suspected','priority':'P2',
             'reason':'Protocol test: no semantic claim','record_keys':keys[:2],
             'evidence':[{'record_key':keys[0],'quote':text[:min(5,len(text))]}]}]
        # Use an exact quote from the referenced record, rather than an assumed equal string.
        first=next(x for x in e['packet']['records'] if x['record_key']==keys[0])
        r['findings'][0]['evidence'][0]['quote']=first['text'][:min(5,len(first['text']))]
        # A Whole finding must link both implicated records with verbatim evidence.
        second=next(x for x in e['packet']['records'] if x['record_key']==keys[1])
        r['findings'][0]['evidence'].append({'record_key':keys[1],
            'quote':second['text'][:min(5,len(second['text']))] if second['text'] else second['raw_id'],
            **({'field':'raw_id'} if not second['text'] else {})})
        self.assertEqual(submit(self.db,self.run,r)['status'],'complete')
        self.assertEqual(len(audit(self.db)['findings']),1)

    def test_two_hundred_forty_rows_no_pre_split(self):
        source=self.root/'240.xlsx';workbook(source,240);run=self.root/'r240';ingest(source,run)
        with connect(run) as db:
            import_corpus(db,normalize(db,mapping(db,240)))
            result=plan(db,PROFILE,'whole')
            self.assertEqual(result['tasks'],{'whole':{'pending':1}})
            p=json.loads(db.execute('SELECT packet FROM tasks').fetchone()[0])
            self.assertEqual(len(p['records']),242)

    def test_whole_explicit_oversize_does_not_split(self):
        # Even an impossibly low budget is neither computed nor enforced for Whole.
        st=plan(self.db,{**PROFILE,'input_limit':1,'context_limit':100},'whole')
        self.assertEqual(st['mode'],'whole')
        self.assertEqual(st['tasks'],{'whole':{'pending':1}})
        self.assertIsNone(st['budget'])
        self.assertEqual(st['whole_budget_policy'],'disabled')
        e=claim_task(self.db,self.run,'x',kind='whole')
        self.assertIsNotNone(e.get('packet'))
        self.assertIsNone(e['packet']['budget']['payload_units'])
        self.assertEqual(e['packet']['budget']['enforcement'],'disabled')

    def test_auto_large_primary_coverage(self):
        r=self.plan_large_fixture({**PROFILE,'input_limit':6500})
        self.assertEqual(r['mode'],'large')
        keys=[]
        for row in self.db.execute('SELECT packet FROM tasks'):
            p=json.loads(row[0]);keys+=p['record_keys']
            avail={r['record_key'] for r in p['records']+p['context_records']}
            for x in p['records']:
                if x.get('parent_key'):self.assertIn(x['parent_key'],avail)
        self.assertEqual(len(keys),14);self.assertEqual(len(set(keys)),14)

    def test_auto_small_budget_does_not_silently_route_large(self):
        st=plan(self.db,{**PROFILE,'input_limit':1,'context_limit':100})
        self.assertEqual(st['mode'],'whole')
        self.assertEqual(st['tasks'],{'whole':{'pending':1}})
        p=json.loads(self.db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()[0])
        self.assertEqual(len(p['record_keys']),14)
        self.assertEqual(p['budget']['enforcement'],'disabled')

    def test_explicit_large_rejected_at_1000_rows(self):
        with patch('vfl_review.review_row_stats', return_value={
            'source_content_rows':1000,'by_sheet':{'vmm_planner':1000},
            'count_basis':'fixture','whole_row_limit':WHOLE_ROW_LIMIT,
            'note':'fixture'}):
            with self.assertRaisesRegex(ValueError, '1000'):
                plan(self.db, PROFILE, 'large')

    def test_explicit_whole_above_1000_remains_unsplit_without_budget(self):
        with patch('vfl_review.review_row_stats', return_value={
            'source_content_rows':1001,'by_sheet':{'vmm_planner':1001},
            'count_basis':'fixture','whole_row_limit':WHOLE_ROW_LIMIT,
            'note':'fixture'}), patch('vfl_review.budget', side_effect=AssertionError('Whole must not budget-check')):
            result=plan(self.db, PROFILE, 'whole')
        self.assertEqual(result['mode'],'whole')
        self.assertEqual(set(result['tasks']), {'whole'})

    def test_auto_boundary_1000_is_whole_1001_is_large(self):
        roomy={**PROFILE,'context_limit':2000000}
        for rows, expected in ((1000,'whole'), (1001,'large')):
            count=rows-3  # two headers + one Feature row in fixture
            source=self.root/f'{rows}.xlsx';workbook(source,count)
            run=self.root/f'r{rows}';ingest(source,run)
            with connect(run) as db:
                import_corpus(db,normalize(db,mapping(db,count)))
                profile={**PROFILE,'context_limit':100,'input_limit':1} if rows==1000 else roomy
                st=plan(db,profile)
                self.assertEqual(st['mode'],expected)
                self.assertEqual(st['row_stats']['source_content_rows'],rows)
                self.assertEqual(st['row_stats']['by_sheet'],{'vmm_planner':rows})
                self.assertEqual(st['row_stats']['whole_row_limit'],WHOLE_ROW_LIMIT)
                self.assertEqual(set(st['tasks']),{'whole'} if rows==1000 else {'branch'})
                self.assertIsNone(get(db,'review_plan')['whole_payload_units'] if rows==1001 else None)

    def test_format_only_rows_do_not_change_route(self):
        from openpyxl import load_workbook
        from openpyxl.styles import PatternFill
        source=self.root/'styled.xlsx';workbook(source,12)
        w=load_workbook(source);w.active['A501'].fill=PatternFill(fill_type='solid',fgColor='CCCCCC');w.save(source)
        run=self.root/'styled_run';ingest(source,run)
        with connect(run) as db:
            m=mapping(db,12);m['regions'][0]['end_row']=501
            import_corpus(db,normalize(db,m))
            st=plan(db,PROFILE)
            self.assertEqual(st['mode'],'whole')
            self.assertEqual(st['row_stats']['source_content_rows'],15)

    def test_multiple_vfl_sheets_sum_rows(self):
        from openpyxl import load_workbook
        for count, expected in ((497,'whole'),(498,'large')):
            source=self.root/f'multisheet{count}.xlsx';workbook(source,count)
            w=load_workbook(source);w.copy_worksheet(w.active).title='vfl_secondary';w.save(source)
            run=self.root/f'multi{count}';ingest(source,run)
            with connect(run) as db:
                m=mapping(db,count);second=json.loads(js(m['regions'][0]));second['sheet']='vfl_secondary';m['regions'].append(second)
                import_corpus(db,normalize(db,m))
                st=plan(db,{**PROFILE,'context_limit':2000000})
                self.assertEqual(st['row_stats']['source_content_rows'],2*(count+3))
                self.assertEqual(st['mode'],expected)

    def test_explicit_large_override_small(self):
        with self.assertRaisesRegex(ValueError, 'Whole is mandatory'):
            plan(self.db,PROFILE,'large')
        self.assertIsNone(get(self.db,'review_plan'))
        self.assertEqual(self.db.execute('SELECT count(*) FROM tasks').fetchone()[0],0)

    def test_topics_group_no_pairs(self):
        self.plan_large_fixture(PROFILE);self.finish('branch',True)
        result=topics(self.db);t=get(self.db,'topic_index')
        self.assertEqual(t['pair_tasks'],0)
        self.assertLess(t['topic_tasks'],12*11//2)
        self.assertEqual(t['group_count'],1) # all mode source records form one topic
        self.finish('topic');self.finish('supplement')
        # New candidate retrieval explicitly retains truncation gaps, even when the old topic completes.
        self.assertTrue(t['global_retrieval_gaps'])
        self.assertFalse(audit(self.db)['declared_review_complete'])
        self.assertEqual(status(self.db)['mode'],'large')

    def test_oversized_topic_gaps_remain_incomplete(self):
        self.plan_large_fixture({**PROFILE,'max_topic_records':4});self.finish('branch',True);topics(self.db)
        self.assertTrue(get(self.db,'topic_index')['oversized_groups'])
        self.finish('topic');self.finish('supplement')
        self.assertFalse(audit(self.db)['declared_review_complete'])
        self.assertEqual(audit(self.db)['review_summary']['status'],'incomplete')

    def test_unknown_objects_not_silently_completed(self):
        self.plan_large_fixture(PROFILE);e=claim_task(self.db,self.run,'x',kind='branch');r=completed(e)
        r['object_extraction'][0]['status']='unknown';submit(self.db,self.run,r);topics(self.db)
        self.finish('supplement');self.finish('topic')
        self.assertFalse(audit(self.db)['declared_review_complete'])

    def test_whole_requires_global_and_checklist(self):
        plan(self.db,PROFILE);e=claim_task(self.db,self.run,'x',kind='whole')
        r=completed(e);r['global_check']='not_run'
        with self.assertRaises(ValueError):submit(self.db,self.run,r)
        r=completed(e);r['checks']['conflict']='not_run'
        with self.assertRaises(ValueError):submit(self.db,self.run,r)
        with self.assertRaises(ValueError):submit(self.db,self.run,receipt(e) | {'status':'complete'})

    def test_findings_expanded_without_altering_quote(self):
        plan(self.db,PROFILE);e=claim_task(self.db,self.run,'x',kind='whole');r=completed(e)
        item=e['packet']['records'][-1]
        r['findings']=[{'type':'conflict','status':'suspected','priority':'P2','record_keys':[item['record_key']],
                       'reason':'Fixture','evidence':[{'record_key':item['record_key'],'quote':item['text']}]}]
        submit(self.db,self.run,r);f=audit(self.db)['findings'][0]
        self.assertIn(f['record_keys'][0],load_records(self.db));self.assertEqual(f['evidence'][0]['quote'],item['text'])

    def test_whole_next_ignores_context_headroom_even_if_supplied(self):
        plan(self.db,{**PROFILE,'context_limit':100,'input_limit':1})
        result=next_task(self.db,self.run,self.root/'whole_task.json','s1',current_input=193894)
        self.assertIn('task_file',result)
        self.assertEqual(result['kind'],'whole')
        self.assertEqual(result['records'],14)
        self.assertTrue((self.root/'whole_task.json').exists())
        # Any platform rejection is outside this helper: no automatic Large switch.
        self.assertEqual(status(self.db)['mode'],'whole')
        self.assertIsNone(status(self.db)['budget'])

    def test_whole_budget_counter_not_called(self):
        with patch('vfl_review.budget',side_effect=AssertionError('budget evaluated')):
            with patch('vfl_review.measure',side_effect=AssertionError('whole packet measured')):
                plan(self.db,PROFILE)
        with patch('vfl_jobs.measure',side_effect=AssertionError('claim envelope measured')):
            e=claim_task(self.db,self.run,'x',kind='whole')
            self.assertIsNotNone(e.get('packet'))

    def test_session_guard_and_headroom(self):
        self.plan_large_fixture(PROFILE)
        a=next_task(self.db,self.run,self.root/'task.json','s1',current_input=193894)
        self.assertTrue(a['handoff_required']);self.assertFalse((self.root/'task.json').exists())
        a=next_task(self.db,self.run,self.root/'task.json','s1')
        self.assertIn('task_file',a)
        b=next_task(self.db,self.run,self.root/'task2.json','s1')
        self.assertTrue(b['handoff_required'])

    def test_failed_write_returns_lease(self):
        plan(self.db,PROFILE);bad=self.root/'file';bad.write_text('x')
        with self.assertRaises(OSError):next_task(self.db,self.run,bad/'task.json','s1')
        self.assertEqual(self.db.execute("SELECT count(*) FROM tasks WHERE state='running'").fetchone()[0],0)
        self.assertIn('task_file',next_task(self.db,self.run,self.root/'task.json','s1'))

    def test_rules_and_source_changes_and_reset(self):
        plan(self.db,PROFILE);e=claim_task(self.db,self.run,'x',kind='whole')
        with patch('vfl_jobs.rules_fingerprint',return_value='changed'):
            with self.assertRaises(ValueError):submit(self.db,self.run,completed(e))
        reset(self.db);plan(self.db,PROFILE)
        with self.assertRaises(ValueError):submit(self.db,self.run,completed(e))
        self.corpus['records'][-1]['basis']='updated explanation';import_corpus(self.db,self.corpus)
        self.assertIsNone(get(self.db,'review_plan'))
        self.assertFalse(audit(self.db)['declared_review_complete'])

    def test_split_residual_does_not_claim_global_completion(self):
        self.plan_large_fixture({**PROFILE,'max_topic_records':4});self.finish('branch',False);topics(self.db)
        self.finish('topic');self.finish('supplement')
        self.assertIn('residual',{g['group_id'] for g in get(self.db,'topic_index')['oversized_groups']})
        self.assertFalse(audit(self.db)['declared_review_complete'])

    def test_legacy_review_cannot_mix_with_modern(self):
        from vfl_jobs import plan_local,build_cross,reset_tasks
        plan(self.db,PROFILE)
        with self.assertRaises(ValueError):plan_local(self.db,20000,'utf8-bytes','legacy')
        with self.assertRaises(ValueError):build_cross(self.db)
        with self.assertRaises(ValueError):reset_tasks(self.db,'local')

    def test_branch_split_gap_survives_empty_topic_index(self):
        self.plan_large_fixture({**PROFILE,'input_limit':6500})
        self.finish('branch',False);topics(self.db);self.finish('topic');self.finish('supplement')
        self.assertTrue(get(self.db,'review_plan')['branch_splits'])
        self.assertFalse(audit(self.db)['declared_review_complete'])

    def test_concurrent_session_allowance(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        self.plan_large_fixture({**PROFILE,'input_limit':6500})
        barrier=threading.Barrier(2)
        def worker(i):
            with connect(self.run) as db:
                barrier.wait()
                return next_task(db,self.run,self.root/f'task{i}.json','same')
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(worker,[1,2]))
        self.assertEqual(sum('task_file' in r for r in results),1)
        self.assertEqual(get(self.db,'review_sessions')['same'],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM tasks WHERE state='running'").fetchone()[0],1)

    def test_concurrent_distinct_session_counts_preserved(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        self.plan_large_fixture({**PROFILE,'input_limit':6500})
        barrier=threading.Barrier(2)
        def worker(i):
            with connect(self.run) as db:
                barrier.wait()
                return next_task(db,self.run,self.root/f'task{i}.json',f's{i}')
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(worker,[1,2]))
        self.assertTrue(all('task_file' in r for r in results))
        self.assertEqual(get(self.db,'review_sessions'),{'s1':1,'s2':1})

    def test_profile_rejects_invalid_or_overcommitted(self):
        for p in ({**PROFILE,'context_limit':None},{**PROFILE,'context_limit':32000},{**PROFILE,'input_limit':-1}):
            with self.assertRaises(ValueError):budget(p)

    def test_small_adjacent_feature_groups_combine(self):
        result=self.plan_large_fixture(PROFILE)
        self.assertEqual(result['tasks'],{'branch':{'pending':1}})

if __name__=='__main__':unittest.main()
