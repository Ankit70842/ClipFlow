import {chromium} from '../frontend/node_modules/playwright/index.mjs';
import {existsSync,mkdirSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const binary=process.env.LOCALAPPDATA+'/ms-playwright/chromium-1255/chrome-win64/chrome.exe';
const browser=await chromium.launch({headless:true,...(existsSync(binary)?{executablePath:binary}:{})});
const page=await browser.newPage({viewport:{width:1440,height:1100}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
try{
 await page.goto('http://127.0.0.1:8765/#Generated%20Videos');
 const video=page.locator('video').first();await video.waitFor();
 await page.waitForFunction(()=>document.querySelector('video')?.readyState>=1);
 assert.equal(await video.evaluate(v=>v.videoWidth),1080);assert.equal(await video.evaluate(v=>v.videoHeight),1920);
 await video.scrollIntoViewIfNeeded();
 await video.evaluate(async v=>{v.muted=true;await v.play();await new Promise(resolve=>{v.addEventListener('seeked',resolve,{once:true});v.currentTime=8;});await new Promise(resolve=>v.requestVideoFrameCallback(resolve));v.pause();});
 assert.ok(await video.evaluate(v=>v.getVideoPlaybackQuality().totalVideoFrames)>0);
 const src=new URL(await video.getAttribute('src'),page.url()).href;const response=await page.request.get(src,{headers:{Range:'bytes=0-1023'}});assert.equal(response.status(),206);
 const data=await page.request.get(src.replace(/\/video$/,'/metadata'));assert.equal(data.status(),200);
 assert.ok((await data.json()).title);
 mkdirSync('docs/screenshots/generation',{recursive:true});await page.screenshot({path:'docs/screenshots/generation/dashboard.png',fullPage:true});
 assert.deepEqual(errors,[]);
 writeFileSync('docs/generation-browser.json',JSON.stringify({playback:true,dimensions:[1080,1920],byte_range_status:response.status(),metadata_download:true,errors},null,2));
 console.log('PASS playback, 1080x1920 dimensions, HTTP 206 seeking, metadata download, no page errors');
}finally{await browser.close();}
