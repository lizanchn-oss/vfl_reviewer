"""Offline CLI protocol simulator. Uses only synthetic workbooks and never contacts a model."""
import json, os, sys, time, uuid

argv=sys.argv[1:]
mode=os.environ.get('FAKE_MODE')
if argv==['--version']:
    print('2.0.2' if mode=='v2' else '1.2.3')
    sys.exit()
if argv==['run','--help']:
    print('--model --agent'+('' if mode=='no-format' else ' --format'))
    sys.exit()
assert argv==['run','--format','json','--model','internal/test','--agent','vfl-auditor']
assert 'VFL_API_KEY' not in os.environ and os.environ['VFL_WORKER_ACTIVE']=='1'
text=sys.stdin.buffer.read().decode('utf-8')
assert 'PRIVATE_A' not in text and 'PRIVATE_H' not in text
payload=json.loads(text.splitlines()[-1])
probe='probe' in payload
sid='ses_'+uuid.uuid4().hex if mode!='same' and (probe or mode!='same-work') else 'ses_repeated'


def emit(kind,**part):
    print(json.dumps(dict(type=kind,sessionID=sid,part=part)))


if mode=='failed':
    print('PRIVATE_SERVER_LOG',file=sys.stderr)
    sys.exit(3)
if mode=='fallback':
    print('agent not found, falling back to default',file=sys.stderr)
if mode=='timeout':
    time.sleep(5)
if mode=='noise':
    print('PRIVATE_SERVER_LOG')
emit('step_start')
if probe:
    answer=payload if mode!='bad' else {'probe':'no'}
else:
    if mode=='tool':
        emit('tool_use')
    if mode=='length' and len(payload['units'])>5:
        emit('step_finish',reason='length')
        sys.exit()
    if mode=='exit-work':
        sys.exit(4)
    answer=dict(batch=payload['batch'],ok=[u[0] for u in payload['units']],issues=[])
    if mode=='missing':
        answer['ok'].pop()
emit('reasoning',text='PRIVATE_REASONING')
emit('text',text=json.dumps(answer))
emit('step_finish',reason='stop',tokens={'input':199,'output':42})
