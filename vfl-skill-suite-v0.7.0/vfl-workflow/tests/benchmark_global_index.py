"""Actual old/new offline pipeline comparison; synthetic model receipts, no LLM timing."""
import argparse,json,os,re,resource,subprocess,sys,tempfile,time,tracemalloc
from pathlib import Path

def worker(scripts,rows):
 sys.path.insert(0,str(scripts))
 from openpyxl import Workbook
 from vfl_data import ingest,connect,normalize,import_corpus,get,load_records
 from vfl_review import plan,topics,PROFILE
 from vfl_jobs import claim_task,submit,audit
 from vfl_templates import receipt
 with tempfile.TemporaryDirectory() as td:
  root=Path(td);source=root/'in.xlsx';run=root/'run';w=Workbook();s=w.active;s.title='vmm_planner'
  s.append(['hvp plan memsys','feature','skip','feature','skip','feature','skip'])
  s.append(['plan',None,'Feature description',None,'Subfeature description',None,'Testpoint description'])
  s.append([None,'FL_MAIN','接口功能'])
  for i in range(rows-3):
   obj=f'port_{i//40:04d}'
   text=f'if cfg=0 then {obj} '+('accept' if i%2 else 'reject')+' transaction; 检查返回数据'
   s.append([None,None,None,'FL_'+obj if i%40==0 else None,obj if i%40==0 else None,'TP_'+str(i),text])
  w.save(source);started=time.perf_counter();ingest(source,run)
  with connect(run) as db:
   m={'source_sha256':get(db,'source')['sha256'],'confirmed':True,'basis':'Synthetic source fixture headers and regions checked','regions':[{'sheet':s.title,'start_row':1,'end_row':rows,'columns':{'l1_id':'B','l1_text':'C','l2_id':'D','l2_text':'E','tp_id':'F','tp_text':'G'},'field_columns':{},'row_overrides':{'1':{'kind':'auxiliary','reason':'header'},'2':{'kind':'auxiliary','reason':'header'}}}]}
   import_corpus(db,normalize(db,m));parse_seconds=time.perf_counter()-started
   index_measure=None
   if (scripts/'vfl_index.py').exists():
    from vfl_index import build,discover
    now=time.perf_counter();idx=build(db);elapsed=time.perf_counter()-now
    # Memory is separately measured to avoid presenting tracing overhead as normal runtime.
    tracemalloc.start();discover(load_records(db));_,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    index_measure={'seconds':elapsed,'peak_tracemalloc_bytes':peak,**idx['statistics']}
   now=time.perf_counter();plan(db,PROFILE);plan_seconds=time.perf_counter()-now
   now=time.perf_counter()
   while True:
    e=claim_task(db,run,'synthetic',kind='branch')
    if not e.get('packet'):break
    p=e['packet'];r=receipt(e);r.update(status='complete',reviewed_record_keys=p['record_keys'],conclusion='Synthetic protocol-only result',limitations=['No actual model review'],scope_notes='Generated test fixture',checks={k:'done' for k in p['review_checks']},relation_gaps=[])
    for item,ext in zip(p['records'],r['object_extraction']):
     found=re.search(r'port_\d+',item['text']);ext.update(status='done' if found else 'no_object',reason='Synthetic known source object')
     if found:r['objects'].append({'record_key':item['record_key'],'name':found[0],'quote':found[0]})
    submit(db,run,r)
   receipt_seconds=time.perf_counter()-now;now=time.perf_counter();topics(db);topic_seconds=time.perf_counter()-now
   result={'rows':rows,'testpoints':rows-3,'parse_seconds':parse_seconds,'index':index_measure,'plan_seconds':plan_seconds,'synthetic_receipt_seconds':receipt_seconds,'topic_seconds':topic_seconds,'task_counts':{k:n for k,n in db.execute('SELECT kind,count(*) FROM tasks GROUP BY kind')},'rss_peak_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'topic_group_count':get(db,'topic_index')['group_count'],'oversized_groups':len(get(db,'topic_index')['oversized_groups']),'model_review_executed':False}
   print(json.dumps(result))

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline');p.add_argument('--out');p.add_argument('--rows',nargs='+',type=int,default=[1000,3000,5000]);p.add_argument('--versions',nargs='+',choices=['0.5.4','0.5.5'],default=['0.5.4','0.5.5']);p.add_argument('--worker',action='store_true');p.add_argument('--scripts');a=p.parse_args()
 if a.worker:return worker(Path(a.scripts),a.rows[0])
 current=Path(__file__).resolve().parents[1]/'scripts';results=[]
 for n in a.rows:
  for version,scripts in [('0.5.4',Path(a.baseline)/'vfl-workflow/scripts'),('0.5.5',current)]:
   if version not in a.versions:continue
   r=subprocess.run([sys.executable,__file__,'--worker','--scripts',str(scripts),'--rows',str(n)],capture_output=True,text=True,check=True)
   data=json.loads(r.stdout.strip().splitlines()[-1]);data['version']=version;results.append(data);print(json.dumps({'version':version,'rows':n,'done':True}),flush=True)
 Path(a.out).write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
if __name__=='__main__':main()
