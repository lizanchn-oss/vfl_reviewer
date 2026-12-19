"""Generate a synthetic HTML report with a deliberately inconsistent confidence judgement."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from test_acp_062 import install
from render_html import render
from vfl_data import write_json

dest=Path(sys.argv[1]).resolve()
with TemporaryDirectory() as t:
    root=Path(t)
    cmd=install(root)
    shutil.copyfile(dest/'DEMO.xlsx',root/'source.xlsx')
    proc=subprocess.run(cmd+['--limit','0','--transport','acp'],check=True,cwd=root,
                        capture_output=True,env={**os.environ,'ACP_TEST':'demo'})
    info=json.loads(proc.stdout)
    assert info['acp']['differences']==1 and not info['declared_review_complete']
    out=dest/'acp-report'
    shutil.copytree(root/'run/report',out)
    f=out/'review.json'
    data=json.loads(f.read_text(encoding='utf-8').replace(str(root.resolve()),'demo'))
    data['source']['file_name']='DEMO.xlsx · 合成数据与模拟复评分歧 · 未调用模型'
    data['review_summary']['simulation']=True
    write_json(f,data)
    print(render(data,out/'review.html')['validation'])
