// Optional offline smoke test. Set CHROME and PLAYWRIGHT to the installed browser and package.
const {chromium}=require(process.env.PLAYWRIGHT||'playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME||undefined,args:['--disable-background-networking','--disable-component-update','--disable-sync']});
 try{
 const p=await browser.newPage({viewport:{width:1380,height:890},offline:true});
 p.setDefaultTimeout(5000);
 const errors=[];p.on('pageerror',e=>errors.push(e.message));
 const out=process.argv[2];
 const go=async html=>p.goto(pathToFileURL(path.resolve(out,html)).href);
 const l=s=>p.locator(s);
 await go('demo/guide/review.html');
 assert.equal(await l('#desk.active').count(),1);
 assert.equal(await l('.d-type').count(),4);
 assert.equal(await l('.d-item').count(),5);
 assert.deepEqual(await l('.d-text mark').allTextContents(),['允许','0x01','禁止','0x00']);
 assert.equal(await l('#d-xlsx').count(),1);
 if(process.argv[3])await p.screenshot({path:process.argv[3]});
 await l('.d-evidence .d-ref').first().click();
 assert.equal(await l('.focus-cell').getAttribute('data-coordinate'),'G4');
 assert.equal(await l('.d-related[data-coordinate="G39"]').count(),1);
 await l('#d-other button').nth(1).click();
 assert.equal(await l('.focus-cell').getAttribute('data-coordinate'),'G39');
 await p.keyboard.press('Escape');
 await l('#desk.active').waitFor();
 assert.equal(await l('.d-evidence').count(),2);
 await l('.d-evidence details summary').first().click();
 assert((await l('.d-evidence details').first().innerText()).includes('E3'));
 await p.keyboard.press('Tab');
 await p.keyboard.press('ArrowRight');
 assert.equal(await l('.d-evidence').count(),1);
 await l('#d-query').fill('G39');
 assert.equal(await l('.d-item').count(),1);
 await l('textarea').fill('核对权限');
 await l('.d-note button').first().click();
 await l('#d-state').selectOption('done');
 assert.equal(await l('.d-item').count(),1);
 await p.reload();
 assert.equal(await l('textarea').inputValue(),'核对权限');
 assert((await l('#d-progress').innerText()).includes('1 / 5'));
 await l('.d-type').filter({hasText:'父子不一致'}).click();
 assert.equal(await l('.d-item').count(),1);
 assert((await l('#d-detail').innerText()).includes('!E3'));
 const d=p.waitForEvent('download');await l('#d-export').click();assert.equal((await d).suggestedFilename(),'VFL-核对记录.json');
 await p.setViewportSize({width:390,height:850});
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
 console.log('PASS offline Chrome, categories, literal highlights, G4/G39, source switch, Esc, parent E3, search, keys, note, done, reload, JSON export, mobile width.');
 await p.setViewportSize({width:1290,height:860});
 for(const mode of ['light','medium','deep']){
    await go('demo/levels/'+mode+'/native-report/review.html');
    assert.equal(await l('#desk.active').count(),1);
    assert(await l('.d-item').count()>=16);
    await l('.d-item').last().click();
    await l('.d-evidence .d-ref').first().click();
    assert.equal(await l('.focus-cell').count(),1);
    await l('#back-desk').click();
    await l('button[data-view="overview"]').click();
    assert((await l('#overview-notice').innerText()).includes('完整候选'));
    await l('button[data-view="audit"]').click();
    await l('#audit-sections summary').first().click();
    await l('#audit-sections pre').first().waitFor();
    console.log('PASS 661 rows',mode);
 }
 assert.deepEqual(errors,[]);
 }finally{await browser.close()}
})();
