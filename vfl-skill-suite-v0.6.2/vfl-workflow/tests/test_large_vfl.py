"""Executable regression tests; synthetic receipts test protocol, not AI accuracy."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from vfl_data import connect, get, ingest, inspect, import_corpus, normalize, js
from vfl_jobs import audit, build_cross, claim_task, export_report, measure, plan_local, raw_windows, requeue, reset_tasks, submit


def workbook(path,count=8,extra=False):
    from openpyxl import Workbook
    w=Workbook();s=w.active;s.title='vmm_planner'
    s.append(['hvp plan memsys','feature','skip','feature','skip','feature','skip','version'])
    s.append(['plan',None,'Feature discrption特性描述',None,'Subfeature discrption子特性描述',None,'Testpoint description测试点说明','适用版本'])
    s.append([None,'FL_MAIN','主功能','FL_MODE','mode 字段合法性'])
    for i in range(count):
        s.append([None,None,None,None,None,'TP_'+str(i),'mode 字段在模式 '+str(i)+' 下验证合法值 0、2','V1'])
    if extra:
        s['F4']='DUP';s['F5']='DUP'
        s['G6']='</script><script>alert(1)</script>'
        s['F7']=None
        s['G8']='=1+1'
        s.row_dimensions[5].hidden=True
        s.merge_cells('B3:B6')
        h=w.create_sheet('隐藏');h.sheet_state='hidden';h['A1']='未分配内容'
    w.save(path)


def mapping(db,count=8):
    return {'source_sha256':get(db,'source')['sha256'],'confirmed':True,'basis':'Fixture layout verified from headers',
      'regions':[{'sheet':'vmm_planner','start_row':1,'end_row':count+3,
        'columns':{'l1_id':'B','l1_text':'C','l2_id':'D','l2_text':'E','tp_id':'F','tp_text':'G'},
        'field_columns':{},'row_overrides':{'1':{'kind':'auxiliary','reason':'tool header'},'2':{'kind':'auxiliary','reason':'description header'}}}]}


def receipt(export,status='complete',reviewed=None,objects=None):
    p=export['packet'];keys=p['record_keys'] if reviewed is None else reviewed
    return {'receipt':export['receipt'],'status':status,'reviewed_record_keys':keys,
            'limitations':['Synthetic receipt: validates protocol only, not semantic correctness'],
            'conclusion':'Fixture review receipt','findings':[], 'objects':objects or [],
            'object_extraction':[{'record_key':k,'status':'done' if objects and any(o['record_key']==k for o in objects) else 'no_object',
                                  'reason':'Fixture protocol annotation'} for k in keys]}


class LargeVFL(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.source=self.root/'input.xlsx';workbook(self.source)
        self.run=self.root/'run';ingest(self.source,self.run);self.db=connect(self.run)
        self.corpus=normalize(self.db,mapping(self.db));import_corpus(self.db,self.corpus)

    def tearDown(self):
        self.db.close();self.tmp.cleanup()

    def finish_local(self,budget=7000):
        plan_local(self.db,budget,'utf8-bytes','test')
        while True:
            e=claim_task(self.db,self.run,'fixture',kind='local')
            if not e.get('packet'):break
            submit(self.db,self.run,receipt(e))

    def test_raw_capture_metadata_and_unknowns(self):
        src=self.root/'extra.xlsx';workbook(src,extra=True)
        run=self.root/'extra';ingest(src,run)
        with connect(run) as db:
            cat=inspect(db)
            self.assertEqual(cat['sheets'][1]['state'],'hidden')
            self.assertIn('B3:B6',cat['sheets'][0]['merges'])
            formula=next(c for c in inspect(db,'vmm_planner',8,8)['cells'] if c['coordinate']=='G8')
            self.assertIsNotNone(formula['formula'])
            self.assertIn(formula['cache_state'],('missing','present_empty'))
            corpus=normalize(db,mapping(db));import_corpus(db,corpus)
            a=audit(db)
            self.assertGreater(a['unknown_or_unaudited_cells'],0)
            self.assertLess(a['unique_nonempty_testpoint_ids'],a['testpoint_count'])
            self.assertFalse(a['declared_review_complete'])

    def test_single_sided_explicit_override(self):
        src=self.root/'single.xlsx';workbook(src,extra=True);run=self.root/'single';ingest(src,run)
        with connect(run) as db:
            m=mapping(db);m['regions'][0]['row_overrides']['7']={'kind':'independent_testpoint','reason':'Verified independent source row'}
            import_corpus(db,normalize(db,m))
            self.assertEqual(audit(db)['no_id_testpoints'],1)

    def test_reject_paraphrase_and_missing_parent(self):
        c=json.loads(js(self.corpus));c['records'][-1]['text']='invented'
        with self.assertRaises(ValueError):import_corpus(self.db,c)
        c=json.loads(js(self.corpus));c['records'][-1]['parent_key']='absent'
        with self.assertRaises(ValueError):import_corpus(self.db,c)

    def test_packets_cover_exactly_once_and_budget(self):
        plan_local(self.db,5500,'utf8-bytes','test')
        seen=[]
        while True:
            e=claim_task(self.db,self.run,'fixture',kind='local')
            if not e.get('packet'):break
            self.assertLessEqual(measure(e,'utf8-bytes'),5500)
            seen+=e['packet']['record_keys']
            for r in e['packet']['records']:
                if r.get('parent_key'):
                    self.assertIn(r['parent_key'],{x['record_key'] for x in e['packet']['context_records']+e['packet']['records']})
            submit(self.db,self.run,receipt(e))
        self.assertEqual(len(seen),len(set(seen)))
        self.assertEqual(len(seen),10)

    def test_incomplete_and_forged_receipts_rejected(self):
        plan_local(self.db,7000,'utf8-bytes','test');e=claim_task(self.db,self.run,'fixture',kind='local')
        r=receipt(e);r['reviewed_record_keys']=[]
        with self.assertRaises(ValueError):submit(self.db,self.run,r)
        r=receipt(e);r['receipt']={**r['receipt'],'packet_sha256':'wrong'}
        with self.assertRaises(ValueError):submit(self.db,self.run,r)
        r=receipt(e);r.pop('object_extraction')
        with self.assertRaises(ValueError):submit(self.db,self.run,r)
        r=receipt(e);r['findings']=[{'type':'conflict','status':'definite','priority':'P1','reason':'x',
          'record_keys':e['packet']['record_keys'],'evidence':[{'record_key':e['packet']['record_keys'][0],'quote':'not in source'}]}]
        with self.assertRaises(ValueError):submit(self.db,self.run,r)
        submit(self.db,self.run,receipt(e))
        with self.assertRaises(ValueError):submit(self.db,self.run,receipt(e))

    def test_lease_resume_and_partial(self):
        plan_local(self.db,7000,'utf8-bytes','test');e=claim_task(self.db,self.run,'one',kind='local')
        with self.db:self.db.execute('UPDATE tasks SET lease=0 WHERE id=?',(e['receipt']['task_id'],))
        fresh=claim_task(self.db,self.run,'two',kind='local')
        self.assertEqual(fresh['receipt']['task_id'],e['receipt']['task_id'])
        with self.assertRaises(ValueError):submit(self.db,self.run,receipt(e))
        submit(self.db,self.run,receipt(fresh,'partial',[]))
        requeue(self.db,fresh['receipt']['task_id'])
        self.assertFalse(audit(self.db)['declared_review_complete'])

    def test_source_and_corpus_changes_invalidate(self):
        plan_local(self.db,7000,'utf8-bytes','test');e=claim_task(self.db,self.run,'one',kind='local')
        c=json.loads(js(self.corpus));c['records'][-1]['basis']='Updated interpretation'
        import_corpus(self.db,c)
        with self.assertRaises(ValueError):submit(self.db,self.run,receipt(e))
        self.assertEqual(self.db.execute('SELECT count(*) FROM tasks').fetchone()[0],0)
        self.source.write_bytes(self.source.read_bytes()+b'changed')
        with self.assertRaises(ValueError):claim_task(self.db,self.run,'one')
        self.assertFalse(audit(self.db)['source_integrity']['valid'])

    def test_oversize_not_truncated(self):
        plan_local(self.db,1400,'utf8-bytes','test',reserve=300)
        states=dict(audit(self.db)['tasks']['local'])
        self.assertGreater(states.get('blocked',0),0)
        for r in self.db.execute('SELECT packet FROM tasks'):
            p=json.loads(r[0]);self.assertTrue(p['records'])

    def test_cross_caps_explicit_and_reset(self):
        self.finish_local()
        x=build_cross(self.db,max_pairs=1,posting_limit=100,similarity=0)
        self.assertTrue(x['pair_limit_hit'])
        self.assertFalse(audit(self.db)['declared_review_complete'])
        reset_tasks(self.db,'cross')
        self.assertIsNone(get(self.db,'cross_index'))

    def test_structure_windows_after_import(self):
        result=raw_windows(self.db,8000,'utf8-bytes',rows_per_window=40,overlap=1)
        self.assertGreater(result['windows'],0)
        primary=[]
        for r in self.db.execute("SELECT packet FROM tasks WHERE kind='structure'"):
            primary+=json.loads(r[0])['primary_rows']
        self.assertEqual(sorted(primary),list(range(1,12)))
        self.assertEqual(len(primary),len(set(primary)))

    def test_candidate_parent_prevents_full_completion(self):
        self.corpus['records'][-1]['parent_status']='candidate';import_corpus(self.db,self.corpus)
        self.finish_local();build_cross(self.db,posting_limit=100,similarity=1)
        while True:
            e=claim_task(self.db,self.run,'fixture',kind='cross')
            if not e.get('packet'):break
            submit(self.db,self.run,receipt(e))
        self.assertFalse(audit(self.db)['declared_review_complete'])

    def test_report_retains_source_and_escapes_script(self):
        src=self.root/'hostile.xlsx';workbook(src,extra=True);run=self.root/'hostile';ingest(src,run)
        with connect(run) as db:
            import_corpus(db,normalize(db,mapping(db)))
            out=self.root/'report';export_report(db,run,out)
            txt=(out/'review.html').read_text()
            embedded=re.search(r'<script type="application/json" id="data">(.*?)</script>',txt,re.S)[1]
            self.assertNotIn('</script>',embedded)
            self.assertIn('alert(1)',js(json.loads(embedded)))
            self.assertEqual(len(json.loads(embedded)['original']['source_audit']),audit(db)['raw_relevant_cells'])



    def test_empty_text_and_reverse_audit_rejected(self):
        c=json.loads(js(self.corpus));c['records'][-1]['text']='';c['records'][-1].pop('text_source_refs')
        with self.assertRaises(ValueError):import_corpus(self.db,c)
        c=json.loads(js(self.corpus));a=next(a for a in c['cell_audit'] if a['category']=='record')
        a.update(category='auxiliary',record_keys=[])
        with self.assertRaises(ValueError):import_corpus(self.db,c)

    def test_rule_changes_invalidate_completed_work(self):
        from unittest.mock import patch
        self.finish_local()
        with patch('vfl_jobs.rules_fingerprint',return_value='new-rules'):
            self.assertFalse(audit(self.db)['rules_integrity']['valid'])
            with self.assertRaises(ValueError):build_cross(self.db)

    def test_receipt_delivery_failure_returns_task(self):
        from vfl_large import main
        plan_local(self.db,7000,'utf8-bytes','test')
        invalid=self.root/'not_a_directory';invalid.write_text('x')
        result=main(['--run',str(self.run),'--out',str(invalid/'packet.json'),'next','--worker','fixture'])
        self.assertEqual(result,2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM tasks WHERE state='running'").fetchone()[0],0)
        self.assertIsNotNone(claim_task(self.db,self.run,'fixture').get('packet'))

    def test_different_findings_preserved(self):
        plan_local(self.db,7000,'utf8-bytes','test');e=claim_task(self.db,self.run,'fixture',kind='local')
        r=receipt(e);record=e['packet']['records'][0]
        f={'type':'duplicate','status':'suspected','priority':'P3','record_keys':[record['record_key']],
           'reason':'different decisions must survive','evidence':[{'record_key':record['record_key'],'quote':record['text']}]}
        r['findings']=[f,{**f,'status':'definite','priority':'P1'}]
        submit(self.db,self.run,r)
        self.assertEqual(len(audit(self.db)['findings']),2)

    def test_phonetic_rich_text_not_part_of_source_text(self):
        import zipfile
        original=self.root/'phonetic.xlsx'
        with zipfile.ZipFile(self.source) as z,zipfile.ZipFile(original,'w') as out:
            for name in z.namelist():
                data=z.read(name)
                if name=='xl/worksheets/sheet1.xml':
                    data=data.replace(b'<is><t>TP_0</t></is>',b'<is><t>TP_0</t><rPh sb="0" eb="4"><t>phonetic</t></rPh></is>')
                out.writestr(name,data)
        run=self.root/'phonetic-run';ingest(original,run)
        with connect(run) as db:
            cells=inspect(db,'vmm_planner',4,4)['cells']
            self.assertEqual(next(c['value'] for c in cells if c['coordinate']=='F4'),'TP_0')


    def test_explicit_cross_branch_context_is_included(self):
        c=json.loads(js(self.corpus));c['records'][-1]['context_record_keys']=[c['records'][2]['record_key']]
        import_corpus(self.db,c);plan_local(self.db,5500,'utf8-bytes','test')
        target=c['records'][-1]['record_key'];context=c['records'][2]['record_key']
        for row in self.db.execute("SELECT packet FROM tasks WHERE kind='local'"):
            packet=json.loads(row[0])
            if target in packet['record_keys']:
                self.assertIn(context,{r['record_key'] for r in packet['records']+packet['context_records']})

    def test_user_note_does_not_poison_following_parent_scope(self):
        from openpyxl import load_workbook
        source=self.root/'scope.xlsx';workbook(source)
        w=load_workbook(source);s=w.active;s['C4']='可能的新一级标题';s['D5']='FL_NEXT';s['E5']='下一二级';w.save(source)
        run=self.root/'scope';ingest(source,run)
        with connect(run) as db:
            corpus=normalize(db,mapping(db));import_corpus(db,corpus)
            l2=next(r for r in corpus['records'] if r.get('raw_id')=='FL_NEXT')
            self.assertEqual(l2['parent_status'],'confirmed')
            tp=next(r for r in corpus['records'] if r.get('raw_id')=='TP_1')
            self.assertEqual(tp['parent_status'],'confirmed')
            audit=next(a for a in corpus['cell_audit'] if a['coordinate']=='C4')
            self.assertEqual(audit['category'],'auxiliary')
            self.assertIn('待用户确认',audit['reason'])

if __name__=='__main__':unittest.main()


def begin_whole_candidate_stage_v0530(run, packet, candidates=None, page_size=50):
    """Run the enforced 4.1 index scan and save a discovery-only candidate ledger."""
    from vfl_small import index_status, index_page, save_candidate_ledger
    status=index_status(run,page_size=page_size)
    for page in range(1,status['page_count']+1):
        index_page(run,page,page_size=page_size)
    path=Path(run)/'candidate-ledger.input.json'
    payload={'schema_version':'whole-candidate-ledger-input/1','candidates':candidates or []}
    path.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
    return save_candidate_ledger(run,path)


def prepare_whole_findings_v0530(run, packet, findings):
    """Execute the strict 4.1→4.4 gated pipeline for synthetic test fixtures."""
    from vfl_small import (index_status,index_page,save_candidate_ledger,
                           save_candidate_decisions,save_findings_draft)
    candidates=[];decisions=[];normalized=[]
    for i,source in enumerate(findings,1):
        finding=dict(source)
        finding.setdefault('finding_key',f'F{i:04d}')
        finding.setdefault('context_record_keys',[])
        finding.setdefault('reason','fixture semantic hypothesis')
        finding.setdefault('priority','P2')
        candidate_key=f'C{i:04d}'
        candidates.append({'candidate_key':candidate_key,'signal':'possible_conflict',
            'record_keys':list(finding.get('record_keys',[])),
            'trigger':str(finding.get('reason') or 'fixture candidate')[:120]})
        decisions.append({'candidate_key':candidate_key,
            'disposition':'PENDING' if finding.get('status')=='pending_review' else 'REPORT',
            'finding_key':finding['finding_key']})
        normalized.append({k:finding[k] for k in ('finding_key','type','status','priority','record_keys','context_record_keys','reason')})
    status=index_status(run)
    for page in range(1,status['page_count']+1):index_page(run,page)
    ledger_path=Path(run)/'candidate-ledger.input.json'
    ledger_path.write_text(json.dumps({'schema_version':'whole-candidate-ledger-input/1','candidates':candidates},ensure_ascii=False),encoding='utf-8')
    save_candidate_ledger(run,ledger_path)
    decisions_path=Path(run)/'candidate-decisions.input.json'
    decisions_path.write_text(json.dumps({'schema_version':'whole-candidate-decisions-input/1',
        'additional_candidates':[],'decisions':decisions,'findings':normalized},ensure_ascii=False),encoding='utf-8')
    save_candidate_decisions(run,decisions_path)
    available={r['record_key']:r for r in packet.get('records',[])+packet.get('context_records',[])}
    keys=[]
    for f in normalized:
        keys.extend(f['record_keys']);keys.extend(f['context_record_keys'])
    identity={key:{k:available[key].get(k) for k in ('raw_id','role','parent_key','source_refs')}
              for key in dict.fromkeys(keys)}
    persist_path=Path(run)/'findings.persist.input.json'
    persist_path.write_text(json.dumps({'schema_version':'whole-findings-persist-input/1','record_identity':identity},ensure_ascii=False),encoding='utf-8')
    return save_findings_draft(run,persist_path)
