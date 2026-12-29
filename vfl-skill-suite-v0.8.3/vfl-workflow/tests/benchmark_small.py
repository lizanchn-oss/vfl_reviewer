"""Synthetic small-path benchmark: byte/CPU measurements, never model-quality claims."""
import argparse
import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from test_large_vfl import workbook
from vfl_small import start, confirm_draft, build, finish

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--rows',nargs='+',type=int,default=[240,497]);p.add_argument('--out',required=True);a=p.parse_args();results=[]
    with tempfile.TemporaryDirectory() as tmp:
        for n in a.rows:
            root=Path(tmp)/str(n);root.mkdir();src=root/'input.xlsx';run=root/'run';workbook(src,n)
            start(src,run)
            result=build(run,confirm_draft(run,'Synthetic B–G core fixture headers verified'))
            if result['route']!='whole':results.append(result);continue
            answer=json.loads((run/'answer.json').read_text());answer.update(status='complete',reviewed_all=True,scope_notes='Synthetic protocol fixture, not actual review',conclusion='No semantic inference executed',limitations=['Synthetic receipt: no model review'])
            answer['checks']={k:'done' for k in answer['checks']};answer['global_check']='done';(run/'answer.json').write_text(json.dumps(answer))
            finish(run,run/'answer.json')
            results.append({'testpoints':n,'metrics':json.loads((run/'small.metrics.json').read_text()),'timing':json.loads((run/'small.timing.json').read_text())})
    Path(a.out).write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8');print(a.out)
if __name__=='__main__':main()
