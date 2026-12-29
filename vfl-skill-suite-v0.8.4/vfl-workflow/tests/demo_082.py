"""Small Chinese offline example using the installed native protocol, simulated responses."""
import json,sys,shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import test_native_064 as h
from test_batch_060 import fixture
from vfl_data import write_json,file_hash
from vfl_objects import unpack
from render_html import render


def generate(out):
    out.mkdir(parents=True,exist_ok=True)
    source=out/'DMA-Review.xlsx'
    def change(s):
        s.title="DMA 控制"
        s['B3']='DMA';s['C3']='直接存储器访问';s['D3']='CTRL';s['E3']='当 MODE=1 时，DMA_CTRL 允许写入。'
        for i in range(40):
            s['F'+str(4+i)]=f'DMA_CH{i:02d}'
            s['G'+str(4+i)]=f'当通道 {i} 空闲时，发起 4 字节读请求，检查数据与参考值一致。'
        for i in (4,39):
            s['F'+str(i)]='CTRL_WRITE' if i==4 else 'CTRL_LOCK'
            s['G'+str(i)]='当 MODE=1 时，DMA_CTRL '+('允许' if i==4 else '禁止')+'写入，读回值应为 '+('0x01' if i==4 else '0x00')+'。'
        s['G8']='长度字段宽度为 8 位，无符号最大值为 511。'
        s['G12']='当 MODE=1 时，DMA_CTRL 禁止写入。'
        s['G17']='将 32 位总线的单次传输量设置为 8 字节，单次传输仅占一拍。'
        s['G41']='计数器值必须同时大于 12 且小于 5。'
    fixture(source,40,change)
    sha=file_hash(source)
    with TemporaryDirectory() as tmp:
        run=Path(tmp)/'run'
        extra=[]
        for _ in range(40):
            r=json.loads(h.execute(h.SCRIPT,'--run',run,'--source',source,'--host','opencode',*extra).stdout)
            if r['action']=='finished':break
            assert r['action']=='delegate',r
            extra=[] if r['phase']=='probe' else ['--returned',*r['groups']]
            for f in h.assignments(r):
                if r['phase']=='probe':
                    h.simulate(f,'probe')
                    continue
                doc=h.read(f['request'])
                rows={row[0]:row for row in unpack(doc)}
                for part in f['checkpoints']:
                    units=doc['units'][part['first']-1:part['last']]
                    issues=[]
                    for i,(uid,*keys) in enumerate(units,1):
                        ids=[rows[k][3] for k in keys]
                        if len(keys)==2 and set(ids)=={'CTRL_WRITE','CTRL_LOCK'}:
                            issues.append([i,'C','D','同一 MODE=1 条件下，DMA_CTRL 的写入权限和读回预期相互矛盾。'])
                        if len(keys)==1:
                            reason={'DMA_CH04':'8 位无符号数的最大值是 255，正文写为 511。','DMA_CH13':'32 位总线一拍传输 4 字节，与要求的 8 字节不一致。','DMA_CH37':'同一计数值无法同时满足这两个不等式。'}.get(ids[0])
                            if reason:issues.append([i,'T','D',reason])
                            if ids[0]=='DMA_CH08':
                                issues.append([i,'M','D','父级 CTRL 允许写入，但测试点在相同模式下禁止写入。',[rows[keys[0]][1]]])
                    write_json(part['reply'],dict(batch=part['batch'],done=[[1,len(units)]],issues=issues))
        assert r['action']=='finished' and r['scope']['level']=='light' and file_hash(source)==sha
        assert Path(r['json']).with_name('Open-VFL.cmd').is_file(), 'native launcher missing'
        data=h.read(r['json'])
        data['source'].update(file_name='DMA-Review.xlsx · 合成样例',original_path=source.name)
        data['review_summary']['simulation']=True
        write_json(out/'review.json',data)
        render(data,out/'review.html')
        print([i['type'] for i in data['findings']])
        assert len(data['findings'])==5
if __name__=='__main__':generate(Path(sys.argv[1]).resolve())
