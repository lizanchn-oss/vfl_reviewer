"""Simulated hosts. Real report generator, detached service, and authenticated loopback."""
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch,Mock
from concurrent.futures import ThreadPoolExecutor
import http.client

import test_native_064 as h
from test_memory_066 import sensor
from demo_082 import generate
import vfl_native as native
import vfl_open as viewer


class Hosts(unittest.TestCase):
    def exercise(self,host,mode=None,broken=False):
        calls=[]
        with TemporaryDirectory() as d:
            def run(script,*args):
                args=list(map(str,args))
                args[args.index('--host')+1]=host
                if mode and not calls:args.extend(['--open-report',mode])
                output=io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(native.main(args),0,output.getvalue())
                result=json.loads(output.getvalue())
                calls.append(result)
                return type('Response',(),dict(stdout=output.getvalue()))()
            err=RuntimeError('test') if broken else None
            with patch.dict(os.environ,VFL_OPEN_REPORT=''),patch.object(h,'execute',side_effect=run),\
                 patch.object(native.mem,'sample',return_value=sensor(14000)),\
                 patch.object(viewer,'windows_excel',return_value=True),\
                 patch.object(viewer,'enhanced',return_value=viewer.outcome('loaded'),side_effect=err) as win,\
                 patch.object(viewer,'request_browser',return_value=not broken) as browser:
                with redirect_stdout(io.StringIO()):generate(Path(d))
            self.assertTrue(all('report_open' not in c for c in calls[:-1]))
            self.assertEqual(calls[-1]['action'],'finished')
            self.assertEqual(win.call_count,int(mode not in ('offline','never')))
            self.assertEqual(browser.call_count,int(mode=='offline' or broken))
            return calls[-1]['report_open']['state']

    def test_codeagent_finish(self):self.assertEqual(self.exercise('codeagent'),'loaded')
    def test_opencode_finish(self):self.assertEqual(self.exercise('opencode'),'loaded')
    def test_never_survives_probe(self):self.assertEqual(self.exercise('codeagent','never'),'disabled')
    def test_offline_survives_probe(self):self.assertEqual(self.exercise('opencode','offline'),'offline')
    def test_desktop_failure_not_review_failure(self):self.assertEqual(self.exercise('codeagent',broken=True),'manual')

    def test_no_popups_for_export_or_partial(self):
        with patch.object(viewer,'once') as auto,patch.object(native.progress_ui,'update',return_value=''):
            for action,extra in [('finished',['--report']),('partial',[]),('blocked',[]),('stop',[]),('status',['--status'])]:
                with patch.object(native,'step',return_value=dict(action=action,live={'user_update':'test'})),redirect_stdout(io.StringIO()):
                    native.main(['--run','unit','--host','opencode',*extra])
            auto.assert_not_called()


class Viewer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=TemporaryDirectory(prefix='VFL 084 中文 ')
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.folder=Path(cls.tmp.name)
        with redirect_stdout(io.StringIO()):generate(cls.folder)
        cls.report=cls.folder/'review.json'
        cls.data=dict(excel_launcher=True,html=str(cls.folder/'review.html'))

    def test_once_concurrent(self):
        with TemporaryDirectory() as d,patch.object(viewer,'deliver',return_value=viewer.outcome('loaded')) as show:
            with ThreadPoolExecutor(max_workers=6) as ex:
                states=list(ex.map(lambda _:viewer.once(Path(d),self.data,'auto')['state'],range(10)))
            self.assertEqual(states.count('loaded'),1)
            self.assertEqual(states.count('already_handled'),9)
            show.assert_called_once()
            state=(Path(d)/'report-open.json').read_text()
            self.assertNotIn('127.0.0.1',state)

    def test_no_target_offline_only(self):
        with patch.object(viewer,'windows_excel',side_effect=AssertionError()),patch.object(viewer,'request_browser',return_value=True) as web:
            self.assertEqual(viewer.deliver(dict(html=self.data['html']),'auto')['state'],'offline')
            web.assert_called_once_with((self.folder/'review.html').as_uri())

    def test_no_excel_falls_back(self):
        with patch.object(viewer,'windows_excel',return_value=False),patch.object(viewer,'request_browser',return_value=True):
            self.assertEqual(viewer.deliver(self.data,'auto'),viewer.outcome('offline','desktop'))

    def test_host_denies_process(self):
        with patch.object(viewer,'windows_excel',return_value=True),patch.object(viewer,'launch',side_effect=PermissionError),\
                patch.object(viewer,'request_browser',return_value=True):
            self.assertEqual(viewer.deliver(self.data,'auto'),viewer.outcome('offline','startup'))

    def test_expired_or_foreign_address(self):
        for bad in (b'example.org:8888/',b'127.0.0.1:4567/../',b'127.0.0.1:80/x'):
            self.assertEqual(viewer.handshake(Mock(stdout=io.BytesIO(bad))),(None,'startup'))

    def test_start_timeout_cleanup(self):
        child=Mock()
        child.poll.return_value=None
        with patch.object(viewer,'launch',return_value=child),patch.object(viewer,'handshake',return_value=(None,'timeout')):
            self.assertEqual(viewer.enhanced(self.report)['reason'],'timeout')
            child.terminate.assert_called_once()

    def test_browser_refusal_stops_unused_server(self):
        with patch.object(viewer,'windows_excel',return_value=True),patch.object(viewer,'request_browser',side_effect=[False,True]):
            self.assertEqual(viewer.deliver(self.data,'auto'),viewer.outcome('offline','browser'))

    def test_no_ack_does_not_claim_page_loaded(self):
        child=Mock()
        child.poll.return_value=None
        with patch.object(viewer,'launch',return_value=child),patch.object(viewer,'handshake',return_value=((1,'/'),None)),\
                patch.object(viewer,'request_browser',return_value=True),patch.object(viewer,'page_state',return_value=False),\
                patch.object(viewer,'PAGE_WAIT',0):
            self.assertEqual(viewer.enhanced(self.report)['state'],'sent')
            child.terminate.assert_not_called()

    def test_service_lost_between_launch_and_receipt(self):
        child=Mock()
        child.poll.return_value=None
        with patch.object(viewer,'launch',return_value=child),patch.object(viewer,'handshake',return_value=((1,'/'),None)),\
                patch.object(viewer,'request_browser',return_value=True) as web,patch.object(viewer,'windows_excel',return_value=True),\
                patch.object(viewer,'page_state',side_effect=[False,ConnectionResetError()]),patch.object(viewer,'PAGE_WAIT',0):
            self.assertEqual(viewer.deliver(self.data,'auto'),viewer.outcome('offline','stopped'))
            self.assertEqual(web.call_count,2)
            child.terminate.assert_not_called()

    def test_source_changed(self):
        with TemporaryDirectory() as tmp:
            r=Path(tmp)/'review.json'
            r.write_bytes(self.report.read_bytes())
            (r.parent/'DMA-Review.xlsx').write_bytes(b'changed')
            self.assertEqual(viewer.enhanced(r),viewer.outcome('manual','source'))

    def test_real_service(self):
        proc=viewer.launch(self.report)
        try:
            addr,err=viewer.handshake(proc)
            self.assertIsNone(err)
            self.assertFalse(viewer.page_state(addr))
            port,route=addr
            def request(method,path,headers=None):
                c=http.client.HTTPConnection('127.0.0.1',port,timeout=3)
                try:
                    c.request(method,route+path,b'{}' if method=='POST' else None,headers or {})
                    r=c.getresponse()
                    return r.status,r.read()
                finally:c.close()
            status,html=request('GET','')
            self.assertEqual(status,200)
            self.assertFalse(viewer.page_state(addr))
            headers={'Origin':'http://127.0.0.1:'+str(port),'Content-Type':'application/json'}
            self.assertEqual(request('POST','loaded',headers)[0],403)
            key=json.loads(re.search(rb'const session=({.+?});',html)[1])['key']
            headers['X-VFL-Session']=key
            self.assertEqual(request('POST','loaded',headers)[0],200)
            self.assertTrue(viewer.page_state(addr))
            self.assertEqual(request('POST','stop',headers)[0],200)
            self.assertEqual(proc.wait(timeout=3),0)
        finally:
            if proc.poll() is None:proc.terminate();proc.wait()
