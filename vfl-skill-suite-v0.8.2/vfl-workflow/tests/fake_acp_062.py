"""Protocol-only synthetic worker. Never load this as a real reviewer."""
import json
import os
import sys
import time
import uuid

mode=os.environ.get('ACP_TEST','')
argv=sys.argv[1:]
if argv==['--version']:
    print('2.0.32')
    sys.exit()
if argv==['acp','--help']:
    print('opencode acp')
    sys.exit()
assert argv==['acp']
if mode=='closed':
    sys.exit(1)
assert 'VFL_API_KEY' not in os.environ
session=None
sessions=0
jobs=0
seen=set()


def send(**event):
    print(json.dumps(dict(jsonrpc='2.0',**event)),flush=True)


def update(kind,**params):
    send(method='session/update',params=dict(sessionId=session,update=dict(sessionUpdate=kind,**params)))


def config():
    return [dict(id=k,currentValue=v,type='select',category=k) for k,v in options.items()]


for raw in sys.stdin.buffer:
    msg=json.loads(raw)
    i,method,p=msg['id'],msg['method'],msg['params']
    if method=='initialize':
        assert p['protocolVersion']==1
        result=dict(protocolVersion=1,agentCapabilities=dict(sessionCapabilities=dict(close={})))
    elif method=='session/new':
        assert session is None and os.path.isabs(p['cwd']) and p['mcpServers']==[]
        session='ses_'+('fixed' if mode=='reuse' else uuid.uuid4().hex)
        sessions+=1
        options={'model':'default','mode':'build'}
        result=dict(sessionId=session,configOptions=config())
        used=0
        turn=0
    elif method=='session/set_config_option':
        assert p['sessionId']==session
        if mode!='wrong-model' or p['configId']!='model':
            options[p['configId']]=p['value']
        result=dict(configOptions=config())
    elif method=='session/close':
        assert p['sessionId']==session
        session=None
        result={}
    elif method=='session/prompt':
        assert session==p['sessionId'] and options==dict(mode='vfl-auditor',model='internal/test')
        text=p['prompt'][0]['text']
        assert 'PRIVATE_A' not in text and 'PRIVATE_H' not in text
        turn+=1
        data=json.loads(text.splitlines()[-1])
        if 'probe' in data:
            answer=data
        else:
            units=data['units']
            answer=dict(batch=data['batch'],ok=[u[0] for u in units],issues=[])
            if sessions==2:
                target=next(u for u in units if u[2]=='R000002')
                if mode!='all-ok':
                    answer['ok'].remove(target[0])
                    answer['issues'].append(dict(unit=target[0],type='conflict',status='definite',
                       refs=target[1:],reason='同一条件下值相反'))
            else:
                jobs+=1
                if mode=='timeout':
                    time.sleep(5)
                if mode=='permission':
                    send(id=987,method='session/request_permission',params={})
                if mode=='tool':
                    update('tool_call')
                if mode=='wrong-session':
                    session='ses_other'
                if mode=='drift':
                    options['model']='bad'
                    update('config_option_update',configOptions=config())
                if mode=='context' and jobs==2 and turn>1:
                    send(id=i,error=dict(code=-32000,message='context length exceeded'))
                    continue
                if mode=='length' and jobs==1:
                    send(id=i,result=dict(stopReason='max_tokens'))
                    continue
                if mode=='missing' and jobs==1:
                    answer['ok'].pop()
                if mode=='disagree' and units[0][0] in seen:
                    u=units[0]
                    answer['ok'].remove(u[0])
                    answer['issues'].append(dict(unit=u[0],type='text_anomaly',status='suspected',
                       refs=u[1:],reason='第二次模拟发现差异'))
                if mode=='demo' and data['kind']=='pair':
                    names={x[0]:x[3] for x in data['records']}
                    for unit,a,b in units:
                        if {names[a],names[b]}=={'TP_0','TP_4'}:
                            answer['ok'].remove(unit)
                            answer['issues'].append(dict(unit=unit,type='conflict',status='suspected' if unit in seen else 'definite',
                               refs=[a,b],reason='【模拟复评】两条结论相反，建议核实是否另有访问条件。' if unit in seen else
                               '【模拟初审】MODE=1 时 DMA_CTRL 同时允许和禁止写入。'))
                seen.update(u[0] for u in units)
        chunk=json.dumps(answer)
        update('agent_thought_chunk',content=dict(type='text',text='PRIVATE_REASONING'))
        for s in (chunk[:11],chunk[11:]):
            update('agent_message_chunk',content=dict(type='text',text=s))
        used+=len(text.encode())//3+len(chunk)//2+1024
        if mode!='no-usage':
            update('usage_update',used=158000 if mode=='saturated' else used,size=200000)
        result=dict(stopReason='end_turn',usage=dict(inputTokens=used,outputTokens=len(chunk)//2))
    else:
        raise AssertionError(method)
    send(id=i,result=result)
