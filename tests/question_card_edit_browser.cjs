/* The question card in the EDIT form, in real Chromium (review of #786): showing words instead of the server's internal value must not change what is sent.
   An unchanged form sends nothing (also when a colour came from a default: its value is a token), a font-only edit sends the font only, and what the
   customer wrote ("shoes") is shown and kept exactly as written. The colours question is the REAL payload of discovery.py. */
const {chromium}=require('playwright');
const fs=require('fs');
const assert=require('node:assert/strict');
const path=require('path');
const {execFileSync}=require('child_process');
const REAL_COLOUR=JSON.parse(execFileSync('python3',['-c',"import json;from omni_prod import discovery as d;print(json.dumps(d.BY_ID['color'].to_dict('he'),ensure_ascii=False))"],{cwd:path.join(__dirname,'..'),encoding:'utf8'}));
(async()=>{
 const browser=await chromium.launch({headless:true,...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH,args:['--no-sandbox','--disable-gpu']}:{} )});
 try {
  async function scenario(name, colourValue, act) {
   const page=await browser.newPage({viewport:{width:1440,height:844}});
   const fixture=JSON.parse(fs.readFileSync(path.join(__dirname,'customer_flow_fixture.json'),'utf8'));
   fixture.answered=fixture.answered.filter(a=>a.id!=='color').concat([{...REAL_COLOUR,value:colourValue,source:'default'}]);
   const calls=[];
   await page.route('**/*',async route=>{
    const u=new URL(route.request().url());
    if(u.pathname==='/api/v28/me')return route.fulfill({status:401,contentType:'application/json',body:'{}'});
    if(u.pathname.includes('/conversation')){calls.push(route.request().postDataJSON());return route.fulfill({contentType:'application/json',body:JSON.stringify({messages:[],discovery:fixture,turn:{actions:[]}})});}
    if(u.pathname.includes('/build-contracts'))return route.fulfill({contentType:'application/json',body:JSON.stringify({can_build:true,brief_revision:1,capabilities:[]})});
    if(u.pathname==='/fixture')return route.fulfill({contentType:'text/html',body:fs.readFileSync(process.env.BASELINE_HTML||path.join(__dirname,'../omni_prod/assets/index.html'),'utf8')});
    if(u.pathname.startsWith('/assets/'))return route.fulfill({path:path.join(__dirname,'../omni_prod',u.pathname)});
    return route.fulfill({status:404,body:''});
   });
   await page.addInitScript(()=>{
     const f=window.fetch.bind(window);
     window.fetch=(input,init)=>{const p=f(input,init);
       if(String(input).endsWith('/api/v28/me'))window.__meHandled=p.then(r=>{const t=r.text.bind(r);
         r.text=()=>{const body=t();window.__meHandled=body.then(()=>new Promise(res=>setTimeout(res,0)),()=>{});return body;};
         return r;},()=>{});
       return p;};
   });
   await page.goto('http://fixture.test/fixture');
   await page.waitForFunction(()=>window.__meHandled!==undefined);
   await page.evaluate(async()=>{let m;do{m=window.__meHandled;await m;}while(m!==window.__meHandled);});
   await page.evaluate(d=>{S.projectId='p';S.lang='he';S.disc=d;S.chat={messages:[]};S.tab='req';
     S.signedIn=true;S.me={email:'fixture@example.test'};showView();renderDiscovery();renderTabs();openTab('req');},fixture);
   await page.locator('#discoveryPanel button').filter({hasText:'שינוי'}).first().click();
   await act(page,calls);
   await page.close();console.log('PASS '+name);
  }
  const posted=calls=>calls.map(c=>JSON.stringify(c));
  await scenario('an unchanged form sends nothing, a colour that came from a default included',  'category', async(page,calls)=>{
   const box=page.locator('#discoveryPanel textarea[name=q_color]');
   assert.equal(await box.inputValue(),'לפי סוג העסק','the box shows the words, not the internal value');
   assert.ok(!/category/.test(await page.locator('#discoveryPanel fieldset[data-q=color]').innerText()),'the word category is shown nowhere');
   await page.locator('#updateBriefBtn').click();await page.waitForTimeout(300);
   assert.deepEqual(posted(calls),[],'nothing was changed, so nothing is sent');
  });
  await scenario('a font-only edit sends the font and nothing else', 'category', async(page,calls)=>{
   await page.locator('#discoveryPanel details.fontPicker summary').click();
   await page.locator('#discoveryPanel input[name=q_font][value=rubik]').check();
   await page.locator('#updateBriefBtn').click();await page.waitForTimeout(300);
   assert.equal(calls.length,1,'one request');
   const sent=JSON.stringify(calls[0]);
   assert.ok(sent.includes('rubik'),'the font is sent: '+sent);
   assert.ok(!/color|category/.test(sent),'the colour is not sent: '+sent);
  });
  await scenario('what the customer wrote is shown and kept as written', 'shoes', async(page,calls)=>{
   assert.equal(await page.locator('#discoveryPanel textarea[name=q_color]').inputValue(),'shoes');
   await page.locator('#updateBriefBtn').click();await page.waitForTimeout(300);
   assert.deepEqual(posted(calls),[],'an unchanged answer is not sent again');
  });
  await scenario('a colour typed over the words is sent as typed', 'category', async(page,calls)=>{
   await page.locator('#discoveryPanel textarea[name=q_color]').fill('ורוד עדין ושמנת');
   await page.locator('#updateBriefBtn').click();await page.waitForTimeout(300);
   assert.equal(calls.length,1);
   assert.ok(JSON.stringify(calls[0]).includes('ורוד עדין ושמנת'),JSON.stringify(calls[0]));
  });
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
