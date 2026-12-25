"""v0.5.15 automatic 4.1/4.5 boundaries and honest missing-event diagnostics."""
import json
import tempfile
import time
import unittest
from pathlib import Path
import test_whole_preflight_0514 as fixture
from vfl_progress import begin, end, _load, snapshot, enter_model_substage
from vfl_small import check_answer, finish


class ProgramBoundaries(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.run=Path(self.tmp.name)/'run'

    def test_first_model_attempt_starts_41_at_exactly_same_timestamp(self):
        begin(self.run,'model')
        data=_load(self.run)
        attempt=data['stages'][3]['attempts'][0]
        seg=attempt['substages'][0]
        self.assertEqual(seg['phase'],'4.1')
        self.assertEqual(seg['source'],'program_auto')
        self.assertEqual(attempt['started_epoch'],seg['started_epoch'])
        time.sleep(0.01)
        view=snapshot(_load(self.run))['stages'][3]
        self.assertGreater(view['substages'][0]['duration_seconds'],0.005)
        self.assertLess(view['substage_unclassified_seconds'],0.015)
        self.assertIn('程序自动 1', (self.run/'progress.html').read_text(encoding='utf-8'))
        self.assertEqual(view['substages'][0]['program_auto_count'],1)

    def test_agent_41_is_idempotent_and_42_closes_previous(self):
        begin(self.run,'model')
        enter_model_substage(self.run,'4.1')
        self.assertEqual(len(_load(self.run)['stages'][3]['attempts'][0]['substages']),1)
        time.sleep(0.005)
        enter_model_substage(self.run,'4.2',source='program_auto')
        segments=_load(self.run)['stages'][3]['attempts'][0]['substages']
        self.assertEqual([s['phase'] for s in segments],['4.1','4.2'])
        self.assertIsNotNone(segments[0]['ended_epoch'])
        self.assertEqual(segments[1]['source'],'program_auto')
        with self.assertRaisesRegex(ValueError,'backward'):
            enter_model_substage(self.run,'4.1')

    def test_skipped_event_is_explicit_and_never_backfilled(self):
        begin(self.run,'model')
        enter_model_substage(self.run,'4.3',source='program_auto')
        view=snapshot(_load(self.run))['stages'][3]
        self.assertEqual(view['substage_event_gaps'],['4.2'])
        self.assertEqual(view['substages'][1]['duration_seconds'],0)
        self.assertIn('未上报/跳过的子阶段：4.2',(self.run/'progress.html').read_text(encoding='utf-8'))

    def test_retry_started_manually_is_not_falsely_41(self):
        begin(self.run,'model')
        end(self.run,'model',False,'model interrupted')
        begin(self.run,'model','manual retry')
        a=_load(self.run)['stages'][3]['attempts'][-1]
        self.assertNotIn('substages',a)
        enter_model_substage(self.run,'4.4',source='program_auto')
        self.assertEqual(_load(self.run)['stages'][3]['attempts'][-1]['substages'][0]['phase'],'4.4')

    def test_missing_phase_terminal_gaps_not_confused_with_inference_time(self):
        begin(self.run,'model')
        end(self.run,'model')
        view=snapshot(_load(self.run))['stages'][3]
        self.assertEqual(view['substage_event_gaps'],['4.2','4.3','4.4','4.5'])
        self.assertLess(view['substage_unclassified_seconds'],0.02)


class WorkflowBoundaries(unittest.TestCase):
    # Reuse only the synthetic Whole fixture helpers, not inherited test cases.
    setUp=fixture.WholePreflight.setUp
    answer=fixture.WholePreflight.answer
    store=fixture.WholePreflight.store
    def test_initial_41_and_failed_preflight_enters_45_automatically(self):
        before=snapshot(_load(self.run))['stages'][3]
        self.assertEqual(before['substages'][0]['program_auto_count'],1)
        enter_model_substage(self.run,'4.2',source='program_auto')
        enter_model_substage(self.run,'4.3',source='program_auto')
        enter_model_substage(self.run,'4.4',source='program_auto')
        self.assertEqual(before['substages'][4]['event_count'],0)
        answer=self.answer();answer['checks']['duplicate']='not_run'
        path=self.store(answer)
        bad=check_answer(self.run,path)
        self.assertFalse(bad['valid'])
        view=snapshot(_load(self.run))['stages'][3]
        self.assertEqual(view['substages'][4]['program_auto_count'],1)
        self.assertEqual(view['preflight_failed_count'],1)
        self.assertEqual(view['substage_event_gaps'],[])
        self.assertEqual(view['substages'][3]['active_start_epoch'],None)
        # Rechecking stays inside the same 4.5 segment; no fake extra event.
        answer['checks']['duplicate']='done';self.store(answer)
        self.assertTrue(check_answer(self.run,path)['valid'])
        view=snapshot(_load(self.run))['stages'][3]
        self.assertEqual(view['substages'][4]['event_count'],1)
        self.assertEqual(view['preflight_count'],2)
        self.assertTrue(finish(self.run,path)['accepted'])
        self.assertIsNone(snapshot(_load(self.run))['stages'][3]['substages'][4]['active_start_epoch'])

    def test_finish_failure_retry_is_45_not_41(self):
        answer=self.answer();answer['checks']['conflict']='not_run'
        path=self.store(answer)
        self.assertTrue(check_answer(self.run,path)['valid'] is False)
        with self.assertRaises(ValueError):finish(self.run,path)
        stage=snapshot(_load(self.run))['stages'][3]
        self.assertEqual(stage['retry_count'],1)
        self.assertEqual(stage['status'],'running')
        self.assertEqual(stage['attempts'][-1]['substages'][0]['phase'],'4.5')
        self.assertEqual(stage['attempts'][-1]['substages'][0]['source'],'program_auto')
        answer['checks']['conflict']='done';self.store(answer)
        self.assertTrue(check_answer(self.run,path)['valid'])
        self.assertTrue(finish(self.run,path)['accepted'])
        stage=snapshot(_load(self.run))['stages'][3]
        self.assertEqual(stage['substages'][0]['event_count'],1)
        self.assertEqual(stage['substages'][4]['program_auto_count'],2)


if __name__=='__main__':unittest.main()
