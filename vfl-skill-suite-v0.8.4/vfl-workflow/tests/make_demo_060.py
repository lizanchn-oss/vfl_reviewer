"""Create a public synthetic example. No user workbooks or model calls."""
from pathlib import Path
import sys
import json
from contextlib import closing
from tempfile import TemporaryDirectory
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import vfl_batch as api
import vfl_batch_store as store
from vfl_excel import BASE
from vfl_packets import request
from vfl_data import connect, write_json, file_hash
from vfl_jobs import export_report
from render_html import render


def demo(dest):
    dest.mkdir(parents=True,exist_ok=False)
    sheet_path=dest/'DEMO.xlsx'
    w=Workbook()
    s=w.active
    s.title='vmm_planner'
    for row in BASE:
        s.append(row)
    s.append([None,'FL_DMA','DMA 控制器','FL_BUS','总线访问',None,None,'合成示例，仅用于测试'])
    for unit,txt in [
        ('TP_0','当 MODE=1 时，DMA_CTRL 允许写入'),
        ('TP_1','当 MODE=0 时，DMA_CTRL 禁止写入'),
        ('TP_2','检查 DMA_STATUS 复位值为 0'),
        ('TP_3','DMA_DONE 置位后上报完成中断'),
        ('TP_4','当 MODE=1 时，DMA_CTRL 禁止写入'),
        (None,'描述缺少对应的测试点名称，请确认')]:
        s.append([None,None,None,None,None,unit,txt])
    s.freeze_panes='B3'
    for col,width in zip('ABCDEFGH',[22,16,36,14,40,14,49,32]):
        s.column_dimensions[col].width=width
    for row in s:
        s.row_dimensions[row[0].row].height=28
        for c in row:
            head=c.row<3
            c.fill=PatternFill('solid',fgColor='17375E' if head else 'E9F3FA' if c.row%2 else 'FFFFFF')
            c.font=Font(name='Arial',size=11,bold=head,color='FFFFFF' if head else '18364C')
            c.alignment=Alignment(vertical='center',wrap_text=True)
    w.save(sheet_path)
    sha=file_hash(sheet_path)
    out=dest/'report'
    with TemporaryDirectory() as temp:
        run=Path(temp)/'run'
        assert store.prepare(run,sheet_path)['auto_core_layout_confirmed']
        with closing(connect(run)) as db:
            store.plan(db,run)
            cfg=store.verify(db,run)
            n=0
            while (item:=store.job(db,cfg)):
                view=item['view']
                names={r[0]:r[3] for r in view['records']}
                answer=dict(batch=item['id'],ok=[],issues=[])
                for u,*keys in view['units']:
                    if {names[k] for k in keys}=={'TP_0','TP_4'}:
                        answer['issues'].append(dict(unit=u,type='conflict',status='definite',refs=keys,
                            reason='【合成回执】MODE=1 时，对 DMA_CTRL 写入权限同时规定允许和禁止。请核对适用条件。'))
                        n+=1
                    else:
                        answer['ok'].append(u)
                if item['kind']=='local':
                    write_json(dest/'local-request.json',request(view,item['id'],cfg['profile']))
                    write_json(dest/'local-reply.json',answer)
                if answer['issues']:
                    write_json(dest/'request.json',request(view,item['id'],cfg['profile']))
                    write_json(dest/'reply.json',answer)
                store.submit(db,cfg,answer,'demo')
            assert n==1 and file_hash(sheet_path)==sha
            export_report(db,run,out)
            api.audit_files(db,out)
            p=out/'review.json'
            data=json.loads(p.read_text(encoding='utf-8').replace(str(dest.resolve()),'demo').replace(str(run),'demo-run'))
            data['source']['file_name']='DEMO.xlsx · 合成数据与模拟回执 · 未调用模型'
            data['review_summary']['simulation']=True
            assert data['pending_g_only_count']==1 and data['finding_groups']==1
            write_json(p,data)
            print(render(data,out/'review.html')['validation'])


if __name__=='__main__':
    demo(Path(sys.argv[1]).resolve())
