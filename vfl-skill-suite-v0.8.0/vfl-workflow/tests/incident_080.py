"""Run adversarial receipt and recovery cases against two isolated distributions."""
import json,sqlite3,sys,subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile


def run(path,modern):
    sys.path.insert(0,str(path))
    from vfl_data import js
    import vfl_execution as execution
    import vfl_queue as q
    import vfl_receipts as receipts
    from vfl_focus import subset
    units=[['P%d'%i,'R%d'%(2*i),'R%d'%(2*i+1)] for i in range(33)]
    view=dict(kind='pair',records=[['R%d'%i,None,'testpoint','F%d'%i,'text %d'%i] for i in range(66)],units=units)
    piece=(receipts.segment if modern else subset)(view,units[:32])
    check=receipts.admit if modern else receipts.inspect_bytes
    def attempt(**reply):
        answer,errors,_=check(piece,'k',js(dict(batch='k',**reply)).encode())
        valid=len(answer['ok'])+len({i['unit'] for i in answer['issues']}) if answer else 0
        return dict(valid=valid,unaccepted=32-valid,codes=sorted({e['code'] for e in errors}))
    cases=dict(bad_group=attempt(marks='!!'+'.'*30,issues=[[[1,2],'T','S','x']]),
            packet_ref=attempt(marks='!'+'.'*31,issues=[[1,'T','S','x',['R64']]]),
            fake_ref=attempt(marks='!'+'.'*31,issues=[[1,'T','S','x',['R999']]]))
    if modern:
        cases.update(partial=attempt(done=[[1,18]],issues=[]),
                     individual=attempt(done=[[1,32]],issues=[[1,'T','S','x'],[2,'T','S','x']]))
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    db.executescript(q.SCHEMA+'''CREATE TABLE batches(id TEXT PRIMARY KEY,kind TEXT,state TEXT,answer TEXT,payload TEXT);
            CREATE TABLE acp_samples(batch TEXT);''')
    for i in range(27):
        k='b%02d'%i
        db.execute('INSERT INTO batches VALUES(?,?,?,?,?)',(k,'pair' if i>=4 else 'local','pending' if i>=14 else 'done','{"issues":[]}','{}'))
        db.execute('INSERT INTO audit_rank VALUES(?,?)',(k,k))
        if i>=14:db.execute("INSERT INTO work(batch,phase,state) VALUES(?,'review','isolated')",(k,))
    sequence=[]
    with patch.object(execution,'schedule',lambda *args:None):
        for n in range(14,28):
            if n>14:
                k='b%02d'%(n-1)
                db.execute("UPDATE batches SET state='done' WHERE id=?",(k,))
                db.execute("UPDATE work SET state='done' WHERE batch=?",(k,))
            execution.select_audit(db)
            sequence.append(dict(initial_done=n,audits=db.execute("SELECT count(*) FROM acp_samples").fetchone()[0],
                    methods=dict(db.execute('SELECT method,count(*) FROM audit_selection GROUP BY method'))))
    db.close()
    return dict(cases=cases,audits=sequence)


def compare(prior):
    with TemporaryDirectory() as tmp:
        with ZipFile(prior) as z:z.extractall(tmp)
        def test(path,mode):
            return json.loads(subprocess.check_output([sys.executable,'-B','-S',__file__,str(path/'vfl-workflow/scripts'),mode]))
        old=test(Path(tmp),'old')
        new=test(Path(__file__).resolve().parents[2],'new')
        assert old['cases']['bad_group']['valid']==0 and new['cases']['bad_group']['valid']==30
        assert old['cases']['packet_ref']['valid']==31 and new['cases']['packet_ref']['valid']==32
        assert new['cases']['fake_ref']['valid']==31 and new['cases']['partial']['valid']==18
        assert old['audits'][-1]['audits']==15 and new['audits'][-1]['audits']==3
        return dict(simulated=True,fixture='27 logical batches, 4 local + 23 pair, 13 isolated then recovered, no differences',
                    previous=old,current=new)


if __name__=='__main__':
    if len(sys.argv)>2:print(json.dumps(run(Path(sys.argv[1]),sys.argv[2]=='new')))
    else:print(json.dumps(compare(sys.argv[1]),indent=2))
