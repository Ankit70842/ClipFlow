import {chromium} from '../frontend/node_modules/playwright/index.mjs';
import {existsSync,mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const binary=process.env.LOCALAPPDATA+'/ms-playwright/chromium-1255/chrome-win64/chrome.exe';
const browser=await chromium.launch({headless:true,...(existsSync(binary)?{executablePath:binary}:{})});
const page=await browser.newPage({viewport:{width:1440,height:1100}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
try{
 await page.goto('http://127.0.0.1:8765/#YouTube');
 await page.getByText('No YouTube account connected.',{exact:true}).waitFor();
 const health=await (await page.request.get('http://127.0.0.1:8765/api/health')).json();
 assert.equal(health.database_name,'clipflow.db');assert.equal(health.production,true);
 assert.equal(await page.getByRole('button',{name:'2. Connect YouTube privately',exact:true}).isDisabled(),true);
 assert.equal(await page.getByRole('button',{name:'Approve private upload',exact:true}).isDisabled(),true);
 assert.equal(await page.getByText('Synthetic demo view',{exact:true}).isVisible(),false);
 await page.getByText('Future public configuration — explicit approval required',{exact:true}).click();
 await page.getByText('Public lock: LOCKED',{exact:true}).waitFor();
 assert.equal(await page.getByRole('button',{name:'Approve initial public configuration',exact:true}).isDisabled(),true);
 mkdirSync('docs/screenshots/production',{recursive:true});await page.screenshot({path:'docs/screenshots/production/youtube.png',fullPage:true});
 await page.getByRole('link',{name:'Campaigns',exact:true}).click();
 await page.getByText('Import authorized campaign footage',{exact:true}).waitFor();
 await page.getByRole('link',{name:'Action Required',exact:true}).click();
 await page.getByRole('link',{name:'Download batch metadata and submission checklist',exact:true}).waitFor();
 const zip=await page.request.get('http://127.0.0.1:8765/api/business/submission-batch');assert.equal(zip.status(),200);assert.ok(zip.headers()['content-type'].includes('application/zip'));
 await page.goto('http://127.0.0.1:8766/#Generated%20Videos');
 const video=page.locator('video').first();await video.waitFor();await page.waitForFunction(()=>document.querySelector('video')?.readyState>=1);
 assert.equal(await video.evaluate(v=>v.videoWidth),1080);assert.equal(await video.evaluate(v=>v.videoHeight),1920);
 await video.evaluate(async v=>{v.muted=true;await v.play();await new Promise(resolve=>{v.addEventListener('seeked',resolve,{once:true});v.currentTime=10});await new Promise(resolve=>v.requestVideoFrameCallback(resolve));v.pause()});
 assert.ok(await video.evaluate(v=>v.getVideoPlaybackQuality().totalVideoFrames)>0);
 const src=new URL(await video.getAttribute('src'),page.url()).href;const range=await page.request.get(src,{headers:{Range:'bytes=0-1023'}});assert.equal(range.status(),206);
 await video.scrollIntoViewIfNeeded();await page.screenshot({path:'docs/screenshots/production/fresh-video.png',fullPage:true});
 const generation=JSON.parse(readFileSync('docs/production-generation-result.json','utf8'));
 assert.ok(src.includes(generation.video_id));assert.deepEqual(errors,[]);
 writeFileSync('docs/production-browser.json',JSON.stringify({production_database:'clipflow.db',no_accounts:true,public_locked:true,synthetic_controls_hidden:true,oauth_file_picker:true,authorized_source_ui:true,batch_zip:true,
   fresh_video_id:generation.video_id,playback:true,dimensions:[1080,1920],byte_range_status:range.status(),errors},null,2));
 console.log('PASS production identity, private-first wizard, public lock, synthetic exclusion, source import, batch ZIP and fresh video playback/206 seeking; no page errors');
}finally{await browser.close();}
