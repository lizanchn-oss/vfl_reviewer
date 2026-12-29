"""Synthetic dense object and text tests. Only explicit labels, no model calls."""
import json,sys,shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import test_native_064 as h
from test_batch_060 import fixture
from vfl_data import js,write_json,file_hash
from vfl_objects import unpack
from render_html import render


def generate(out):
    out.mkdir(parents=True,exist_ok=False)
    source=out/'OBJECTS-40.xlsx'
    def change(sheet):
        for i in range(40):
            text=('if cfg=1 then DMA_CTRL.value='+str(i%2)+' check response when enabled' if i<12 else
                  'if cfg=2 then DMA_CTRL.value=0 check response when enabled' if i<21 else
                  '当 cfg=3 时，ez 的 value=1，检查使能后的输出寄存器和采样端口' if i<28 else
                  '当 cfg=3 时，draw 的 value=0，检查使能后的输出寄存器和采样端口' if i<34 else
                  '检查日志输出')
            sheet['G'+str(i+4)]=text
    fixture(source,40,change)
    sha=file_hash(source)
    counts=dict(old_hypothetical_bytes=0,current_bytes=0)
    with TemporaryDirectory() as tmp:
        run=Path(tmp)/'run'
        extra=[]
        for _ in range(40):
            r=json.loads(h.execute(h.SCRIPT,'--run',run,'--source',source,'--host','codeagent','--level','deep',*extra).stdout)
            if r['action']=='finished':break
            assert r['action']=='delegate'
            extra=[] if r['phase']=='probe' else ['--returned',str(r['wave'])]
            for f in h.assignments(r):
                if r['phase']=='probe':
                    h.simulate(f,'probe')
                    continue
                doc=h.read(f['request'])
                assert not any(x in js(doc) for x in ['PRIVATE_H','PRIVATE_A'])
                if any(g[4] for g in doc['objects']) and not (out/'object-request.json').exists():
                    write_json(out/'object-request.json',doc)
                rows={row[0]:row for row in unpack(doc)}
                for part in f['checkpoints']:
                    units=doc['units'][part['first']-1:part['last']]
                    marks=['.']*len(units)
                    group=[]
                    issues=[]
                    for i,(uid,*keys) in enumerate(units,1):
                        ids=[rows[k][3] for k in keys]
                        if len(keys)==1 and ids[0] in {'TP_'+str(n) for n in range(34,40)}:
                            group.append(i)
                        elif len(keys)==1 and ids[0] in ('TP_1','TP_4'):
                            issues.append([i,'T','S','使能条件缺少'+('时序说明' if ids[0]=='TP_1' else '采样说明')])
                        elif len(keys)==2 and set(ids)=={'TP_0','TP_1'}:
                            issues.append([i,'C','S','同一 cfg 与使能条件下，DMA_CTRL.value 的预期分别为 0 和 1。'])
                        else:
                            continue
                        marks[i-1]='!'
                    reason='检查日志输出未说明预期的事件和字段，是否需要补充判定标准？'
                    if group:
                        compact=[[group if len(group)>1 else group[0],'T','P',reason]]
                        full=[[i,'T','P',reason] for i in group]
                        counts['old_hypothetical_bytes']+=len(js(compact).encode())
                        counts['current_bytes']+=len(js(full).encode())
                        issues.extend(full)
                    write_json(part['reply'],dict(batch=part['batch'],done=[[1,len(units)]],issues=issues))
        assert r['action']=='finished' and r['all_scheduled_reviewed'] and not r['native']['differences']
        assert not r['native']['performance']['retry_packets'] and file_hash(source)==sha
        assert (out/'object-request.json').exists()
        shutil.copytree(run/'report',out/'report')
        report=out/'report/review.json'
        data=json.loads(report.read_text(encoding='utf-8').replace(str(source.resolve()),source.name).replace(str(run),'demo'))
        data['review_summary']['simulation']=True
        data['source']['file_name']=source.name+' · 仅为合成判断示例'
        write_json(report,data)
        render(data,report.with_suffix('.html'))
        groups=data['text_groups']
        assert groups['total']==8 and groups['count']==2 and groups['topic_only']==1
        assert len(data['findings'])==9
        assert counts['old_hypothetical_bytes']<counts['current_bytes']
        return dict(simulated=True,source_unchanged=True,text=groups,objects=data['object_summary'],
                    wire=r['native']['performance']['wire'],legacy_hypothetical_vs_current=counts)


if __name__=='__main__':
    print(json.dumps(generate(Path(sys.argv[1]).resolve()),ensure_ascii=False,indent=2))
