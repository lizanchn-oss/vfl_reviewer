"""Known-answer small synthetic retrieval evaluation, not model correctness measurement."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from test_global_index import golden
from vfl_index import discover

def evaluate():
 records,positive,controls,aliases=golden();r=discover(records,aliases=aliases);result={}
 for lane in ['A','B','C','D','fusion']:
  pairs={tuple(c['record_keys']) for c in r['candidates'] if lane=='fusion' or lane in c['paths']}
  result[lane]={'known_positive_pairs':len(positive),'recalled':len(pairs&positive),'recall':len(pairs&positive)/len(positive),'candidate_pairs':len(pairs),'non_gold_candidates':len(pairs-positive),'explicit_nonconflict_controls_recalled':sorted(pairs&controls),'missed':sorted(positive-pairs)}
 return {'scope':'14 bilingual synthetic Testpoints; 5 specified positive relations. Non-gold candidates count includes unadjudicated relationships, not a real-project false-positive rate.','positive_pairs':sorted(positive),'nonconflict_or_ambiguous_controls':sorted(controls),'records':records,'aliases':aliases,'metrics':result,'candidate_details':r['candidates'],'limits':r['limits']}
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--out',required=True);a=p.parse_args();Path(a.out).write_text(json.dumps(evaluate(),ensure_ascii=False,indent=2),encoding='utf-8')
