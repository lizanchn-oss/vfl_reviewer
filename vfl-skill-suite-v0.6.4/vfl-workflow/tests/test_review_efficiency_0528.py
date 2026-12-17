"""v0.5.28: single-write answer contract and no-dump/no-mapping gates."""
import ast, json, sys, tempfile, unittest
from pathlib import Path
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
sys.path.insert(0, str(ROOT/'tests'))
from test_large_vfl import workbook, prepare_whole_findings_v0530
from vfl_small import start, build, apply_answer_batch, plan_evidence, DuplicateJSONKeyError
from vfl_data import connect
WHOLE=(ROOT/'references/whole-review-efficiency.md').read_text(encoding='utf-8')
SMALL=(ROOT/'references/small-review.md').read_text(encoding='utf-8')
WORKER=(ROOT.parent/'vfl-reviewer/references/review-worker.md').read_text(encoding='utf-8')
MAIN=(ROOT/'SKILL.md').read_text(encoding='utf-8')
SCRIPT=(ROOT/'scripts/vfl_small.py').read_text(encoding='utf-8')
class ReviewEfficiency0528(unittest.TestCase):
    def test_hard_gates_precede_review(self):
        self.assertLess(WHOLE.index('## v0.5.30 最高优先级'),WHOLE.index('## 4.1 索引级初筛'))
    def test_answer_json_is_not_model_editable(self):
        for d in (WHOLE,SMALL,WORKER,MAIN): self.assertTrue(('禁止直接编辑' in d) or ('禁止模型直接编辑' in d))
        self.assertIn('apply-answer-batch',WHOLE)
    def test_declaration_is_part_of_batch_contract(self):
        self.assertIn('`declaration` 对象',WHOLE)
        self.assertIn('declaration_allowed',SCRIPT)
        self.assertIn('answer.update(declaration)',SCRIPT)
    def test_batch_input_rejects_duplicate_json_keys(self):
        self.assertIn('raw=_read_json_file(input_path)',SCRIPT)
    def test_no_tail_inspection_or_nested_shell(self):
        for x in ('禁止模型直接编辑','不要调用 PowerShell 查看文件尾部','不要嵌套启动 shell'):
            self.assertIn(x,WHOLE)
    def test_mapping_and_dump_are_hard_forbidden(self):
        for x in ('禁止在 thinking、草稿、工具参数或报告中推演','不得成为列角色、字段归属、记录关系'):
            self.assertIn(x,WHOLE)
    def test_single_draft_only(self):
        self.assertIn('唯一正式成稿位置就是 batch 文件',WHOLE)
        self.assertIn('不得生成第二份自然语言终稿',WHOLE)
    def test_script_parses(self):
        ast.parse(SCRIPT)
    def test_batch_updates_findings_and_declaration_without_manual_answer_edit(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td); src=base/'src.xlsx'; run=base/'run'; workbook(src,8); start(src,run)
            mapping=json.loads((run/'mapping.draft.json').read_text(encoding='utf-8'))
            mapping.update(confirmed=True,basis='Verified standard B-G fixture')
            mapping['sheet_discovery']['status']='已找到'
            mp=run/'mapping.confirmed.json'; mp.write_text(json.dumps(mapping),encoding='utf-8')
            self.assertEqual(build(run,mp)['route'],'whole')
            with connect(run) as db:
                packet=json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])
            rec=packet['records'][0];rec_key=rec['record_key']
            prepare_whole_findings_v0530(run,packet,[{'finding_key':'F0001','type':'conflict','status':'suspected','priority':'P2',
                'record_keys':[rec_key],'context_record_keys':[],'reason':'骨架业务假设'}])
            plan_evidence(run)
            quote=rec['text'] or rec['raw_id']
            batch={'declaration':{'status':'partial','reviewed_all':False,'reviewed_record_keys':[rec_key],
                    'checks':{'duplicate':'done','conflict':'done','historical_remnant':'not_run'},
                    'global_check':'partial','scope_notes':'partial fixture','conclusion':'test','limitations':['fixture']},
                   'updates':[{'finding_key':'F0001','reason':'最终业务判断','evidence':[{'record_key':rec_key,'quote':quote[:8]}]}]}
            bp=run/'answer.batch.input.json'; bp.write_text(json.dumps(batch,ensure_ascii=False),encoding='utf-8')
            out=apply_answer_batch(run,bp)
            saved=json.loads((run/'answer.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['status'],'partial')
            self.assertEqual(saved['limitations'],['fixture'])
            self.assertEqual(saved['findings'][0]['reason'],'最终业务判断')
            self.assertTrue(out['declaration_updated'])
    def test_batch_rejects_duplicate_json_keys(self):
        # The parser used by apply-answer-batch is strict, even though stdlib json.loads is not.
        sys.path.insert(0, str(ROOT/'scripts'))
        from vfl_small import _read_json_file
        with tempfile.TemporaryDirectory() as td:
            f=Path(td)/'batch.json'; f.write_text('{"updates":[],"updates":[]}',encoding='utf-8')
            with self.assertRaises(DuplicateJSONKeyError): _read_json_file(f)
if __name__=='__main__': unittest.main()
