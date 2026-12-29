"""Synthetic rejection burst followed by successful worker returns, using a virtual clock."""
import json,time
from unittest.mock import patch
from test_native_080 import Queue,submit,throttle

def run():
    c=Queue('test_rate_cut_and_recover')
    c.setUp()
    steps=[]
    def log(r):
        steps.append(dict(action=r['action'],sent=len(r.get('tasks',[])),rate=r.get('rate')))
    try:
        r=c.start(661)
        log(r)
        hold=c.step(12000,'--limited',*r['groups'],'--retry-after',70)
        log(hold)
        assert hold['action']=='rate_hold' and hold['rate']['adaptive_cap']==4
        with patch.object(throttle.time,'time_ns',return_value=time.time_ns()+71*10**9):
            r=c.step(12000)
            for i in range(40):
                log(r)
                if r['action']=='finished':break
                assert r['action']=='delegate'
                submit(r)
                r=c.step(12000,'--returned',r['wave'])
        assert r['all_scheduled_reviewed']
        return dict(simulated=True,steps=steps,complete=r['all_scheduled_reviewed'],
                    limits=r['native']['performance']['throttle'])
    finally:
        c.doCleanups()

if __name__=='__main__':
    print(json.dumps(run(),indent=2))
