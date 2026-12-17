"""Local memory measurements and native wave limits. Standard library only."""
import ctypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

MIB=1024**2
GIB=1024*MIB
ERRORS=(OSError,ValueError,TypeError,KeyError,IndexError,OverflowError,
        AttributeError,ImportError,subprocess.SubprocessError,ctypes.ArgumentError)


def _windows():
    class Status(ctypes.Structure):
        _fields_=[('length',ctypes.c_uint32),('load',ctypes.c_uint32)]+[
            (k,ctypes.c_uint64) for k in ('total','available','pagefile','pagefree','virtual','vfree','extended')]
    info=Status()
    info.length=ctypes.sizeof(info)
    call=ctypes.WinDLL('kernel32',use_last_error=True).GlobalMemoryStatusEx
    call.argtypes=[ctypes.POINTER(Status)]
    call.restype=ctypes.c_int
    if not call(ctypes.byref(info)):
        raise OSError('GlobalMemoryStatusEx failed')
    return info.total,info.available,'windows_global','normal'


def parse_vm(text,total):
    page=int(re.search(r'page size of\s+(\d+)',text)[1])
    if not 1024<=page<=1048576:
        raise ValueError('invalid page size')
    rows={k:int(n) for k,n in re.findall(r'^([^:\n]+):\s*(\d+)',text,re.M)}
    # Approximate reclaimable pages. Do not count purgeable or speculative twice.
    inactive=min(rows['Pages inactive'],rows.get('File-backed pages',0))
    return total,(rows['Pages free']+inactive)*page


def _mac():
    total=os.sysconf('SC_PHYS_PAGES')*os.sysconf('SC_PAGE_SIZE')
    text=subprocess.check_output(['/usr/bin/vm_stat'],timeout=2,encoding='ascii',
                                 stderr=subprocess.DEVNULL,env={'LC_ALL':'C'})
    total,available=parse_vm(text,total)
    pressure='unknown'
    try:
        libc=ctypes.CDLL(None)
        level=ctypes.c_int()
        size=ctypes.c_size_t(ctypes.sizeof(level))
        if libc.sysctlbyname(b'kern.memorystatus_vm_pressure_level',ctypes.byref(level),
                             ctypes.byref(size),None,0)==0:
            pressure={1:'normal',2:'warning',4:'critical'}.get(level.value,'unknown')
    except ERRORS:
        pass
    return total,available,'mac_vm_estimate',pressure


def parse_meminfo(text):
    data={k:int(n)*1024 for k,n in re.findall(r'^(\w+):\s*([0-9]+)\s+kB\b',text,re.M)}
    if 'MemAvailable' in data:
        return data['MemTotal'],data['MemAvailable'],'linux_memavailable','normal'
    # Older kernels: conservatively use only unused physical pages.
    return data['MemTotal'],data['MemFree'],'linux_free_only','unknown'


def _linux():
    return parse_meminfo(Path('/proc/meminfo').read_text(encoding='ascii'))


def _paths(cgroups,mounts):
    """Match the process's own v1/v2 hierarchy, including bind-mounted roots."""
    for line in cgroups.splitlines():
        parts=line.split(':',2)
        if len(parts)!=3:
            continue
        _,controllers,relative=parts
        if controllers and 'memory' not in controllers.split(','):
            continue
        v2=not controllers
        for line in mounts.splitlines():
            left,sep,right=line.partition(' - ')
            if not sep or len(left.split())<5 or len(right.split())<3:
                continue
            fs,_,opts=right.split()[:3]
            if (fs!='cgroup2' if v2 else (fs!='cgroup' or 'memory' not in opts.split(','))):
                continue
            source,dest=[Path(re.sub(r'\\([0-7]{3})',lambda m:chr(int(m[1],8)),s)) for s in left.split()[3:5]]
            path=Path(relative)
            if path.is_relative_to(source):
                path=path.relative_to(source)
            else:
                path=Path(relative.lstrip('/'))
            if '..' in path.parts:
                path=Path('.')
            here=dest/path
            while True:
                yield here,v2
                if here==dest or here==here.parent:
                    break
                here=here.parent


def container_limit(paths,total,available):
    """Apply finite ancestor ceilings. Remaining quota excludes reclaimable cache."""
    bound,free=total,available
    version=None
    for path,v2 in paths:
        try:
            name='memory.max' if v2 else 'memory.limit_in_bytes'
            ceiling=(path/name).read_text(encoding='ascii').strip()
            if ceiling=='max':
                continue
            cap=int(ceiling)
            if cap<0 or cap>=2**60:
                continue
            used=int((path/('memory.current' if v2 else 'memory.usage_in_bytes')).read_text(encoding='ascii'))
            if used<0:
                continue
            remaining=max(0,cap-used)
            if cap<bound or remaining<free:
                version='v2' if v2 else 'v1'
                bound=min(bound,cap)
                free=min(free,remaining)
        except (OSError,ValueError):
            continue
    return bound,free,version


def _peak():
    try:
        if sys.platform=='win32':
            class Counters(ctypes.Structure):
                _fields_=[('cb',ctypes.c_uint32),('faults',ctypes.c_uint32),
                          ('peak',ctypes.c_size_t),('rest',ctypes.c_size_t*7)]
            c=Counters()
            c.cb=ctypes.sizeof(c)
            proc=ctypes.WinDLL('kernel32').GetCurrentProcess
            proc.restype=ctypes.c_void_p
            read=ctypes.WinDLL('psapi').GetProcessMemoryInfo
            read.argtypes=[ctypes.c_void_p,ctypes.POINTER(Counters),ctypes.c_uint32]
            if read(proc(),ctypes.byref(c),c.cb):
                return round(c.peak/MIB,1)
            return None
        import resource
        n=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(n/(MIB if sys.platform=='darwin' else 1024),1)
    except ERRORS:
        return None


def sample():
    """Raw bytes stay internal. Round down available MiB for scheduling."""
    result=dict(at_ns=time.time_ns(),source='unavailable',pressure='unknown',
                total_mib=None,available_mib=None,used_mib=None,used_pct=None,
                effective_total_mib=None,effective_available_mib=None,cgroup=None,
                python_peak_mib=_peak())
    try:
        reader={'win32':_windows,'darwin':_mac,'linux':_linux}[sys.platform]
        total,available,source,pressure=reader()
        if not (total>=MIB and 0<=available<=total):
            return result
        bound,free,group=total,available,None
        if sys.platform=='linux':
            try:
                paths=_paths(Path('/proc/self/cgroup').read_text(),Path('/proc/self/mountinfo').read_text())
                bound,free,group=container_limit(paths,total,available)
            except ERRORS:
                pass
        result.update(source=source,pressure=pressure,total_mib=total//MIB,available_mib=available//MIB,
                      used_mib=(total-available)//MIB,used_pct=round(100*(total-available)/total,1),
                      effective_total_mib=bound//MIB,effective_available_mib=free//MIB,cgroup=group)
    except ERRORS:
        pass
    return result


def decide(memory,cap,previous=None):
    """Downshift immediately. Leave a 512 MiB margin and recover one level at a time."""
    total=memory.get('effective_total_mib')
    free=memory.get('effective_available_mib')
    pressure=memory.get('pressure')
    if cap not in (1,2,3):
        raise ValueError('invalid parallel cap')
    reserve=max(1024,min(4096,(total or 0)//8))
    bands=(min(1024,reserve//2),reserve+1024,reserve+3072)
    if pressure=='critical':
        raw,reason=0,'critical_pressure'
    elif total is None or free is None or not 0<=free<=total:
        raw,reason=1,'sensor_unavailable'
    else:
        raw=sum(free>=n for n in bands)
        reason=('critical_available','low_available','moderate_available','enough_available')[raw]
        if pressure=='warning' and raw>1:
            raw,reason=1,'pressure_warning'
    limit=min(raw,cap)
    if raw>cap:
        reason='configured_cap'
    if previous is not None and limit>previous and free is not None:
        if free<bands[previous]+min(512,max(0,(total-bands[previous])//4)):
            limit,reason=previous,'recovery_margin'
        else:
            limit,reason=previous+1,'gradual_recovery'
    return dict(cap=cap,limit=limit,previous_limit=previous,reason=reason,
                thresholds_mib=list(bands),memory=memory)


def describe(memory):
    if memory.get('available_mib') is None:
        return '系统内存检测不可用'
    total=memory['total_mib']/1024
    used=memory['used_mib']/1024
    free=memory['available_mib']/1024
    text=f"系统内存估算已用 {used:.1f}/{total:.1f} GiB（{memory['used_pct']}%），可用 {free:.2f} GiB"
    if memory.get('cgroup'):
        text+=f"，容器约束后可用 {memory['effective_available_mib']/1024:.2f} GiB"
    if memory.get('pressure') in ('critical','warning'):
        text+='，系统报告内存压力'
    if memory.get('python_peak_mib') is not None:
        text+=f"，本次 Python 进程峰值 {memory['python_peak_mib']} MiB"
    return text


def explain(decision):
    labels={'critical_pressure':'系统内存压力严重','critical_available':'可用内存不足',
            'low_available':'低内存保护','moderate_available':'可用内存有限',
            'pressure_warning':'系统内存压力告警','configured_cap':'并发上限',
            'sensor_unavailable':'检测不可用，保守单组','recovery_margin':'等待恢复余量',
            'gradual_recovery':'逐级恢复','enough_available':'内存充足'}
    return f"当前并发额度 {decision['limit']}/{decision['cap']} 组（{labels[decision['reason']]}）"


def last(db):
    row=db.execute('SELECT data FROM native_memory ORDER BY id DESC LIMIT 1').fetchone()
    return json.loads(row[0]) if row else None


def log(db,wave,stage,issued,decision):
    row=dict(wave=wave,stage=stage,issued=issued,**decision)
    with db:
        db.execute('INSERT INTO native_memory(data) VALUES(?)',(json.dumps(row,separators=(',',':')),))


def stats(db):
    out=dict(samples=0,minimum_available_mib=None,peak_used_pct=None,max_issued=0,throttled=0,holds=0)
    for data, in db.execute('SELECT data FROM native_memory ORDER BY id'):
        item=json.loads(data)
        out['samples']+=1
        out['max_issued']=max(out['max_issued'],item['issued'])
        out['throttled']+=int(0<item['limit']<item['cap'])
        out['holds']+=int(item['limit']==0)
        for field,key,choose in [('minimum_available_mib','effective_available_mib',min),
                                 ('peak_used_pct','used_pct',max)]:
            value=item['memory'][key]
            if value is not None:
                out[field]=value if out[field] is None else choose(out[field],value)
    return out
