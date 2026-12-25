"""Paired synchronous dispatch checks on exactly the same generated workbook."""
from benchmark_081 import benchmark,build,TemporaryDirectory,Path,js
if __name__=='__main__':
    for n in (661,5000):
        with TemporaryDirectory() as folder:
            source=Path(folder)/'cases.xlsx'
            targets=build(source,n-3)
            fixture=source.read_bytes(),targets
        a,b=[benchmark(n,'codeagent',fixture=fixture,parallel=p) for p in (None,20)]
        for key in ('source_sha256','all_unit_hash','pair_hash','audit_hash','scheduled_goals'):
            assert a[key]==b[key],key
        print(js(dict(default=a,explicit_20=b)),flush=True)
