"""Progress timing state, error retry, and six-stage small Whole integration."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from test_large_vfl import workbook
from vfl_progress import begin, end, measured, snapshot, _load, format_status, record_model_call
from vfl_small import start, build, finish


class ProgressTimers(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.run=Path(self.tmp.name)/'run'

    def test_all_six_stages_and_percentages(self):
        for stage in ('excel','layout','materials','model','verify','report'):
            with measured(self.run,stage):time.sleep(0.002)
        report=snapshot(_load(self.run))
        self.assertEqual(report['status'],'complete')
        self.assertEqual(report['completed_count'],6)
        self.assertTrue(all(s['started_at'] and s['ended_at'] for s in report['stages']))
        self.assertTrue(all(s['duration_seconds']>0 for s in report['stages']))
        self.assertTrue(report['total_elapsed_seconds']>0)
        self.assertLessEqual(sum(s['share_percent'] for s in report['stages']),100.2)
        self.assertIn('每4秒刷新阶段状态',(self.run/'progress.html').read_text(encoding='utf-8'))
        self.assertIn('当前: 无',format_status(self.run))

    def test_failed_stage_attempts_and_retry(self):
        begin(self.run,'excel')
        end(self.run,'excel',False,'读文件失败',elapsed=0.0125)
        begin(self.run,'excel','重试')
        end(self.run,'excel',True,elapsed=0.022)
        stage=snapshot(_load(self.run))['stages'][0]
        self.assertEqual(stage['status'],'completed')
        self.assertEqual(stage['retry_count'],1)
        self.assertEqual(stage['failed_attempts'],1)
        self.assertLess(abs(stage['duration_seconds']-0.0345),0.001)
        self.assertEqual(stage['attempts'][0]['status'],'failed')
        self.assertIn('读文件失败',(self.run/'progress.html').read_text(encoding='utf-8'))

    def test_optional_model_api_usage_is_distinct_from_agent_wall(self):
        begin(self.run,'layout')
        record_model_call(self.run,'layout',1.25,150,80,'Local model API invocation log')
        record_model_call(self.run,'layout',0.7,100,30,'Local model API invocation log')
        end(self.run,'layout')
        stage=snapshot(_load(self.run))['stages'][1]
        self.assertEqual(stage['model_call_count'],2)
        self.assertEqual(stage['model_input_tokens'],250)
        self.assertEqual(stage['model_output_tokens'],110)
        self.assertAlmostEqual(stage['model_api_seconds'],1.95)
        with self.assertRaisesRegex(ValueError,'Only Agent'):
            record_model_call(self.run,'excel',1,source='fake')
        with self.assertRaisesRegex(ValueError,'log source'):
            record_model_call(self.run,'layout',1,source='')

    def test_program_measured_failure_survives(self):
        with self.assertRaisesRegex(ValueError,'bad input'):
            with measured(self.run,'excel'):
                raise ValueError('bad input')
        r=snapshot(_load(self.run));self.assertEqual(r['status'],'failed')
        self.assertEqual(r['stages'][0]['status'],'failed')

    def test_no_concurrent_stages_or_phantom_completion(self):
        begin(self.run,'excel')
        with self.assertRaisesRegex(ValueError,'Another stage'):
            begin(self.run,'layout')
        with self.assertRaisesRegex(ValueError,'not running'):
            end(self.run,'model')
        end(self.run,'excel')
        with self.assertRaisesRegex(ValueError,'already completed'):
            begin(self.run,'excel')

    def test_source_string_escapes_html(self):
        begin(self.run,'layout','</script><img src=x onerror=alert(1)>')
        end(self.run,'layout',False,'<script>alert(1)</script>')
        html=(self.run/'progress.html').read_text(encoding='utf-8')
        self.assertNotIn('<script>alert(1)</script>',html)
        self.assertIn('&lt;script&gt;',html)


class WholeProgressIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.run=self.root/'run';self.source=self.root/'in.xlsx'
        workbook(self.source,5)

    def prep(self):
        start(self.source,self.run)
        phase=snapshot(_load(self.run))
        self.assertEqual(phase['stages'][0]['status'],'completed')
        self.assertEqual(phase['stages'][1]['status'],'completed')
        mapping=json.loads((self.run/'mapping.draft.json').read_text(encoding='utf-8'))
        mapping.update(confirmed=True,basis='Verified synthetic two-line header')
        mapping['sheet_discovery']['status']='已找到'
        mapping['regions'][0]['field_columns']={}
        path=self.run/'mapping.confirmed.json'
        path.write_text(json.dumps(mapping),encoding='utf-8')
        result=build(self.run,path)
        self.assertEqual(result['route'],'whole')
        phase=snapshot(_load(self.run))
        self.assertEqual([x['status'] for x in phase['stages'][:4]],
                         ['completed','completed','completed','running'])
        return result

    def answer(self):
        p=self.run/'answer.json'
        r=json.loads(p.read_text(encoding='utf-8'))
        r.update(status='complete',reviewed_all=True,scope_notes='Synthetic only',
                 conclusion='Protocol test, not semantic review',limitations=['Simulated model output'])
        r['checks']={k:'done' for k in r['checks']};r['global_check']='done'
        p.write_text(json.dumps(r),encoding='utf-8')
        return p

    def test_layout_mapping_rejected_and_retried(self):
        from unittest.mock import patch
        with patch('vfl_small.standard_core_layout',return_value=None):
            start(self.source,self.run)
        p=self.run/'mapping.draft.json'
        with self.assertRaisesRegex(ValueError,'not confirmed'):
            build(self.run,p)
        stage=snapshot(_load(self.run))['stages'][1]
        self.assertEqual(stage['status'],'running')
        self.assertEqual(stage['failed_attempts'],1)
        mapping=json.loads(p.read_text(encoding='utf-8'))
        mapping.update(confirmed=True,basis='Verified actual header')
        mapping['sheet_discovery']['status']='已找到'
        mapping['regions'][0]['field_columns']={}
        good=self.run/'confirmed.json';good.write_text(json.dumps(mapping),encoding='utf-8')
        self.assertEqual(build(self.run,good)['route'],'whole')
        stage=snapshot(_load(self.run))['stages'][1]
        self.assertEqual(stage['retry_count'],1)
        self.assertEqual(stage['status'],'completed')

    def test_successful_full_workflow(self):
        self.prep(); result=finish(self.run,self.answer())
        self.assertTrue(result['accepted'])
        phase=snapshot(_load(self.run))
        self.assertEqual(phase['status'],'complete')
        self.assertEqual(len(phase['stages']),6)
        self.assertEqual(phase['completed_count'],6)
        self.assertEqual(phase['stages'][4]['measurement'],'program')
        self.assertEqual(phase['stages'][3]['measurement'],'agent_wall')
        self.assertIn('progress_html',result)
        self.assertTrue((self.run/'report/review.html').exists())

    def test_invalid_result_retry(self):
        self.prep();p=self.answer()
        r=json.loads(p.read_text(encoding='utf-8'))
        r['checks']['conflict']='not_run'
        p.write_text(json.dumps(r),encoding='utf-8')
        with self.assertRaises(ValueError):finish(self.run,p)
        phase=snapshot(_load(self.run))
        self.assertEqual(phase['stages'][3]['status'],'running')
        self.assertEqual(phase['stages'][4]['status'],'failed')
        r['checks']['conflict']='done';p.write_text(json.dumps(r),encoding='utf-8')
        self.assertTrue(finish(self.run,p)['accepted'])
        phase=snapshot(_load(self.run))
        self.assertEqual(phase['stages'][3]['retry_count'],1)
        self.assertEqual(phase['stages'][4]['retry_count'],1)
        self.assertEqual(phase['stages'][4]['failed_attempts'],1)
        self.assertEqual(phase['status'],'complete')

    def test_report_retry_after_failure(self):
        self.prep();p=self.answer()
        from unittest.mock import patch
        with patch('vfl_small.export_report',side_effect=ValueError('render failed')):
            with self.assertRaisesRegex(ValueError,'render failed'):finish(self.run,p)
        phase=snapshot(_load(self.run))
        self.assertEqual(phase['stages'][4]['status'],'completed')
        self.assertEqual(phase['stages'][5]['status'],'failed')
        self.assertTrue(finish(self.run,p)['already_submitted'])
        phase=snapshot(_load(self.run))
        self.assertEqual(phase['stages'][5]['retry_count'],1)
        self.assertEqual(phase['status'],'complete')

if __name__=='__main__':unittest.main()
