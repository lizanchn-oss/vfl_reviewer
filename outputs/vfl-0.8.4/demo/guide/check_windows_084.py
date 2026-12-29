"""Optional desktop smoke test. Only for the exact, unmodified packaged DMA demo."""
import sys
import json
from pathlib import Path

def check(folder):
    sys.path.insert(0,str(folder/'VFL-Excel.pyz'))
    import vfl_navigate as nav
    report=folder/'review.json'
    model=nav.adapt(json.loads(report.read_text(encoding='utf-8')))
    path=nav.bind_source(report,model['original']['source'],folder/'DMA-Review.xlsx')
    digest=nav.file_hash(path)
    if digest!='f3bd5cef0c1abd8b60c148c1322f0337fe72bd94ca320b3926c1c965cb6399f3':
        raise ValueError('只允许使用随包的未修改 DMA-Review.xlsx。')
    session=nav.Session(path,nav.index(model))
    for n,coordinate in enumerate(('G4','G39','G4')):
        r=session.move(('DMA 控制',coordinate))
        if r['coordinate']!=coordinate or (n and not r['reused']):
            raise RuntimeError('未能确认工作簿复用或实际位置。')
        print('PASS',coordinate,'复用' if r['reused'] else '打开',r.get('warning',''))
    if nav.file_hash(path)!=digest:
        raise RuntimeError('样例磁盘内容有变化，请核对。')
    print('PASS 样例定位、工作簿复用、磁盘内容检查。Excel 保持打开。')

if __name__=='__main__':
    if sys.platform!='win32':sys.exit('请在 Windows 桌面 Microsoft Excel 环境中运行。')
    try:check(Path(__file__).resolve().parent)
    except Exception as e:sys.exit('未通过。'+str(e))
