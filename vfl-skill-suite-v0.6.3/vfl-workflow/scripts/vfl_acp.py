"""One private OpenCode ACP subprocess. Strict protocol v1, sequential requests only."""
import os
from pathlib import Path
import queue
import signal
import subprocess
import threading
import time

from vfl_batch import Failure
from vfl_data import js
from vfl_packets import strict_loads

MAX_FRAME=4*1024*1024


class Pipe:
    def __init__(self,exe,timeout):
        self.timeout=timeout
        self.serial=0
        self.writer=None
        self.inbox=queue.Queue(maxsize=256)
        self.closed=threading.Event()
        self.env=dict(os.environ,VFL_WORKER_ACTIVE='1',PWD=str(Path.cwd()))
        for key in ('VFL_API_KEY','VFL_API_URL'):
            self.env.pop(key,None)
        try:
            self.child=subprocess.Popen([exe,'acp'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,env=self.env,start_new_session=os.name=='posix',shell=False)
        except OSError:
            raise Failure('acp_start_failed') from None
        self.reader=threading.Thread(target=self._read,daemon=True)
        self.reader.start()

    def _post(self,obj):
        while not self.closed.is_set():
            try:
                self.inbox.put(obj,timeout=.25)
                return
            except queue.Full:
                pass

    def _read(self):
        try:
            while not self.closed.is_set():
                raw=self.child.stdout.readline(MAX_FRAME+1)
                if not raw:
                    break
                if len(raw)>MAX_FRAME:
                    self._post(Failure('acp_frame_limit'))
                    return
                if raw.strip():
                    self._post(strict_loads(raw.decode('utf-8')))
        except (ValueError,OSError,RecursionError):
            self._post(Failure('acp_invalid_frame'))
        finally:
            self._post(Failure('acp_closed'))

    def close(self):
        self.closed.set()
        if self.writer and self.writer.is_alive():
            self.writer.join(timeout=.2)
            if self.writer.is_alive():
                self.child.kill()
        try:
            self.child.stdin.close()
        except OSError:
            pass
        try:
            self.child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                if os.name=='posix':
                    os.killpg(self.child.pid,signal.SIGKILL)
                else:
                    self.child.kill()
            except ProcessLookupError:
                pass
            self.child.wait(timeout=3)
        self.reader.join(timeout=1)
        if not self.reader.is_alive():
            self.child.stdout.close()

    def _write(self,message):
        try:
            self.child.stdin.write((js(message)+'\n').encode())
            self.child.stdin.flush()
        except (OSError,ValueError):
            self._post(Failure('acp_closed'))

    def rpc(self,method,params,notify=None):
        self.serial+=1
        msg=dict(jsonrpc='2.0',id=self.serial,method=method,params=params)
        wait=self.timeout if method=='session/prompt' else min(30,self.timeout)
        deadline=time.monotonic()+wait
        # A non-reading wrapper must not block a large stdin write indefinitely.
        self.writer=threading.Thread(target=self._write,args=(msg,),daemon=True)
        self.writer.start()
        while True:
            if time.monotonic()>=deadline:
                raise Failure('acp_timeout')
            try:
                obj=self.inbox.get(timeout=max(0,deadline-time.monotonic()))
            except queue.Empty:
                raise Failure('acp_timeout') from None
            if isinstance(obj,Failure):
                raise obj
            if not isinstance(obj,dict) or obj.get('jsonrpc')!='2.0':
                raise Failure('acp_protocol')
            if 'method' in obj:
                if 'id' in obj:
                    # No filesystem, terminal, authentication or permission delegation.
                    raise Failure('acp_client_request_denied')
                if obj['method']=='session/update':
                    data=obj.get('params')
                    if not isinstance(data,dict) or not isinstance(data.get('update'),dict):
                        raise Failure('acp_protocol')
                    kind=data['update'].get('sessionUpdate','')
                    if kind in ('tool_call','tool_call_update','plan','elicitation'):
                        raise Failure('unexpected_tool')
                    if notify:
                        notify(data)
                    elif kind in ('agent_message_chunk','agent_thought_chunk'):
                        raise Failure('unsolicited_message')
                continue
            if obj.get('id')!=self.serial:
                raise Failure('acp_response_id')
            if 'error' in obj:
                from vfl_opencode import too_long
                if method=='session/prompt' and too_long(js(obj['error'])):
                    raise Failure('length')
                if method=='initialize' and isinstance(obj['error'],dict) and obj['error'].get('code')==-32601:
                    raise Failure('acp_unsupported')
                raise Failure('acp_rpc_error')
            if not isinstance(obj.get('result'),dict):
                raise Failure('acp_protocol')
            return obj['result']

    def initialize(self):
        info=self.rpc('initialize',dict(protocolVersion=1,clientCapabilities={},
                      clientInfo=dict(name='vfl-workflow',version='0.6.3')))
        if info.get('protocolVersion')!=1:
            raise Failure('acp_unsupported')
        caps=info.get('agentCapabilities') or {}
        self.can_close='close' in (caps.get('sessionCapabilities') or {})

    def new(self,model,worker):
        info=self.rpc('session/new',dict(cwd=str(Path.cwd()),mcpServers=[]))
        sid=info.get('sessionId')
        if not isinstance(sid,str) or not sid:
            raise Failure('missing_session_or_text')
        self.wanted={'mode':worker,'model':model}
        def values(info):
            return {x.get('id'):x.get('currentValue') for x in info.get('configOptions',[]) if isinstance(x,dict)}
        opts=values(info)
        if not self.wanted.keys()<=opts.keys():
            raise Failure('acp_options_unsupported')
        for key,value in self.wanted.items():
            if opts.get(key)!=value:
                info=self.rpc('session/set_config_option',dict(sessionId=sid,configId=key,value=value))
                opts=values(info)
        if any(opts.get(k)!=v for k,v in self.wanted.items()):
            raise Failure('acp_model_or_worker_mismatch')
        return sid

    def prompt(self,sid,text):
        parts=[]
        length=0
        window={}
        def update(data):
            nonlocal length
            item=data['update']
            kind=item.get('sessionUpdate')
            if data.get('sessionId')!=sid:
                if kind in ('available_commands_update','session_info_update','usage_update','config_option_update'):
                    return
                raise Failure('mixed_session')
            if kind=='agent_message_chunk':
                block=item.get('content')
                if not isinstance(block,dict) or block.get('type')!='text' or not isinstance(block.get('text'),str):
                    raise Failure('unsupported_text')
                length+=len(block['text'].encode())
                if length>MAX_FRAME:
                    raise Failure('cli_output_too_large')
                parts.append(block['text'])
            elif kind=='usage_update':
                if all(type(item.get(k)) is int and item[k]>0 for k in ('used','size')):
                    window.update(used=item['used'],size=item['size'])
            elif kind=='config_option_update':
                for opt in item.get('configOptions',[]):
                    k=opt.get('id')
                    if k in self.wanted and opt.get('currentValue')!=self.wanted[k]:
                        raise Failure('acp_model_or_worker_mismatch')
            elif kind=='current_mode_update':
                if item.get('currentModeId')!=self.wanted['mode']:
                    raise Failure('acp_model_or_worker_mismatch')
            elif kind not in ('agent_thought_chunk','available_commands_update','session_info_update'):
                raise Failure('acp_unknown_update')
        result=self.rpc('session/prompt',dict(sessionId=sid,prompt=[dict(type='text',text=text)]),update)
        stop=result.get('stopReason')
        if stop=='max_tokens':
            raise Failure('length')
        if stop!='end_turn' or not parts:
            raise Failure('acp_incomplete_turn')
        usage=result.get('usage') or {}
        return (dict(choices=[dict(finish_reason='stop',message=dict(content=''.join(parts)))],
                     usage=dict(prompt_tokens=usage.get('inputTokens'),completion_tokens=usage.get('outputTokens'))),
                window)
