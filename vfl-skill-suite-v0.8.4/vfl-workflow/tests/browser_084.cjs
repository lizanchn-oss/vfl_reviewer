// Real Chrome and a real background process. No Excel call is permitted.
const {chromium}=require(process.env.PLAYWRIGHT||'playwright');
const assert=require('node:assert/strict');
const {spawn}=require('child_process');
const path=require('path');
const readline=require('readline');
(async()=>{
 const b=await chromium.launch({headless:true,executablePath:process.env.CHROME||undefined,
   args:['--disable-background-networking','--disable-component-update','--disable-sync']});
 try{
   for(const type of ['installed','portable']){
     const helper=spawn(process.env.PYTHON||'python3',['-I','-S','-B',path.join(__dirname,'browser_parent_084.py'),process.argv[2],type],{stdio:['ignore','pipe','inherit']});
     const status=new Promise(resolve=>helper.on('exit',resolve));
     const lines=readline.createInterface({input:helper.stdout})[Symbol.asyncIterator]();
     const url=(await lines.next()).value;
     assert(url.startsWith('http://127.0.0.1:'));
     const p=await b.newPage({viewport:{width:1420,height:920}});
     const errors=[],requests=[];
     p.on('pageerror',e=>errors.push(e.message));
     p.on('request',r=>requests.push(r.url()));
     p.setDefaultTimeout(5500);
     await p.route('**/*',route=>route.request().url().startsWith(url)?route.continue():route.abort());
     await p.goto(url);
     assert.equal((await lines.next()).value,'loaded');
     assert.equal(await status,0);
     assert(await p.locator('#excel-name').isVisible());
     assert(requests.includes(url+'loaded')&&!requests.includes(url+'goto'));
     assert((await p.evaluate(()=>fetch('./ready').then(r=>r.json()))).loaded);
     if(process.argv[3]&&type==='installed')await p.screenshot({path:process.argv[3]});
     if(type==='portable'){
       await p.context().setOffline(true);
       await p.locator('.d-evidence button.live:visible').first().click();
       await p.waitForSelector('.focus-cell');
       assert.equal(await p.locator('.focus-cell').getAttribute('data-coordinate'),'G4');
       assert.equal(await p.locator('button.live').count(),0);
       await p.context().setOffline(false);
       await p.reload();
     }
     await p.locator('#excel-stop').click();
     await p.waitForFunction(()=>document.querySelector('#excel-name').textContent.includes('已断开'));
     assert.deepEqual(errors,[]);
     console.log('PASS',type,'browser ack, service available after parent exit, no pre-click Excel, stop'+(type==='portable'?', lost connection to snapshot':''));
     await p.close();
   }
 }finally{await b.close()}
})();
