#!/usr/bin/env python3
"""Generate editable result skeletons, never pretend to perform a review."""
import argparse
import json
from pathlib import Path
from vfl_data import write_json


def receipt(task):
    p=task['packet']
    result={'receipt':task['receipt'],'status':'blocked','reviewed_record_keys':[],
            'conclusion':'','limitations':['尚未执行模型评审'],'findings':[],'objects':[],
            'object_extraction':[]}
    if p['kind']=='structure':result.update(reviewed_rows=[],layout_notes=[])
    elif p['kind'] in ('local','branch'):
        result['object_extraction']=[{'record_key':k,'status':'unknown','reason':'尚未提取'} for k in p['record_keys']]
    if p['kind'] in ('whole','branch','topic','supplement'):
        result.update(checks={k:'not_run' for k in ('duplicate','conflict','historical_remnant')},scope_notes='')
        if p['kind']=='whole':result['global_check']='not_run'
        if p['kind']=='supplement':result['relationship_check']='not_run'
        if p['kind']=='branch':result['relation_gaps']=[]
    return result


def report_template():
    return {'schema_version':'vfl-report/0.4','source':None,'sheet_discovery':None,
            'review_summary':{'status':'not_run','scope':None,'limitations':[]},
            'summary':None,'records':[],'review_findings':[],'issues':[],
            'completion_proposals':[],'requirements':[],'requirement_mappings':[],
            'changes':[],'re_review':None}


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='kind',required=True)
    q=sub.add_parser('receipt');q.add_argument('task');q.add_argument('--out',required=True)
    q=sub.add_parser('report');q.add_argument('--out',required=True)
    a=p.parse_args();data=receipt(json.loads(Path(a.task).read_text(encoding='utf-8'))) if a.kind=='receipt' else report_template()
    write_json(a.out,data);print(a.out)
if __name__=='__main__':main()
