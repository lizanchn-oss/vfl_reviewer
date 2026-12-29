if __name__=="__main__":
    import json,os,sys
    from pathlib import Path
    root=Path(sys.argv[1]).resolve()
    sys.path.insert(0,str(root/'VFL-Excel.pyz'))
    from vfl_navigate import Server,Session,adapt,index,ExcelError,bind_source
    class Mock(Session):
     def move(self,ref):
      if ref[1]=='G8':raise ExcelError('演示无法定位')
      print(ref,flush=True)
      return dict(coordinate=ref[1],warning='',reused=ref[1]!='G4')
    report=root/'review.json'
    model=adapt(json.loads(report.read_text()))
    with Server(model,Mock(bind_source(report,model['original']['source']),index(model)),idle=250) as s:
     (Path(os.environ['T'])/'url').write_text('http://'+s.host+s.route)
     print('TEST service started',flush=True)
     s.run()
