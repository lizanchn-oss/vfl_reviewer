"""No Excel dependency. Exercise every handoff including raw IDispatch argument layout."""
import ctypes as C
import http.client
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import vfl_win_excel as win
import vfl_navigate as nav
from demo_082 import generate

class Obj:
    def __init__(self,**props):
        self.props=props
        self.writes=[]
        self.methods=[]
    def get(self,k,*args):
        v=self.props[k]
        return v(*args) if callable(v) else v
    def put(self,k,v):
        self.writes.append((k,v))
        self.props[k]=v
    def method(self,k,*args):
        self.methods.append((k,args))
        return self.props[k](*args)


def fake(path,opened=True):
    values=[('foo','bar'),('TP_A','old'),('TP_B','unsaved note')]
    def ranges(name):
        if name=='G2':return cell
        if name=='F2:G2':return Obj(Value2=values[1:2])
        if name=='F1:G3':return Obj(Value2=values)
        raise AssertionError(name)
    page=Obj(Name='Data',Visible=-1,Range=ranges,UsedRange=Obj(Rows=Obj(Count=3),Row=1))
    cell=Obj(Row=2,Column=7,Parent=page,EntireRow=Obj(Hidden=False),EntireColumn=Obj(Hidden=False))
    book=Obj(Name=path.name,FullName=str(path),ReadOnly=False,Saved=False,Activate=lambda:None,
             Worksheets=Obj(Item=lambda name:page))
    books=Obj(Count=int(opened),Item=lambda i:book,Open=lambda *a:book)
    app=Obj(Ready=True,Visible=opened,ActiveCell=cell,ActiveWorkbook=book,Workbooks=books,
            AutomationSecurity=1,EnableEvents=True,CutCopyMode=False,ProtectedViewWindows=Obj(Count=0),Goto=lambda *x:None)
    def new():
        if opened:raise AssertionError('Duplicate open')
        return app
    return SimpleNamespace(instances=lambda:[app] if opened else [],new=new,focus=lambda a:True,
              ensure_free=lambda p:None,app=app,values=values,cell=cell,book=book,books=books,page=page)


class Automation(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/'A 表.xlsx'
        self.office=fake(self.path)
        self.t=nav.Target('Data','G',2,('TP_A','old'),True)

    def move(self):
        return win.reveal(self.office,self.path,self.t,nav.locate)

    def test_exact_reuse_unsaved(self):
        a=self.office
        a.values[1]=('TP_A','unsaved replacement')
        for _ in range(2):
            r=self.move()
            self.assertTrue(r['reused'])
            self.assertIn('正文已改',r['warning'])
        self.assertEqual(a.values[1],('TP_A','unsaved replacement'))
        self.assertFalse(a.book.props['Saved'])
        self.assertFalse(a.book.writes or a.cell.writes or a.books.methods)
        self.assertEqual(a.book.methods,[('Activate',())]*2)
        self.assertEqual(a.app.methods,[('Goto',(a.cell,True))]*2)
        self.assertEqual(a.app.props['EnableEvents'],True)

    def test_other_instance(self):
        other=fake(self.path.parent/'other.xlsx')
        self.office.instances=lambda:[other.app,self.office.app]
        self.assertTrue(self.move()['reused'])
        self.assertFalse(other.app.writes or other.book.methods)

    def test_no_reopen_if_busy_or_conflicting(self):
        self.office.book.props['FullName']='other/A 表.xlsx'
        with self.assertRaises(nav.ExcelError):self.move()
        self.office.app.props['Ready']=False
        with self.assertRaises(nav.ExcelError):self.move()
        self.assertFalse(self.office.app.methods or self.office.books.methods)

    def test_ambiguous_instance(self):
        self.office.instances=lambda:[self.office.app,fake(self.path).app]
        with self.assertRaises(nav.ExcelError):self.move()

    def test_hidden_and_cut(self):
        for obj,key in [(self.office.page,'Visible'),(self.office.app,'CutCopyMode'),(self.office.cell.get('EntireRow'),'Hidden')]:
            old=obj.props[key]
            obj.props[key]=True
            with self.assertRaises(nav.ExcelError):self.move()
            self.assertFalse(self.office.app.methods)
            obj.props[key]=old

    def test_open_once(self):
        self.office=fake(self.path,False)
        self.assertFalse(self.move()['reused'])
        self.assertEqual(self.office.books.methods,[('Open',(str(self.path),0,False))])
        self.assertEqual(self.office.app.writes[1:3],[('AutomationSecurity',3),('AutomationSecurity',1)])
        self.assertTrue(self.office.app.props['UserControl'])

    def test_visible_app_reused(self):
        a=self.office
        a.books.props['Count']=0
        self.assertFalse(self.move()['reused'])
        self.assertEqual(len(a.books.methods),1)
        self.assertNotIn(('UserControl',True),a.app.writes)

    def test_open_failure_restore(self):
        a=self.office
        a.books.props['Count']=0
        def fail(*args):raise nav.ExcelError('blocked')
        a.books.props['Open']=fail
        with self.assertRaises(nav.ExcelError):self.move()
        self.assertTrue(a.app.get('EnableEvents'))
        self.assertEqual(a.app.get('AutomationSecurity'),1)

    def test_disk_changed(self):
        self.path.write_text('A')
        s=nav.Session(self.path,{})
        self.path.write_text('B')
        with self.assertRaises(nav.ExcelError):s.before_open()

    def test_locked(self):
        self.office=fake(self.path,False)
        self.path.with_name('~$'+self.path.name).touch()
        with self.assertRaises(nav.ExcelError):self.move()
        self.assertFalse(self.office.books.methods)

    def test_event_restore_on_error(self):
        def fail(*a):raise win.ExcelError('busy')
        self.office.app.props['Goto']=fail
        with self.assertRaises(nav.ExcelError):self.move()
        self.assertTrue(self.office.app.props['EnableEvents'])

    def test_move_and_ambiguity(self):
        live=[('a','1'),('b','2'),('TP_A','old')]
        def find():return nav.locate(self.t,lambda lo,hi:live[lo-1:hi],lambda:len(live))
        self.assertEqual(find()[0],3)
        live.append(('TP_A','old'))
        with self.assertRaises(nav.ExcelError):find()
        live[:]=[('TP_A','new'),('x','2')]
        with self.assertRaises(nav.ExcelError):find()

    def test_dispatch_invoke(self):
        self.assertEqual(C.sizeof(win.Variant),24 if C.sizeof(win.P)==8 else 16)
        captured=[]
        @win.CALL(win.I,win.P,win.P,win.P,win.U,win.U,win.P)
        def ids(this,null,words,n,lcid,result):
            captured.append(C.cast(words,C.POINTER(C.c_wchar_p))[0])
            C.cast(result,C.POINTER(win.I))[0]=5
            return 0
        @win.CALL(win.I,win.P,win.I,win.P,win.U,win.H,win.P,win.P,win.P,win.P)
        def invoke(this,member,null,lcid,how,params,out,info,bad):
            p=C.cast(params,C.POINTER(win.Params)).contents
            captured.append((member,how,p.size,p.args[0].vt,p.args[0].flag,p.args[1].vt,p.args[1].ptr))
            return 0
        table=(win.P*7)()
        table[5]=C.cast(ids,win.P)
        table[6]=C.cast(invoke,win.P)
        ptr=win.P(C.addressof(table))
        off=SimpleNamespace(refs=[],clear=lambda v:None,convert=lambda v:None)
        win.Dispatch(off,C.addressof(ptr)).method('Goto',win.Dispatch(off,1234),True)
        self.assertEqual(captured,['Goto',(5,1,2,11,-1,9,1234)])


class Bridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        generate(cls.root)
        cls.report=cls.root/'review.json'
        cls.data=json.loads(cls.report.read_text())
        cls.model=nav.adapt(cls.data)

    def setUp(self):
        self.workbook=nav.bind_source(self.report,self.data['source'])
        self.targets=nav.index(self.model)

    def test_allowlist(self):
        self.assertIn(('DMA 控制','G39'),self.targets)
        self.assertIn(('DMA 控制','E3'),self.targets)
        self.assertNotIn(('DMA 控制','G7'),self.targets)
        self.assertNotIn(('DMA 控制','H4'),self.targets)

    def test_wrong_version(self):
        with self.assertRaises(nav.ExcelError):
            nav.bind_source(self.report,self.data['source'],self.root/'VFL-locations.xlsx')

    def test_packaged_isolated(self):
        import subprocess
        pyz=self.root/'VFL-Excel.pyz'
        cmd=[sys.executable,'-I','-S','-B',str(pyz),'--help']
        self.assertIn(b'--workbook',subprocess.check_output(cmd))
        self.assertTrue((self.root/'Open-VFL.cmd').exists())

    def test_http(self):
        hits=[]
        class Simulated(nav.Session):
            def move(self,ref):
                hits.append(ref)
                return {'coordinate':ref[1],'reused':True}
        s=nav.Server(self.model,Simulated(self.workbook,self.targets))
        with s:
            thread=threading.Thread(target=s.run,daemon=True)
            thread.start()
            def fetch(route,method='GET',body=None,**over):
                headers={'Origin':'http://'+s.host,'X-VFL-Session':s.key,'Content-Type':'application/json'}
                headers.update(over)
                conn=http.client.HTTPConnection(s.host,timeout=3)
                conn.request(method,route,None if body is None else json.dumps(body),headers)
                result=conn.getresponse()
                status,payload=result.status,result.read()
                conn.close()
                return status,payload
            try:
                good={'sheet':'DMA 控制','coordinate':'G4'}
                self.assertEqual(fetch('/review.json')[0],404)
                self.assertEqual(fetch(s.route,Host='example.org')[0],404)
                status,body=fetch(s.route)
                self.assertEqual(status,200)
                self.assertIn(s.key.encode(),body)
                self.assertEqual(fetch(s.route+'goto')[0],404)
                for header in [{'X-VFL-Session':'bad'},{'Origin':'null'},{'Origin':'http://example.org'},{'Host':'evil'}]:
                    self.assertEqual(fetch(s.route+'goto','POST',good,**header)[0],403)
                self.assertEqual(fetch(s.route+'goto','POST',dict(good,path='A.xlsx'))[0],400)
                for addr in ['G7','H4','G4:G10','G4;cmd','A0','XFD9999999']:
                    self.assertEqual(fetch(s.route+'goto','POST',dict(good,coordinate=addr))[0],403)
                with s.guard:self.assertEqual(fetch(s.route+'goto','POST',good)[0],409)
                self.assertFalse(hits)
                self.assertEqual(fetch(s.route+'goto','POST',good)[0],200)
                self.assertEqual(hits,[('DMA 控制','G4')])
                self.assertEqual(fetch(s.route+'stop','POST',{})[0],200)
            finally:
                s.stop.set()
                thread.join(2)
                self.assertFalse(thread.is_alive())
