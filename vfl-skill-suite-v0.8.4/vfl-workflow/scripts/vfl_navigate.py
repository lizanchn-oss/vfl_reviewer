"""VFL 0.8.4. Loopback report for one locally bound workbook. No file server."""
import argparse
import hashlib
import json
import os
import re
import secrets
import sys
import threading
import time
import webbrowser
import zipfile
from dataclasses import dataclass
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from vfl_win_excel import ExcelError, desktop, reveal
from render_html import adapt, page_html

PAIR={c:pair for pair in ('BC','DE','FG') for c in pair}
CELL=re.compile(r'([B-G])([1-9][0-9]{0,6})')


def plain(val):
    if val is None:return None
    return str(val).replace('\r\n','\n').replace('\r','\n').strip()


@dataclass(frozen=True)
class Target:
    sheet:str
    col:str
    row:int
    expected:tuple
    unique:bool

    @property
    def columns(self):
        return PAIR[self.col]


def index(model):
    """Only allow issue addresses, their record rows and attached parent evidence."""
    from collections import Counter
    sheets={s['name'] for s in model['sheet_view']['sheets']}
    cells={}
    ids=Counter()
    for c in model['sheet_view']['cells']:
        match=CELL.fullmatch(c['coordinate'])
        if not match:continue
        col,row=match.groups()
        val=plain(c.get('value'))
        cells[c['sheet'],c['coordinate']]=val
        if col in 'BDF' and val:ids[c['sheet'],col,val]+=1
    records={r['record_key']:r for r in model['views']['records'] if r.get('record_key')}
    refs=set()
    def allow(ref):
        coord=ref.get('coordinate','')
        sheet=ref.get('sheet')
        m=CELL.fullmatch(coord)
        if sheet not in sheets or not m or int(m[2])>1048576:return
        refs.add((sheet,coord))
        for col in 'BCDEFG':
            if (sheet,col+m[2]) in cells:refs.add((sheet,col+m[2]))
    for p in model['problems']:
        for ref in p['sources']:allow(ref)
        for key in p['record_keys']:
            r=records.get(key,{})
            for record in [r]+[records.get(t['record_key'],{}) for t in r.get('display_parent_chain',[])]:
                for ref in record.get('source_refs') or []:allow(ref)
    result={}
    for sheet,coord in refs:
        col,row=coord[0],coord[1:]
        pair=PAIR[col]
        values=tuple(cells.get((sheet,k+row),'') for k in pair)
        if any(values):
            result[sheet,coord]=Target(sheet,col,int(row),values,ids[sheet,pair[0],values[0]]==1)
    return result


def locate(target,read,last):
    """Validate a pair of source cells against Excel's live Value2, including unsaved edits."""
    def values(pair):return tuple(plain(x) for x in pair)
    expected=target.expected
    original=values(read(target.row,target.row)[0])
    if original==expected:return target.row,''
    # Never use Excel Find; that changes the user's last search options.
    end=last()
    if not 0<end<=100000:raise ExcelError('原位置内容已变，工作表范围过大，未自动改定位。')
    matches=[]
    same_id=[]
    for start in range(1,end+1,2048):
        for i,row in enumerate(read(start,min(start+2047,end)),start):
            current=values(row)
            if current==expected:matches.append(i)
            if expected[0] and current[0]==expected[0]:same_id.append(i)
    if len(matches)==1:
        selected=matches[0]
        message='行号已变化，已匹配原编号与内容。'
    elif not matches and target.unique and same_id==[target.row] and original[0]==expected[0]:
        selected=target.row
        message='编号仍唯一，正文已改。以 Excel 当前内容为准。'
    else:
        raise ExcelError('原位置已变化或匹配不唯一，未跳转。请查看快照并核对编号。')
    if values(read(selected,selected)[0])!=(expected if matches else original):
        raise ExcelError('核对期间内容发生变化，请重试。')
    return selected,message


def file_hash(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1048576),b''):h.update(block)
    return h.hexdigest()


def local(path):
    s=str(path)
    if s.startswith(('\\\\','//')) or ':' in s[2:] or path.name.startswith('~$'):
        raise ExcelError('请选择本机的 Excel 文件。')
    if os.name=='nt':
        import ctypes
        if not path.drive or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2,3,6):
            raise ExcelError('请将文件放在本机磁盘上。')
    resolved=path.resolve()
    if str(resolved).startswith(('\\\\','//')) or resolved.suffix.lower() not in ('.xlsx','.xlsm'):
        raise ExcelError('仅可定位本机 xlsx 或 xlsm。')
    return resolved


def bind_source(report,source,chosen=None,allow_updated=False):
    raw=str(source.get('original_path') or source.get('file_name') or '')
    base=re.split(r'[\\/]',raw)[-1]
    if not base or base in ('.','..'):raise ExcelError('没有原工作簿文件名。')
    if chosen:
        path=local(Path(chosen).absolute())
    elif Path(raw).is_absolute():
        path=local(Path(raw))
    else:
        path=local(report.parent/base)
    if not path.is_file():
        raise ExcelError('原文件不在此位置，请将原 Excel 拖到启动文件上，或用 --workbook 指定。')
    if path.name.casefold()=='source.xlsx' or path.name.casefold()=='source.xlsm':
        if path.parent==(report.parent.parent) and (path.parent/'state.sqlite3').exists():
            raise ExcelError('不可将 RUN 快照用作可修改原表。')
    if not chosen or not allow_updated:
        if file_hash(path)!=source.get('sha256'):
            raise ExcelError('报告与文件版本不同。确认是修改后的原表后，显式指定 --workbook 和 --allow-updated。')
    # Reject macro sheets even for explicitly rebound copies. Never edit OOXML.
    with zipfile.ZipFile(path) as book:
        if any('macrosheet' in entry.lower() for entry in book.namelist()):
            raise ExcelError('含 Excel 4.0 宏表的文件只支持快照核对。')
    return path


class Session:
    def __init__(self,path,targets):
        self.path=path
        self.targets=targets
        self.digest=file_hash(path)

    def before_open(self):
        if file_hash(self.path)!=self.digest:
            raise ExcelError('磁盘文件已变化，请核实版本并重新启动定位。')

    def move(self,ref):
        if ref not in self.targets:raise ExcelError('该位置不是本报告的可定位证据。')
        if local(self.path)!=self.path:raise ExcelError('原文件路径已改变，请重新绑定。')
        with desktop() as office:
            return reveal(office,self.path,self.targets[ref],locate,self.before_open)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass  # Keep paths and session secrets out of access logs.

    def setup(self):
        super().setup()
        self.connection.settimeout(6)

    def send(self,status,obj=None):
        page=isinstance(obj,bytes)
        data=obj if page else json.dumps(obj or {},ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',('text/html' if page else 'application/json')+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'nonce-"+self.server.nonce+"'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        return self.headers.get_all('Host')==[self.server.host]

    def do_GET(self):
        if not self.valid_host():return self.send(404)
        if self.path==self.server.route+'ready':
            return self.send(200,dict(loaded=self.server.loaded.is_set()))
        if self.path!=self.server.route:return self.send(404)
        self.server.touch()
        self.send(200,self.server.page)

    def do_POST(self):
        s=self.server
        if (not self.valid_host() or self.path not in (s.route+'goto',s.route+'stop',s.route+'loaded')
            or self.headers.get_all('Origin')!=['http://'+s.host]
            or self.headers.get_all('X-VFL-Session')!=[s.key]
            or self.headers.get_content_type()!='application/json'
            or self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length',[]))!=1):
            return self.send(403)
        try:
            size=int(self.headers['Content-Length'])
            if not 0<size<=1024:return self.send(400)
            data=json.loads(self.rfile.read(size).decode('utf-8'))
        except (ValueError,UnicodeError,RecursionError):return self.send(400)
        if self.path==s.route+'loaded':
            if data!={}:return self.send(400)
            s.loaded.set()
            s.touch()
            return self.send(200,dict(loaded=True))
        if not s.guard.acquire(False):return self.send(409,dict(error='正在定位，请稍后重试。'))
        try:
            if self.path==s.route+'stop':
                if data!={}:return self.send(400)
                s.stop.set()
                return self.send(200,dict(stopped=True))
            if (not isinstance(data,dict) or set(data)!={'sheet','coordinate'}
                or not all(isinstance(x,str) for x in data.values())):return self.send(400)
            ref=data['sheet'],data['coordinate']
            if ref not in s.session.targets:
                return self.send(403,dict(error='此坐标未绑定到本报告，仍可在快照中查看。'))
            s.touch()
            try:result=s.session.move(ref)
            except ExcelError as exc:return self.send(409,dict(error=str(exc)))
            except Exception:return self.send(503,dict(error='无法访问 Excel，请检查桌面会话、文件权限及编辑状态。'))
            self.send(200,result)
        finally:
            s.touch()
            s.guard.release()


class Server(ThreadingHTTPServer):
    allow_reuse_address=False

    def server_bind(self):
        # Avoid HTTPServer's reverse-DNS lookup, even when completely offline.
        from socketserver import TCPServer
        TCPServer.server_bind(self)
        self.server_name,self.server_port=self.server_address

    def __init__(self,model,session,idle=3600):
        super().__init__(('127.0.0.1',0),Handler)
        self.host='127.0.0.1:'+str(self.server_port)
        self.route='/'+secrets.token_urlsafe(24)+'/'
        self.key=secrets.token_urlsafe(32)
        self.nonce=secrets.token_urlsafe(24)
        self.session=session
        self.guard=threading.Lock()
        self.stop=threading.Event()
        self.loaded=threading.Event()
        self.timeout=.3
        self.idle=idle
        self.touch()
        # Never read or serve scripts from the report's HTML file.
        self.page=page_html(model,'',dict(key=self.key,name=session.path.name),self.nonce).encode('utf-8')

    def touch(self):self.expires=time.monotonic()+self.idle

    def run(self):
        while not self.stop.is_set() and (time.monotonic()<self.expires or self.guard.locked()):
            self.handle_request()


def main(argv=None):
    p=argparse.ArgumentParser(description='Windows Excel 定位。仅在本机处理可信工作簿。')
    p.add_argument('--report',type=Path)
    p.add_argument('--workbook',type=Path)
    p.add_argument('--allow-updated',action='store_true')
    p.add_argument('--idle-minutes',type=int,default=60)
    p.add_argument('--no-browser',action='store_true')
    args=p.parse_args(argv)
    if sys.platform!='win32' or sys.version_info<(3,10):
        p.error('增强模式要求 Windows、Python 3.10+ 和 Microsoft Excel。其他环境请打开 review.html。')
    if not 1<=args.idle_minutes<=1440:p.error('空闲时间为 1 至 1440 分钟。')
    if args.allow_updated and not args.workbook:p.error('请明确指定修改后的 --workbook 文件。')
    try:
        report=(args.report or Path(sys.argv[0]).resolve().with_name('review.json')).resolve()
        model=adapt(json.loads(report.read_text(encoding='utf-8-sig')))
        path=bind_source(report,model['original']['source'],args.workbook,args.allow_updated)
        session=Session(path,index(model))
        if not session.targets:raise ExcelError('没有可核对的原表位置，请打开离线报告。')
        with Server(model,session,args.idle_minutes*60) as s:
            url='http://'+s.host+s.route
            print('已绑定',path,'\n本机报告地址（请勿分享）',url,'\n请保留此窗口。按 Ctrl+C 退出，不会关闭 Excel。',flush=True)
            if not args.no_browser:webbrowser.open(url)
            s.run()
    except KeyboardInterrupt:pass
    except (ExcelError,OSError,ValueError,TypeError,KeyError,zipfile.BadZipFile) as e:
        print('无法启动定位。',str(e)[:300],file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':sys.exit(main())
