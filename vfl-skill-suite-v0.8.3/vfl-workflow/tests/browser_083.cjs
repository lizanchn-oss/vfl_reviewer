// Use a local demo server with a fake Excel only. Expects testserver_083.py.
const {chromium}=require(process.env.PLAYWRIGHT||'playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
(async()=>{
 const url=fs.readFileSync(process.argv[2],'utf8');
 assert(url.startsWith('http://127.0.0.1:'));
 const b=await chromium.launch({headless:true,executablePath:process.env.CHROME||undefined,
   args:['--disable-background-networking','--disable-component-update','--disable-sync']});
 try{
   const p=await b.newPage({viewport:{width:1420,height:920}});
   const errors=[];p.on('pageerror',e=>errors.push(e.message));p.on('console',msg=>{if(msg.type()==='error')console.log(msg.text().slice(0,160))});
   p.setDefaultTimeout(4500);
   await p.route('**/*',route=>route.request().url().startsWith(url)?route.continue():route.abort());
   const l=s=>p.locator(s);
   await p.goto(url);
   assert(await l('#excel-name').isVisible());
   await l('.d-evidence button.live:visible').first().click();
   await p.waitForFunction(()=>document.querySelector('#excel-status').textContent.includes('已打开 Excel'));
   await l('.d-evidence button.live:visible').nth(1).click();
   await p.waitForFunction(()=>document.querySelector('#excel-status').textContent.includes('已复用 Excel')&&document.querySelector('#excel-status').textContent.includes('G39'));
   if(process.argv[3])await p.screenshot({path:process.argv[3]});
   await p.getByText('网页对照',{exact:true}).first().click();
   assert.equal(await l('.focus-cell').getAttribute('data-coordinate'),'G4');
   await p.keyboard.press('Escape');
   await l('.d-item').nth(1).click();
   await l('.d-evidence button.live:visible').first().click();
   await l('#excel-status .nav-alt').click();
   assert.equal(await l('.focus-cell').getAttribute('data-coordinate'),'G8');
   await p.keyboard.press('Escape');
   await l('#excel-stop').click();
   await p.waitForFunction(()=>document.querySelector('#excel-name').textContent.includes('已断开'));
   await l('.d-evidence .d-ref').first().click();
   assert.equal(await l('.focus-cell').getAttribute('data-coordinate'),'G8');
   assert.deepEqual(errors,[]);
   console.log('PASS packaged launcher and real browser on loopback, simulated Excel. G4 open, G39 reuse, snapshot, G8 refusal, stop and offline fallback.');
 }finally{await b.close()}
})();
