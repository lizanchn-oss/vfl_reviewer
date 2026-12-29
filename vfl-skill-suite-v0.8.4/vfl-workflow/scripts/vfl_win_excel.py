"""Interactive desktop Excel navigation. Only stdlib + Windows COM, no macros or shell.
Small typed subset of IDispatch. Every COM reference belongs to one STA transaction.
"""
import ctypes as C
import os
import uuid
from contextlib import contextmanager

I=C.c_int32
U=C.c_uint32
H=C.c_uint16
P=C.c_void_p
CALL=getattr(C,'WINFUNCTYPE',C.CFUNCTYPE)
IID=(C.c_ubyte*16).from_buffer_copy(uuid.UUID('00020400-0000-0000-c000-000000000046').bytes_le)
CLSID=(C.c_ubyte*16).from_buffer_copy(uuid.UUID('00024500-0000-0000-c000-000000000046').bytes_le)
NULL=(C.c_ubyte*16)()


class ExcelError(Exception):
    pass


class Value(C.Union):
    _fields_=[('i',I),('dbl',C.c_double),('flag',C.c_int16),('ptr',P),('pair',P*2)]


class Variant(C.Structure):
    _anonymous_=('value',)
    _fields_=[('vt',H),('reserved',H*3),('value',Value)]


class Params(C.Structure):
    _fields_=[('args',C.POINTER(Variant)),('names',C.POINTER(I)),('size',U),('named',U)]


class ExceptionInfo(C.Structure):
    _fields_=[('code',H),('reserved',H),('source',P),('description',P),('help',P),
              ('context',U),('reserved2',P),('fill',P),('status',I)]


def bind(lib,name,returns,*types):
    f=getattr(lib,name)
    f.restype=returns
    f.argtypes=types
    return f


def ok(hr):
    if hr<0:
        raise ExcelError('Excel 无法响应，请先结束单元格编辑或处理对话框，再重试。错误 %08X'%(hr&0xffffffff))


def call(ptr,index,ret,*types):
    address=C.cast(ptr,C.POINTER(C.POINTER(P))).contents[index]
    return CALL(ret,*types)(address)


class Dispatch:
    def __init__(self,office,ptr):
        if not ptr:raise ExcelError('未取得 Excel 对象。')
        self.office,self.ptr=office,ptr
        office.refs.append(ptr)

    def invoke(self,name,how,*values):
        ptr=self.ptr
        names=(C.c_wchar_p*1)(name)
        member=I()
        ok(call(ptr,5,I,P,P,P,U,U,P)(ptr,C.byref(NULL),names,1,0x409,C.byref(member)))
        args=(Variant*len(values))()
        strings=[]
        info=ExceptionInfo()
        value=Variant()
        try:
            for v,item in zip(args,reversed(values)):
                if isinstance(item,Dispatch):v.vt,v.ptr=9,item.ptr
                elif isinstance(item,str):
                    b=self.office.alloc(item)
                    if not b:raise MemoryError()
                    strings.append(b)
                    v.vt,v.ptr=8,b
                elif isinstance(item,bool):v.vt,v.flag=11,(-1 if item else 0)
                elif isinstance(item,int):v.vt,v.i=3,item
                else:raise TypeError('Unsupported Excel argument')
            put=how==4
            key=I(-3)
            params=Params(args,C.pointer(key) if put else None,len(values),int(put))
            bad=U()
            ok(call(ptr,6,I,P,I,P,U,H,P,P,P,P)(ptr,member,C.byref(NULL),0x409,how,
                 C.byref(params),C.byref(value),C.byref(info),C.byref(bad)))
            return self.office.convert(value)
        finally:
            self.office.clear(C.byref(value))
            for b in strings+[info.source,info.description,info.help]:
                if b:self.office.free(b)

    def get(self,name,*args):return self.invoke(name,2,*args)
    def method(self,name,*args):return self.invoke(name,1,*args)
    def put(self,name,value):return self.invoke(name,4,value)


class Office:
    def __init__(self):
        self.refs=[]
        self.ole=C.WinDLL('ole32.dll')
        auto=C.WinDLL('oleaut32.dll')
        self.active=bind(auto,'GetActiveObject',I,P,P,P)
        self.alloc=bind(auto,'SysAllocString',P,C.c_wchar_p)
        self.free=bind(auto,'SysFreeString',None,P)
        self.clear=bind(auto,'VariantClear',I,P)
        self.dims=bind(auto,'SafeArrayGetDim',U,P)
        self.lb=bind(auto,'SafeArrayGetLBound',I,P,U,P)
        self.ub=bind(auto,'SafeArrayGetUBound',I,P,U,P)
        self.access=bind(auto,'SafeArrayAccessData',I,P,P)
        self.unlock=bind(auto,'SafeArrayUnaccessData',I,P)
        self.user=C.WinDLL('user32.dll')
        self.native=bind(C.WinDLL('oleacc.dll'),'AccessibleObjectFromWindow',I,P,U,P,P)

    def convert(self,v):
        if v.vt==9:
            obj=Dispatch(self,v.ptr)
            v.vt=0  # Transfer VariantClear ownership to the STA.
            return obj
        if v.vt==0x200c:
            if self.dims(v.ptr)!=2:raise ExcelError('无法核对工作表。')
            sizes=[]
            for dim in (1,2):
                lo,hi=I(),I()
                ok(self.lb(v.ptr,dim,C.byref(lo)))
                ok(self.ub(v.ptr,dim,C.byref(hi)))
                sizes.append(hi.value-lo.value+1)
            rows,cols=sizes
            if cols!=2 or not 1<=rows<=4096:raise ExcelError('单元格范围异常。')
            data=P()
            ok(self.access(v.ptr,C.byref(data)))
            try:
                array=C.cast(data,C.POINTER(Variant))
                return [(scalar(array[i]),scalar(array[i+rows])) for i in range(rows)]
            finally:self.unlock(v.ptr)
        return scalar(v)

    def instances(self):
        # Excel SDI exposes multiple XLMAIN windows, sometimes for a single workbook.
        user=self.user
        enumtype=CALL(I,P,P)
        getclass=bind(user,'GetClassNameW',I,P,C.c_wchar_p,I)
        pidof=bind(user,'GetWindowThreadProcessId',U,P,P)
        def windows(parent,cls):
            found=[]
            def visit(hwnd,_):
                buf=C.create_unicode_buffer(100)
                getclass(hwnd,buf,len(buf))
                if buf.value==cls:found.append(hwnd)
                return 1
            if parent is None:
                if not bind(user,'EnumWindows',I,enumtype,P)(enumtype(visit),0):
                    raise ExcelError('无法检查 Excel 窗口。')
            else:bind(user,'EnumChildWindows',I,P,enumtype,P)(parent,enumtype(visit),0)
            return found
        seen=set()
        for window in windows(None,'XLMAIN'):
            pid=U()
            pidof(window,C.byref(pid))
            if not pid.value:raise ExcelError('无法确认 Excel 窗口。')
            if pid.value in seen:continue
            children=windows(window,'EXCEL7')
            if not children:continue
            ptr=P()
            ok(self.native(children[0],0xfffffff0,C.byref(IID),C.byref(ptr)))
            app=Dispatch(self,ptr.value).get('Application')
            seen.add(pid.value)
            yield app
        # A second source for workbooks without visible child windows.
        unk=P()
        hr=self.active(C.byref(CLSID),None,C.byref(unk))
        if hr==-2147221021:return  # MK_E_UNAVAILABLE
        ok(hr)
        self.refs.append(unk.value)
        ptr=P()
        ok(call(unk.value,0,I,P,P,P)(unk,C.byref(IID),C.byref(ptr)))
        app=Dispatch(self,ptr.value)
        pid=U()
        pidof(app.get('Hwnd'),C.byref(pid))
        if pid.value not in seen:yield app

    def ensure_free(self,path):
        # A workbook held for writing by another instance cannot be safely opened.
        kernel=C.WinDLL('kernel32.dll')
        open_file=bind(kernel,'CreateFileW',P,C.c_wchar_p,U,U,P,U,U,P)
        handle=open_file(str(path),0x80000000,1,None,3,0,None)
        if handle in (None,P(-1).value):
            raise ExcelError('文件正被占用或无法安全打开。请先在 Excel 中激活该工作簿。')
        bind(kernel,'CloseHandle',I,P)(handle)

    def new(self):
        ptr=P()
        ok(bind(self.ole,'CoCreateInstance',I,P,P,U,P,P)(C.byref(CLSID),None,4,C.byref(IID),C.byref(ptr)))
        app=Dispatch(self,ptr.value)
        if app.get('Workbooks').get('Count') or app.get('Visible'):
            raise ExcelError('未获得独立的 Excel 打开环境。请先手动打开原表。')
        return app

    def focus(self,app):
        user=self.user
        h=app.get('Hwnd')
        if bind(user,'IsIconic',I,P)(h):bind(user,'ShowWindow',I,P,I)(h,9)
        return bool(bind(user,'SetForegroundWindow',I,P)(h))


def scalar(v):
    if v.vt in (0,1):return ''
    if v.vt==8:return C.wstring_at(v.ptr) if v.ptr else ''
    if v.vt==11:return bool(v.flag)
    if v.vt==3:return v.i
    if v.vt==2:return v.flag
    if v.vt==5:return int(v.dbl) if v.dbl.is_integer() else v.dbl
    return None  # Error variants must not match an empty cell.


@contextmanager
def desktop():
    office=Office()
    ok(bind(office.ole,'CoInitializeEx',I,P,U)(None,2))
    try:yield office
    finally:
        for ptr in reversed(office.refs):call(ptr,2,U,P)(ptr)
        bind(office.ole,'CoUninitialize',None)()


def normalized(path):
    return os.path.normcase(os.path.normpath(str(path)))


def workbook(office,path,before_open=None):
    name=path.name.casefold()
    matches=[]
    conflict=False
    visible=[]
    for app in office.instances():
        if not app.get('Ready'):raise ExcelError('Excel 正忙，请先结束编辑或对话框。')
        if app.get('ProtectedViewWindows').get('Count'):
            raise ExcelError('存在受保护视图，请在 Excel 核实目标文件后再试。')
        if app.get('Visible'):visible.append(app)
        books=app.get('Workbooks')
        for n in range(1,books.get('Count')+1):
            book=books.get('Item',n)
            if str(book.get('Name')).casefold()!=name:continue
            if normalized(book.get('FullName'))==normalized(path):
                matches.append((app,book))
            else:conflict=True
    if len(matches)==1:return matches[0][0],matches[0][1],True
    if matches or conflict:
        raise ExcelError('多个实例或同名文件，未打开副本。请核对 Excel 中的完整路径。')
    if path.with_name('~$'+path.name).exists():
        raise ExcelError('检测到文件锁，未能确认对应窗口。请先激活原工作簿。')
    office.ensure_free(path)
    if len(visible)>1:
        raise ExcelError('存在多个 Excel 实例，请先在希望使用的窗口打开原工作簿。')
    if before_open:before_open()
    app=visible[0] if visible else office.new()
    if app.get('CutCopyMode') or not app.get('Ready'):
        raise ExcelError('请先完成 Excel 当前操作。')
    old=app.get('AutomationSecurity')
    events=app.get('EnableEvents')
    try:
        if events:app.put('EnableEvents',False)
        try:
            app.put('AutomationSecurity',3)
            book=app.get('Workbooks').method('Open',str(path),0,False)
        finally:
            app.put('AutomationSecurity',old)
    finally:
        if events:app.put('EnableEvents',True)
    if normalized(book.get('FullName'))!=normalized(path):
        raise ExcelError('Excel 返回的工作簿不匹配。')
    if not visible:
        app.put('Visible',True)
        app.put('UserControl',True)
    return app,book,False


def reveal(office,path,target,resolve,before_open=None):
    app,book,reused=workbook(office,path,before_open)
    if not app.get('Visible') or not app.get('Ready'):
        raise ExcelError('目标窗口不可见或正在编辑，未更改工作簿。')
    page=book.get('Worksheets').get('Item',target.sheet)
    if page.get('Name')!=target.sheet or page.get('Visible')!=-1:
        raise ExcelError('工作表已隐藏或改名。')
    def read(start,end):
        pair=target.columns
        return page.get('Range',f'{pair[0]}{start}:{pair[1]}{end}').get('Value2')
    row,warning=resolve(target,read,lambda: min(1048576,page.get('UsedRange').get('Rows').get('Count')+
                                             page.get('UsedRange').get('Row')-1))
    cell=page.get('Range',target.col+str(row))
    if cell.get('EntireRow').get('Hidden') or cell.get('EntireColumn').get('Hidden'):
        raise ExcelError('目标行或列已隐藏或被筛选，未改变筛选条件。')
    if normalized(book.get('FullName'))!=normalized(path) or not app.get('Ready'):
        raise ExcelError('工作簿状态发生变化。')
    # A reference to a Range is passed directly. Never interpret sheet text as a
    # macro, formula, URL, command or unqualified address. Never send keystrokes.
    if app.get('CutCopyMode'):
        raise ExcelError('Excel 正在剪切或复制，请先完成当前操作。')
    events=app.get('EnableEvents')
    try:
        if events:app.put('EnableEvents',False)
        book.method('Activate')
        app.method('Goto',cell,True)
    finally:
        if events:app.put('EnableEvents',True)
    active=app.get('ActiveCell')
    if (active.get('Row')!=row or active.get('Column')!=ord(target.col)-64
        or active.get('Parent').get('Name')!=target.sheet
        or normalized(app.get('ActiveWorkbook').get('FullName'))!=normalized(path)):
        raise ExcelError('Excel 未选中目标位置，请检查合并、保护或编辑状态。')
    if book.get('ReadOnly'):warning+=' 工作簿为只读。'
    if not office.focus(app):warning+=' Windows 未切换前台，请切回 Excel 查看。'
    return dict(reused=reused,coordinate=target.col+str(row),warning=warning)
