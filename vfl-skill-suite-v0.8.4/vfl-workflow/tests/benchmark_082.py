"""Simulated parallel handoffs. Returns groups by ID. Does not measure model time."""
from benchmark_081 import benchmark,build,Path,sys,js,TemporaryDirectory
if __name__=='__main__':
    baseline=Path(sys.argv[1]).resolve()
    dest=Path(sys.argv[2]).resolve()
    for n,levels in [(300,['light']),(661,['light','medium','deep']),(5000,['light'])]:
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'fixed.xlsx'
            goals=build(path,n-3)
            fixture=path.read_bytes(),goals
        for mode in levels:
            def run(old):
                demo=dest/mode if n==661 and not old else None
                if demo:demo.mkdir(parents=True,exist_ok=True)
                return benchmark(n,'opencode',demo,baseline if old else None,fixture=fixture,
                                 level=mode,delivery='async',compare081=True)
            a,b=run(True),run(False)
            checks=['source_sha256','base_hash','pair_hash','all_unit_hash','audit_hash','findings','planned_conflicts']
            assert all(a[k]==b[k] for k in checks)
            print(js(dict(current=b,previous=a)),flush=True)
