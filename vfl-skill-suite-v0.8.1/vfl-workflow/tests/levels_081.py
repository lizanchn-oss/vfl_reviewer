"""Same workbook for all three levels. Plant known pairs and exercise report filtering."""
from benchmark_081 import benchmark,build,TemporaryDirectory,Path,js,sys
if __name__=='__main__':
    for n in (300,661,5000):
        with TemporaryDirectory() as folder:
            source=Path(folder)/'fixed.xlsx'
            targets=build(source,n-3)
            fixture=source.read_bytes(),targets
        results={}
        for mode in ('light','medium','deep'):
            folder=None
            if len(sys.argv)>1 and n==661:
                folder=Path(sys.argv[1]).resolve()/mode
                folder.mkdir(parents=True,exist_ok=True)
            x=benchmark(n,'codeagent',fixture=fixture,level=mode,example=folder)
            results[mode]=x
            assert all(x['coverage'][k]['reviewed']==x['coverage'][k]['total'] for k in ('local','pair'))
            assert x['coverage']['pair']['total']+x['scope']['excluded_pairs']==x['scope']['full_pairs']
        for key in ('base_hash','source_sha256'):
            assert len({x[key] for x in results.values()})==1
        assert len({x['scope']['full_pairs_hash'] for x in results.values()})==1
        assert len({x['coverage']['local']['total'] for x in results.values()})==1
        print(js(results),flush=True)
