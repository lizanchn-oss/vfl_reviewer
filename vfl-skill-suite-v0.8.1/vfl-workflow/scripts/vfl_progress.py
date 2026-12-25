#!/usr/bin/env python3
"""Durable, live, six-stage progress telemetry for the VFL small Whole workflow.

Program stages use perf_counter (process-local elapsed); Agent/model stages use
start/complete events across processes and are wall-clock intervals, NOT pure LLM
compute time. This module never reads or modifies source Excel or model judgments.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime
import html
import json
import os
from pathlib import Path
import sys
import tempfile
import time

STAGES = (
    ('excel', '提取 Excel', 'program'),
    ('layout', '布局确认（Python自动 / 模型异常）', 'agent_wall'),
    ('materials', '生成评审材料', 'program'),
    ('model', '模型整体评审', 'agent_wall'),
    ('verify', '校验评审结果', 'program'),
    ('report', '生成报告', 'program'),
)
SUBSTAGES = (
    ('4.1', '索引级初筛与候选发现'),
    ('4.2', '候选语义裁决与锁定'),
    ('4.3', 'Finding身份绑定与持久化'),
    ('4.4', '证据整理与最终答案'),
    ('4.5', '答案机械预检与定向修正'),
)
SUBSTAGE_NAMES = dict(SUBSTAGES)

ALIASES = {str(n): key for n,(key,_,_) in enumerate(STAGES,1)}
ALIASES.update({key:key for key,_,_ in STAGES})


def _stamp(epoch=None):
    return datetime.fromtimestamp(time.time() if epoch is None else epoch).astimezone().isoformat(timespec='seconds')


def _atomic(path, content):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.progress-write-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            f.write(content);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def _new():
    return {'schema_version':'vfl-progress/1', 'scope':'small-whole',
        'note':'程序耗时为perf_counter精确计时；模型/Agent耗时是事件间墙钟时间，包含模型排队、工具及人工等待，不能视为纯推理时间。',
        'stages':[{'number':i,'id':key,'name':name,'measurement':measurement,'status':'pending','attempts':[]}
            for i,(key,name,measurement) in enumerate(STAGES,1)]}


def _key(value):
    value=str(value)
    if value not in ALIASES:raise ValueError('Unknown stage: '+value)
    return ALIASES[value]


def _get(data, key):
    return next(s for s in data['stages'] if s['id']==key)


def _load(run):
    p=Path(run)/'progress.json'
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else _new()


def snapshot(data, now=None):
    now=time.time() if now is None else now
    rows=[];active=None;first=None;last=None;done=0;accounted=0
    for s in data['stages']:
        attempts=[];seconds=0
        for a in s['attempts']:
            if first is None or a['started_epoch']<first:first=a['started_epoch']
            if a.get('ended_epoch') is not None:
                last=max(last or a['ended_epoch'],a['ended_epoch'])
                duration=a['duration_seconds']
            else:
                duration=max(0,now-a['started_epoch']);active=s['id']
            seconds+=duration
            attempts.append({**a,'duration_seconds':round(duration,3)})
        accounted+=seconds
        if s['status']=='completed':done+=1
        calls=[call for a in s['attempts'] for call in a.get('model_calls',[])]
        rows.append({'number':s['number'],'id':s['id'],'name':s['name'],
            'measurement':s['measurement'],'status':s['status'],
            'started_at':attempts[0]['started_at'] if attempts else None,
            'ended_at':attempts[-1].get('ended_at') if attempts else None,
            'duration_seconds':round(seconds,3),'retry_count':max(0,len(attempts)-1),
            'failed_attempts':sum(a.get('status')=='failed' for a in attempts),
            'model_call_count':len(calls),
            'model_api_seconds':round(sum(c['seconds'] for c in calls),3) if calls else None,
            'model_input_tokens':sum(c.get('input_tokens') or 0 for c in calls) if any(c.get('input_tokens') is not None for c in calls) else None,
            'model_output_tokens':sum(c.get('output_tokens') or 0 for c in calls) if any(c.get('output_tokens') is not None for c in calls) else None,
            'attempts':attempts})
    total=max(0,(last if done==len(STAGES) and active is None else now)-first) if first is not None else 0
    model=next(s for s in rows if s['id']=='model')
    phase_rows=[];allocated=0
    for phase,name in SUBSTAGES:
        duration=0;events=0;last_start=None;auto_events=0
        for attempt in model['attempts']:
            for segment in attempt.get('substages',[]):
                if segment['phase'] != phase:continue
                end_epoch=segment.get('ended_epoch')
                duration+=max(0,(now if end_epoch is None else end_epoch)-segment['started_epoch'])
                events+=1
                if segment.get('source')=='program_auto':auto_events+=1
                if end_epoch is None:last_start=segment['started_epoch']
        allocated+=duration
        phase_rows.append({'id':phase,'name':name,'duration_seconds':round(duration,3),
            'event_count':events,'program_auto_count':auto_events,
            'agent_event_count':events-auto_events,'active_start_epoch':last_start,
            'share_of_model_percent':
            round(100*duration/model['duration_seconds'],2) if model['duration_seconds'] else 0})
    preflights=[x for a in model['attempts'] for x in a.get('preflights',[])]
    model['substages']=phase_rows
    model['substage_unclassified_seconds']=round(max(0,model['duration_seconds']-allocated),3)
    # Report missing transition evidence without backfilling invented durations.
    # The union across attempts avoids flagging intentionally short correction
    # retries (e.g. only 4.5) as a fresh five-phase review.
    seen={seg['phase'] for attempt in model['attempts'] for seg in attempt.get('substages',[])}
    reached=max((i for i,(phase,_) in enumerate(SUBSTAGES) if phase in seen),default=-1)
    if model['status']=='completed':reached=len(SUBSTAGES)-1
    model['substage_event_gaps']=[phase for i,(phase,_) in enumerate(SUBSTAGES)
        if i<=reached and phase not in seen]
    model['substage_event_coverage']=(len(seen)/len(SUBSTAGES) if model['status']=='completed' else None)
    model['preflight_count']=len(preflights)
    model['preflight_failed_count']=sum(not x['valid'] for x in preflights)
    model['preflight_errors_total']=sum(x['error_count'] for x in preflights)
    model['preflight_program_seconds']=round(sum(x['seconds'] for x in preflights),3)
    model['last_preflight_finding_count']=preflights[-1].get('finding_count') if preflights else None
    model['last_preflight_evidence_count']=preflights[-1].get('evidence_count') if preflights else None
    for s in rows:s['share_percent']=round(100*s['duration_seconds']/total,2) if total>0 else 0
    return {'schema_version':data['schema_version'],'note':data['note'],'status':('complete' if done==6 else 'running' if active else 'failed' if any(s['status']=='failed' for s in rows) else 'pending'),
        'active_stage':active,'started_at':_stamp(first) if first is not None else None,
        'ended_at':_stamp(last) if done==6 and active is None and last is not None else None,
        'total_elapsed_seconds':round(total,3),'accounted_stage_seconds':round(accounted,3),
        'between_stage_seconds':round(max(0,total-accounted),3),'completed_count':done,'stages':rows}


def _render(data):
    state=snapshot(data)
    def esc(value):
        return html.escape(str(value if value is not None else '—'),quote=True)
    lines=[]
    for stage in state['stages']:
        history=''.join('<li>第 %s 次 · %s · %s → %s · %.2fs%s</li>'%(
            attempt['attempt'],esc(attempt['status']),esc(attempt['started_at']),
            esc(attempt.get('ended_at')),attempt['duration_seconds'],
            (' · '+esc(attempt.get('note'))) if attempt.get('note') else '') for attempt in stage['attempts'])
        model_meta=('API %.2fs'%stage['model_api_seconds'] if stage['model_api_seconds'] is not None else '')
        if stage['model_input_tokens'] is not None:model_meta+=' · 输入 %d tokens'%stage['model_input_tokens']
        if stage['model_output_tokens'] is not None:model_meta+=' · 输出 %d tokens'%stage['model_output_tokens']
        hist='<details><summary>查看 %d 次尝试 / %d 次失败</summary><ol>%s</ol></details>'%(
            len(stage['attempts']),stage['failed_attempts'],history) if stage['attempts'] else '—'
        fixed=sum(a['duration_seconds'] or 0 for a in stage['attempts'] if a.get('status')!='running')
        running=next((a['started_epoch'] for a in stage['attempts'] if a['status']=='running'),0)
        duration='<span class="duration-value">%.3fs</span>'%stage['duration_seconds']
        if model_meta:duration+='<div class="muted">%s</div>'%esc(model_meta)
        lines.append('<tr data-stage="%d" data-fixed="%.6f" data-active-start="%.6f"><td>%d. %s</td><td class="%s">%s</td><td>%s</td><td>%s</td><td>%s</td><td class="share-value">%.1f%%</td><td>%s</td></tr>'%(
            stage['number'],fixed,running,stage['number'],esc(stage['name']),esc(stage['status']),
            esc({'pending':'未开始','running':'进行中','completed':'已完成','failed':'失败'}[stage['status']]),
            esc(stage['started_at']),esc(stage['ended_at']),duration,stage['share_percent'],hist))
    model=next(s for s in state['stages'] if s['id']=='model')
    sub_lines=[]
    for phase in model['substages']:
        duration=phase['duration_seconds']
        fixed=duration if phase['active_start_epoch'] is None else max(0,duration-max(0,time.time()-phase['active_start_epoch']))
        source_info=('程序自动 %d / Agent上报 %d'%(phase['program_auto_count'],phase['agent_event_count'])) if phase['event_count'] else '未记录'
        sub_lines.append('<tr data-subphase="%s" data-fixed="%.6f" data-active-start="%.6f"><td>%s %s</td><td class="sub-duration">%.3fs</td><td>%d</td><td>%s</td><td class="sub-share">%.1f%%</td></tr>'%(
            phase['id'],fixed,phase['active_start_epoch'] or 0,phase['id'],esc(phase['name']),duration,
            phase['event_count'],esc(source_info),phase['share_of_model_percent']))
    subtable=''.join(sub_lines)
    preflight_summary='预检 %d 次，未通过 %d 次，共发现 %d 项错误，程序耗时 %.3fs（包含在步骤4墙钟计时中）。最近答案：%s组发现，%s条引文'%(
        model['preflight_count'],model['preflight_failed_count'],model['preflight_errors_total'],model['preflight_program_seconds'],
        model['last_preflight_finding_count'] if model['last_preflight_finding_count'] is not None else '未知',
        model['last_preflight_evidence_count'] if model['last_preflight_evidence_count'] is not None else '未知')
    active=next((v['name'] for v in state['stages'] if v['status']=='running'),None)
    title='全部完成' if state['status']=='complete' else active or '尚未启动 / 检查失败阶段'
    starts=[a['started_epoch'] for s in data['stages'] for a in s['attempts']]
    first=min(starts) if starts else None
    ends=[a['ended_epoch'] for s in data['stages'] for a in s['attempts'] if a.get('ended_epoch') is not None]
    finished=max(ends) if state['status']=='complete' and ends else None
    js='''<script>
// The active duration is calculated locally, every second; no server or fetch.
const runStarted=__START__;
const runFinished=__FINISHED__;
function tick(){
  const now=runFinished===null?Date.now()/1000:runFinished;
  const total=runStarted===null?0:Math.max(0,now-runStarted);
  let accounted=0;
  document.querySelectorAll('tr[data-stage]').forEach(row=>{
    let secs=Number(row.dataset.fixed||0);
    const active=Number(row.dataset.activeStart||0);
    if(active>0) secs+=Math.max(0,now-active);
    accounted+=secs;
    row.querySelector('.duration-value').textContent=secs.toFixed(3)+'s';
    row.querySelector('.share-value').textContent=(total>0?(100*secs/total):0).toFixed(1)+'%';
  });
  const modelRow=document.querySelector('tr[data-stage="4"]');
  let modelSeconds=0;
  if(modelRow){modelSeconds=Number(modelRow.dataset.fixed||0);const active=Number(modelRow.dataset.activeStart||0);if(active>0)modelSeconds+=Math.max(0,now-active);}
  let allocated=0;
  document.querySelectorAll('tr[data-subphase]').forEach(row=>{
    let seconds=Number(row.dataset.fixed||0);
    const active=Number(row.dataset.activeStart||0);
    if(active>0)seconds+=Math.max(0,now-active);
    allocated+=seconds;
    row.querySelector('.sub-duration').textContent=seconds.toFixed(3)+'s';
    row.querySelector('.sub-share').textContent=(modelSeconds>0?(100*seconds/modelSeconds):0).toFixed(1)+'%';
  });
  document.querySelector('#sub-unclassified').textContent=Math.max(0,modelSeconds-allocated).toFixed(3)+'s';
  document.querySelector('#elapsed').textContent=total.toFixed(2)+'s';
  document.querySelector('#accounted').textContent=accounted.toFixed(2)+'s';
  document.querySelector('#unallocated').textContent=Math.max(0,total-accounted).toFixed(2)+'s';
}
tick();setInterval(tick,1000);
</script>'''.replace('__START__',json.dumps(first)).replace('__FINISHED__',json.dumps(finished))
    result='''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta http-equiv="refresh" content="4">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>VFL Review · 运行进度</title>
<style>body{font:14px/1.6 system-ui,"Microsoft YaHei",sans-serif;max-width:1150px;margin:28px auto;padding:0 18px;color:#243142;background:#fafbfe}h1{font-size:24px}h2{font-size:19px}table{width:100%%;border-collapse:collapse;background:white}th,td{padding:10px;text-align:left;vertical-align:top;border-bottom:1px solid #e4e9ef}th{background:#eef2f8}td:nth-child(5),td:nth-child(6){white-space:nowrap}.completed{color:#17603c;font-weight:bold}.running{color:#165bb3;font-weight:bold}.failed{color:#b32a2a;font-weight:bold}.pending{color:#667085}.summary{display:flex;gap:28px;background:white;border:1px solid #dce2ec;border-radius:8px;padding:16px;flex-wrap:wrap}.summary b{font-size:23px;display:block}.muted,.warn{color:#56657a;font-size:12px}details{min-width:165px}ol{padding-left:20px;min-width:220px}li{padding:4px 0}@media(max-width:850px){table{display:block;overflow-x:auto;white-space:nowrap}}</style></head><body>
<h1>VFL Review · 六阶段计时与进度</h1><p class="warn">每秒更新当前耗时、每4秒刷新阶段状态；原始数据与模型判断不会被本页修改。</p>
<div class="summary"><div>当前阶段<b>%s</b></div><div>累计墙钟时间<b id="elapsed">%.2fs</b></div><div>已完成<b>%d/6</b></div><div>阶段内合计<b id="accounted">%.2fs</b></div></div>
<h2>阶段明细</h2><table><thead><tr><th>步骤</th><th>状态</th><th>开始时间</th><th>结束时间</th><th>累计耗时</th><th>总耗时占比</th><th>重试明细</th></tr></thead><tbody>%s</tbody></table>
<h2>步骤4内部细分（自动边界 + 显式事件，非推理时间估计）</h2>
<p class="warn">4.1 由 Python 在 Whole 开始时自动计时；save-candidate-ledger 自动切换4.2，save-candidate-decisions 自动切换4.3，save-findings-draft 自动切换4.4；4.5 在第一次答案预检时自动切换。禁止Agent手工跳阶段；未记录的环节不会估算或回填；单个 Whole 任务不拆分。</p>
<table><thead><tr><th>子阶段</th><th>累计墙钟耗时</th><th>进入次数</th><th>事件来源</th><th>占步骤4比例</th></tr></thead><tbody>%s</tbody></table>
<p class="warn">未上报/跳过的子阶段：%s（仅提示事件缺口，不代表未执行业务）。步骤4未归类：<span id="sub-unclassified">%.3fs</span>；%s</p>
<p class="warn">阶段间未归属时间：<span id="unallocated">%.2fs</span>。%s</p><p class="warn">本页在本地离线运行。模型阶段包含工具/等待时间；只有实际调用日志才显示API耗时。</p>
__RUNTIME_SCRIPT__</body></html>'''%(esc(title),state['total_elapsed_seconds'],state['completed_count'],
        state['accounted_stage_seconds'],''.join(lines),subtable,
        esc('、'.join(model['substage_event_gaps']) if model['substage_event_gaps'] else '无'),
        model['substage_unclassified_seconds'],esc(preflight_summary),state['between_stage_seconds'],esc(state['note']))
    return result.replace('__RUNTIME_SCRIPT__',js)


def _save(run,data):
    run=Path(run)
    _atomic(run/'progress.json',json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    _atomic(run/'progress.html',_render(data))
    return snapshot(data)


def begin(run,stage,note=None,retry_completed=False,initial_substage=None):
    key=_key(stage);data=_load(run);s=_get(data,key)
    if s['status']=='running':return snapshot(data)
    if s['status']=='completed':
        if not retry_completed:raise ValueError('Stage already completed: '+key)
        s['status']='pending'
    running=[x['id'] for x in data['stages'] if x['status']=='running']
    if running:raise ValueError('Another stage is running: '+', '.join(running))
    if initial_substage is not None and (key!='model' or initial_substage not in SUBSTAGE_NAMES):
        raise ValueError('initial_substage must be a model substage')
    t=time.time();s['status']='running';s['attempts'].append({'attempt':len(s['attempts'])+1,
        'started_epoch':t,'started_at':_stamp(t),'ended_epoch':None,'ended_at':None,'duration_seconds':None,
        'status':'running','note':note or ''})
    # Step 4.1 is the default initial model activity: start at precisely the
    # same timestamp as the model stage, without relying on Agent compliance.
    # Retry attempts are deliberately NOT assigned to 4.1: a rejected answer
    # may require only 4.5 corrections, and manual retries can start elsewhere.
    if key=='model':
        phase=initial_substage or ('4.1' if len(s['attempts'])==1 else None)
        if phase:
            s['attempts'][-1]['substages']=[{'phase':phase,'name':SUBSTAGE_NAMES[phase],
                'started_epoch':t,'started_at':_stamp(t),'ended_epoch':None,
                'ended_at':None,'note':'Python 自动记录：进入步骤4' if phase=='4.1' else (note or ''),
                'source':'program_auto'}]
    return _save(run,data)


def end(run,stage,ok=True,note=None,elapsed=None):
    key=_key(stage);data=_load(run);s=_get(data,key)
    if s['status']!='running' or not s['attempts']:
        raise ValueError('Stage not running: '+key)
    a=s['attempts'][-1];t=time.time()
    if key=='model' and a.get('substages') and a['substages'][-1].get('ended_epoch') is None:
        previous=a['substages'][-1]
        previous['ended_epoch']=t;previous['ended_at']=_stamp(t)
    a.update({'ended_epoch':t,'ended_at':_stamp(t),
        'duration_seconds':round(max(0,(t-a['started_epoch']) if elapsed is None else elapsed),6),
        'status':'completed' if ok else 'failed', 'clock':'perf_counter' if elapsed is not None else 'wall_clock'})
    if note:a['note']=note
    s['status']=a['status'];return _save(run,data)


@contextmanager
def measured(run,stage,note=None):
    begin(run,stage,note);t=time.perf_counter()
    try:
        yield
    except BaseException as exc:
        end(run,stage,False,str(exc),time.perf_counter()-t)
        raise
    else:end(run,stage,True,elapsed=time.perf_counter()-t)


def enter_model_substage(run, phase, note=None, *, source='agent_event'):
    # Record only real Agent transitions, never inferred hidden reasoning.
    if phase not in SUBSTAGE_NAMES:raise ValueError('Unknown model substage: '+str(phase))
    if source not in ('agent_event','program_auto'):
        raise ValueError('Invalid substage event source: '+str(source))
    if source=='agent_event' and phase in ('4.2','4.3','4.4','4.5'):
        raise ValueError('Whole phases 4.2–4.5 are program-gated; only save-candidate-ledger, save-candidate-decisions, save-findings-draft and check-answer may advance them')
    data=_load(run);model=_get(data,'model')
    if model['status']!='running' or not model['attempts']:
        raise ValueError('Model stage must be running to enter a substage')
    attempt=model['attempts'][-1]
    segments=attempt.setdefault('substages',[])
    if segments and segments[-1]['phase']==phase and segments[-1].get('ended_epoch') is None:
        return snapshot(data)
    if segments and SUBSTAGES.index((phase,SUBSTAGE_NAMES[phase])) < SUBSTAGES.index((segments[-1]['phase'],SUBSTAGE_NAMES[segments[-1]['phase']])):
        raise ValueError('Model substages cannot move backward within an attempt; use retry for correction')
    now=time.time()
    if segments and segments[-1].get('ended_epoch') is None:
        segments[-1]['ended_epoch']=now;segments[-1]['ended_at']=_stamp(now)
    segments.append({'phase':phase,'name':SUBSTAGE_NAMES[phase],
        'started_epoch':now,'started_at':_stamp(now),'ended_epoch':None,'ended_at':None,
        'note':note or '', 'source':source})
    return _save(run,data)


def record_model_preflight(run,valid,error_count,warning_count,seconds,finding_count=None,evidence_count=None):
    data=_load(run);s=_get(data,'model')
    if s['status']!='running' or not s['attempts']:
        return snapshot(data)
    s['attempts'][-1].setdefault('preflights',[]).append({'valid':bool(valid),
        'error_count':int(error_count),'warning_count':int(warning_count),
        'seconds':round(float(seconds),6),'timestamp':_stamp(),
        'finding_count':finding_count,'evidence_count':evidence_count})
    return _save(run,data)


def record_model_call(run,stage,seconds,input_tokens=None,output_tokens=None,source=None):
    key=_key(stage)
    if key not in ('layout','model'):raise ValueError('Only Agent/model stages accept model usage logs')
    if not isinstance(seconds,(int,float)) or seconds<0:raise ValueError('Model seconds must be nonnegative')
    for value in (input_tokens,output_tokens):
        if value is not None and (type(value) is not int or value<0):
            raise ValueError('Token counts must be nonnegative integers')
    if not source or not source.strip():raise ValueError('Supply the actual model log source')
    data=_load(run);s=_get(data,key)
    if not s['attempts']:raise ValueError('No attempt exists for '+key)
    s['attempts'][-1].setdefault('model_calls',[]).append({'seconds':round(float(seconds),6),
        'input_tokens':input_tokens,'output_tokens':output_tokens,'source':source.strip(),
        'recorded_at':_stamp()})
    return _save(run,data)


def format_status(run):
    p=snapshot(_load(run));name=next((s['name'] for s in p['stages'] if s['status']=='running'),'无')
    line=f"VFL: {p['completed_count']}/6 完成 | 当前: {name} | 总计 {p['total_elapsed_seconds']:.1f}s"
    items=[f"  {s['number']}. {s['name']} | {s['status']} | {s['duration_seconds']:.2f}s | 重试{s['retry_count']}次 | 占比{s['share_percent']:.1f}%" for s in p['stages']]
    model=next(s for s in p['stages'] if s['id']=='model')
    if model['attempts']:
        items+=['步骤4子阶段（真实显式事件，仅墙钟）：']
        items += [f"  {v['id']} {v['name']}: {v['duration_seconds']:.2f}s，进入{v['event_count']}次（自动{v['program_auto_count']} / Agent{v['agent_event_count']}）" for v in model['substages']]
        items += [f"  未记录的阶段切换: {', '.join(model['substage_event_gaps']) or '无'}；未归类: {model['substage_unclassified_seconds']:.2f}s；答案预检 {model['preflight_count']}次，失败{model['preflight_failed_count']}次"]
    return '\n'.join([line]+items)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',required=True)
    sub=p.add_subparsers(dest='command',required=True)
    q=sub.add_parser('event');q.add_argument('stage',choices=list(ALIASES));q.add_argument('action',choices=['start','complete','fail']);q.add_argument('--note');q.add_argument('--retry-completed',action='store_true')
    q=sub.add_parser('substage');q.add_argument('phase',choices=list(SUBSTAGE_NAMES));q.add_argument('--note')
    q=sub.add_parser('usage');q.add_argument('stage',choices=['layout','model']);q.add_argument('--seconds',type=float,required=True);q.add_argument('--input-tokens',type=int);q.add_argument('--output-tokens',type=int);q.add_argument('--source',required=True)
    q=sub.add_parser('status');q.add_argument('--json',action='store_true')
    q=sub.add_parser('watch');q.add_argument('--interval',type=float,default=2.0)
    a=p.parse_args(argv)
    try:
        if a.command=='event':
            result=begin(a.run,a.stage,a.note,retry_completed=a.retry_completed) if a.action=='start' else end(a.run,a.stage,a.action=='complete',a.note)
            print(json.dumps({'active_stage':result['active_stage'],'status':result['status'],'step':a.stage,'action':a.action,'report':str(Path(a.run)/'progress.html')},ensure_ascii=False))
        elif a.command=='substage':
            result=enter_model_substage(a.run,a.phase,a.note)
            print(json.dumps({'phase':a.phase,'name':SUBSTAGE_NAMES[a.phase],
                'progress':str(Path(a.run)/'progress.html')},ensure_ascii=False))
        elif a.command=='usage':
            result=record_model_call(a.run,a.stage,a.seconds,a.input_tokens,a.output_tokens,a.source)
            print(json.dumps({'model_usage_recorded':True,'stage':a.stage,'progress':str(Path(a.run)/'progress.json')},ensure_ascii=False))
        elif a.command=='status':
            print(json.dumps(snapshot(_load(a.run)),ensure_ascii=False,indent=2) if a.json else format_status(a.run))
        else:
            if a.interval<0.2:raise ValueError('--interval must be >= 0.2')
            while True:
                report=snapshot(_load(a.run));print('\033[2J\033[H'+format_status(a.run),flush=True)
                if report['status']=='complete':break
                time.sleep(a.interval)
        return 0
    except (ValueError,OSError,KeyError) as exc:
        print(json.dumps({'error':str(exc)},ensure_ascii=False),file=sys.stderr);return 2

if __name__=='__main__':sys.exit(main())
