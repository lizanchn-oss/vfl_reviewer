"""Run the shipped CLI, including the HTTP client against a synthetic loopback server only."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import json
import os
import subprocess
import sys
import threading
import tempfile

SCRIPT=Path(__file__).resolve().parents[1]/'scripts'/'vfl_batch.py'


def execute(run, *args, env=None):
    proc=subprocess.run([sys.executable,'-B',str(SCRIPT),'--run',str(run),*map(str,args)],
                        env=env,capture_output=True,encoding='utf-8',timeout=90)
    if proc.returncode:
        raise RuntimeError(proc.stderr[:500]+proc.stdout[:500])
    return json.loads(proc.stdout)


def simulate(body):
    assert len(body['messages'])==2
    assert 'PRIVATE_H' not in json.dumps(body)
    request=json.loads(body['messages'][-1]['content'])
    return dict(batch=request['batch'],ok=[u[0] for u in request['units']],issues=[])


@contextmanager
def local_service():
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_POST(self):
            assert self.path=='/v1/chat/completions'
            assert self.headers.get('Authorization')=='Bearer synthetic-test-key'
            received=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            calls.append(received)
            if len(calls)==1:
                self.send_response(413)
                self.end_headers()
                return
            payload=json.dumps(dict(choices=[dict(finish_reason='stop',message=dict(
                content=json.dumps(simulate(received))))],usage=dict(prompt_tokens=500,completion_tokens=60))).encode()
            self.send_response(200)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            yield {**os.environ,'VFL_API_URL':f'http://127.0.0.1:{server.server_port}/v1/chat/completions',
                   'VFL_API_KEY':'synthetic-test-key'},calls
        finally:
            server.shutdown()
            thread.join()


def smoke(root, book):
    a=root/'offline'
    assert execute(a,'prepare',book)['auto_core_layout_confirmed']
    execute(a,'plan')
    while True:
        task=execute(a,'next')
        if not task.get('file'):
            break
        reply=simulate(json.loads(Path(task['file']).read_text(encoding='utf-8')))
        (a/'reply.json').write_text(json.dumps(reply),encoding='utf-8')
        assert execute(a,'submit',a/'reply.json')['accepted']
    offline=execute(a,'report')
    assert offline['all_scheduled_reviewed']
    print('PASS offline CLI (synthetic receipts)',offline['batches'])
    b=root/'api'
    assert execute(b,'prepare',book)['auto_core_layout_confirmed']
    (root/'profile.json').write_text('{"model":"simulator"}',encoding='utf-8')
    execute(b,'plan','--profile',root/'profile.json')
    with local_service() as (env,calls):
        first=execute(b,'run-api','--limit',1,env=env)
        assert first['batches']['split']==1
        last=execute(b,'run-api','--limit',0,env=env)
        assert last['all_scheduled_reviewed'] and last['usage']['attempts']==len(calls)
        print('PASS loopback HTTP, 413 split, bearer header and resume',last['batches'])
    report=execute(b,'report')
    for kind in ('local','pair'):
        assert report['coverage'][kind]['reviewed']==offline['coverage'][kind]['reviewed']
    assert all(b'synthetic-test-key' not in p.read_bytes() for p in b.rglob('*') if p.is_file())
    print('PASS report and key exclusion. No real model used.')


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        from test_batch_060 import fixture
        book=root/'test.xlsx'
        fixture(book)
        smoke(root,book)
