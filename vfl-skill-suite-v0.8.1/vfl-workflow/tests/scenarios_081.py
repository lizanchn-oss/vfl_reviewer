"""Rehearse recovery and pacing with artificial timestamps and simulated replies."""
from pathlib import Path
import time,os,json
from unittest.mock import patch
from test_native_080 import Queue,h,submit,check_request,write_json
from test_memory_066 import sensor
from vfl_memory import decide


def scenario():
    c=Queue('test_rate_cut_and_recover')
    c.setUp()
    try:
        t=time.time_ns()-4000*10**9
        with patch.object(time,'time_ns',return_value=t):
            r=c.start(661,'--worker-check','--packets',1)
        submit(r)
        for path in r['tasks']:
            manifest=h.read(path)
            f=manifest['files'][0]
            marker=Path(manifest['started'])
            marker.write_text('START')
            os.utime(marker,ns=(t+10**9,t+10**9))
            for item in f['checkpoints']:
                at=t+10**9*(1+18*len(h.read(f['request'])['units']))
                os.utime(item['reply'],ns=(at,at))
        next_wave=c.step(13000,'--returned',r['wave'])
        assert next_wave['group_limit']==50,next_wave['group_limit']
        submit(next_wave)
        a,b,d=h.assignments(next_wave)[:3]
        assert check_request(Path(a['request']))['valid']
        Path(a['checkpoints'][0]['reply']).unlink()
        key=b['checkpoints'][0]
        write_json(key['reply'],dict(batch=key['batch'],done=[[1,key['last']]],issues=[[2,'T','S','why',['imaginary']]]))
        if len(d['checkpoints'])<2:d=next(f for f in h.assignments(next_wave)[2:] if len(f['checkpoints'])>=2)
        path=Path(d['checkpoints'][0]['reply'])
        raw=path.read_bytes()
        path.unlink()
        req=c.step(14000,'--returned',next_wave['wave'],'--resume-missing')
        assert req['action']=='resume_missing'
        path.write_bytes(raw)
        end=c.finish(c.step(14000,*req['return_again']))
        perf=end['native']['performance']
        assert perf['recovery']['retry_units']==1
        assert sum(perf['pacing']['rescued'].values())==2
        mem=[]
        for percent in [80,85,90,92.6]:
            free=int(32768*(100-percent)/100)
            m=sensor(free)
            m.update(total_mib=32768,effective_total_mib=32768)
            mem.append(dict(used_pct=percent,slots_at_cap_10={s:decide(m,10,slot=s)['limit'] for s in (512,256,128)}))
        return dict(simulated=True,synthetic_rows=661,first_group_cap=r['group_limit'],
                    injected_seconds_per_unit=18,second_group_cap=next_wave['group_limit'],
                    coverage=end['coverage'],pacing=perf['pacing'],retry_units=perf['recovery']['retry_units'],
                    memory_sensitivity=mem,all_scheduled_reviewed=end['all_scheduled_reviewed'])
    finally:c.doCleanups()

if __name__=='__main__':
    print(json.dumps(scenario(),indent=2))
