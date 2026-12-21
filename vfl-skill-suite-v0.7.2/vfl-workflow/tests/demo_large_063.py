"""Produce the editable public test input and local reports. No production model."""
from pathlib import Path
import json
import sys
from benchmark_recall_063 import experiment

if __name__=='__main__':
    dest=Path(sys.argv[1]).resolve()
    dest.mkdir(parents=True,exist_ok=True)
    result=experiment(dest/'RECALL-5000.xlsx',4997,9,15,dest/'recall-5000-report')
    assert result['conflict']['now']==result['duplicate']['now']==124
    print(json.dumps(result))
