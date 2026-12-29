"""0.8.4 native report handoff. No COM or workbook operations in the parent."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time

MODES=('auto','offline','never')
START_WAIT=12.0
PAGE_WAIT=4.0
MESSAGES={
    'loaded':'增强报告页面已加载。点击绿色坐标后才连接 Excel。',
    'sent':'已请求打开增强报告，暂未收到页面确认。若未显示，可双击 Open-VFL.cmd。',
    'offline':'已请求打开离线 HTML，坐标可查看快照。',
    'manual':'未能自动打开，请使用交付的 review.html 或可用的 Open-VFL.cmd。',
    'disabled':'已按设置关闭自动打开。',
    'already_handled':'本次评审已处理过报告启动，未重复弹窗。',
}
REASONS={
    'source':'原表版本或路径无法确认，未启用 Excel 直达。',
    'desktop':'未检测到可用的 Windows 桌面 Excel。',
    'startup':'本机定位服务启动失败。',
    'timeout':'本机定位服务未及时就绪。',
    'browser':'增强报告浏览器请求失败。',
    'stopped':'本机服务已停止。',
}


def outcome(state,reason=None):
    return dict(state=state,reason=reason,message=REASONS.get(reason,'')+MESSAGES[state])


def serve(report,digest):
    # Executed from installed, isolated code. Never execute anything from RUN.
    from vfl_navigate import Server,Session,ExcelError,adapt,index,bind_source
    raw=report.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=digest:
        print('source',flush=True)
        return 1
    model=adapt(json.loads(raw.decode('utf-8-sig')))
    del raw
    try:
        path=bind_source(report,model['original']['source'])
        session=Session(path,index(model))
        if session.digest!=model['original']['source']['sha256'] or not session.targets:
            raise ExcelError('source')
    except (ExcelError,OSError):
        print('source',flush=True)
        return 1
    with Server(model,session) as server:
        del model
        # One private pipe, never the agent's stdout, a command line or a log file.
        print(server.host+server.route,flush=True)
        sys.stdout.close()
        server.run()
    return 0


def windows_excel():
    if sys.platform!='win32':return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,r'Excel.Application\CLSID') as key:
            return bool(winreg.QueryValueEx(key,'')[0])
    except OSError:return False


def request_browser(url):
    try:
        if sys.platform=='win32':
            os.startfile(url)
            return True
        if sys.platform!='darwin' and not (os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY')):
            return False
        import webbrowser
        return bool(webbrowser.open(url))
    except Exception:
        return False


def launch(report):
    with report.open('rb') as f:
        digest=hashlib.sha256()
        for block in iter(lambda:f.read(1048576),b''):digest.update(block)
    script=Path(getattr(__loader__,'archive',__file__)).resolve()
    options=({'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt'
             else {'start_new_session':True})
    return subprocess.Popen([sys.executable,'-I','-S','-B','-X','utf8',str(script),
                              '--serve',str(report),digest.hexdigest()],
        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
        bufsize=0,close_fds=True,cwd=str(script.parent),**options)


def handshake(child):
    # Anonymous pipes support Windows without requiring select() on handles.
    inbox=queue.Queue()
    def receive():
        try:
            with child.stdout as stream:
                line=stream.readline(128).decode('ascii').strip()
        except Exception:line=''
        inbox.put(line)
    threading.Thread(target=receive,daemon=True).start()
    try:line=inbox.get(timeout=START_WAIT)
    except queue.Empty:return None,'timeout'
    if line=='source':return None,'source'
    match=re.fullmatch(r'127\.0\.0\.1:([1-9][0-9]{0,4})(/[A-Za-z0-9_-]{32}/)',line)
    if not match or int(match[1])>65535:return None,'startup'
    return (int(match[1]),match[2]),None


def page_state(address):
    port,route=address
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=.6)
    try:
        conn.request('GET',route+'ready')
        reply=conn.getresponse()
        if reply.status!=200:raise OSError('not ready')
        data=json.loads(reply.read(128))
        if type(data.get('loaded')) is not bool:raise ValueError('invalid state')
        return data['loaded']
    finally:conn.close()


def enhanced(report):
    child=launch(report)
    requested=False
    try:
        address,reason=handshake(child)
        if reason:return outcome('manual',reason)
        page_state(address)
        port,route=address
        requested=request_browser('http://127.0.0.1:'+str(port)+route)
        if not requested:return outcome('manual','browser')
        deadline=time.monotonic()+PAGE_WAIT
        while True:
            if child.poll() is not None:return outcome('manual','stopped')
            responding=False
            try:
                if page_state(address):return outcome('loaded')
                responding=True
            except (OSError,http.client.HTTPException,ValueError):
                if child.poll() is not None:return outcome('manual','stopped')
            if time.monotonic()>=deadline:
                return outcome('sent') if responding else outcome('manual','stopped')
            time.sleep(.12)
    finally:
        # Only stop our own failed startup, before a browser can request Excel.
        if not requested and child.poll() is None:
            child.terminate()
            child.wait(timeout=1)


def deliver(result,mode):
    if mode not in MODES or mode=='never':return outcome('disabled')
    html=Path(result['html'])
    report=html.with_name('review.json')
    reason=None
    if mode=='auto' and result.get('excel_launcher'):
        try:
            if windows_excel():
                state=enhanced(report)
                if state['state']!='manual':return state
                reason=state['reason']
            else:reason='desktop'
        except Exception:reason='startup'
    if html.is_file() and html.name=='review.html' and not html.is_symlink() and request_browser(html.as_uri()):
        return outcome('offline',reason)
    return outcome('manual',reason)


def once(run,result,mode):
    # Persist no browser credentials or local URL. A separate marker survives
    # report re-export, concurrent late notifications and scheduler restarts.
    marker=run/'report-open.json'
    try:
        with marker.open('x',encoding='utf-8') as f:
            f.write('{"state":"starting"}\n')
    except FileExistsError:return outcome('already_handled')
    except OSError:return outcome('manual')
    try:
        state=deliver(result,mode)
    except Exception:
        state=outcome('manual','startup')
    try:
        from vfl_data import write_json
        write_json(marker,dict(mode=mode,**state))
    except OSError:pass
    return state


def worker():
    if len(sys.argv)!=4 or sys.argv[1]!='--serve' or not sys.flags.isolated:return 2
    return serve(Path(sys.argv[2]),sys.argv[3])


def portable_demo():
    # Optional Windows dry run for a delivered report. It has no review state.
    if not sys.flags.isolated:return 2
    folder=Path(sys.argv[0]).resolve().parent
    state=deliver(dict(html=str(folder/'review.html'),excel_launcher=True),'auto')
    print(state['message'])
    return int(state['state']=='manual')


if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    sys.exit(worker())
