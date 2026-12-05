// browse.mjs — headless Chromium over its debugging port, for screenshots and timing (Node 22, no packages).
//   CHROME=/snap/bin/chromium TMPDIR=~/snap/chromium/common/sw node tools/browse.mjs shots OUT http://127.0.0.1:8000/blog/
//   ... node tools/browse.mjs time http://127.0.0.1:8000/blog/
import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function launch() {
  const dir = mkdtempSync(join(tmpdir(), 'blog-browse-'));
  const child = spawn(process.env.CHROME || 'chromium', ['--headless=new', '--remote-debugging-port=0',
    `--user-data-dir=${dir}`, '--no-first-run', '--hide-scrollbars', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
  const ws = await new Promise((resolve, reject) => {
    let err = '';
    child.stderr.on('data', (d) => { err += d; const m = err.match(/DevTools listening on (\S+)/); if (m) resolve(m[1]); });
    child.on('exit', () => reject(new Error(err)));
  });
  const socket = new WebSocket(ws);
  await new Promise((r) => { socket.onopen = r; });
  let id = 0;
  const waiting = new Map();
  const events = [];
  socket.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.id) { const w = waiting.get(d.id); waiting.delete(d.id); d.error ? w.reject(new Error(d.error.message)) : w.resolve(d.result); }
    else events.push(d);
  };
  const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
    waiting.set(++id, { resolve, reject });
    socket.send(JSON.stringify({ id, method, params, sessionId }));
  });
  return { send, events, close: async () => {
    await send('Browser.close').catch(() => {});
    await new Promise((r) => (child.exitCode === null ? child.on('exit', r) : r()));
    rmSync(dir, { recursive: true, force: true });
  } };
}

async function tab(browser, { width, height, dpr, dark, mobile }) {
  const { targetId } = await browser.send('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await browser.send('Target.attachToTarget', { targetId, flatten: true });
  const send = (m, p) => browser.send(m, p, sessionId);
  await send('Page.enable');
  await send('Network.enable');
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: dpr, mobile });
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: dark ? 'dark' : 'light' }] });
  const run = async (expression) => (await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })).result.value;
  const goto = async (url) => {
    const from = browser.events.length;
    await send('Page.navigate', { url });
    while (!browser.events.slice(from).some((e) => e.sessionId === sessionId && e.method === 'Page.loadEventFired')) await sleep(50);
    return from;
  };
  const shot = async (file) => writeFileSync(file, Buffer.from((await send('Page.captureScreenshot')).data, 'base64'));
  return { send, run, goto, shot, sessionId, close: () => browser.send('Target.closeTarget', { targetId }) };
}

const SIZES = { 393: { width: 393, height: 852, dpr: 3, mobile: true }, 1440: { width: 1440, height: 900, dpr: 1, mobile: false } };
// Each picture or lazy image on screen has arrived, and the fonts are in.
const SETTLE = `(async()=>{await document.fonts.ready;for(const i of document.images){i.loading='eager'}
  await Promise.all([...document.images].map(i=>i.decode().catch(()=>0)));return 1})()`;

async function shots(out, base) {
  mkdirSync(out, { recursive: true });
  const browser = await launch();
  const post = base + 'starling-office/';
  const overflow = [];
  for (const [w, size] of Object.entries(SIZES)) {
    for (const dark of [false, true]) {
      const t = await tab(browser, { ...size, dark });
      const mode = dark ? 'dark' : 'light';
      for (const [name, url] of [['front', base], ['post', post]]) {
        await t.goto(url);
        await t.run(SETTLE);
        await sleep(200);
        await t.shot(join(out, `${name}-${w}-${mode}.png`));
        const [sw, cw] = await t.run('[document.documentElement.scrollWidth, document.documentElement.clientWidth]');
        overflow.push(`${name} ${w} ${mode}: page ${sw} wide in a ${cw} window${sw > cw ? '  <-- SCROLLS SIDEWAYS' : ''}`);
      }
      // mid-post, on the post page
      const spots = {
        table: `document.querySelectorAll('.table')[2]`, code: `[...document.querySelectorAll('pre,p>code')].find(e=>e.tagName=='PRE')||document.querySelector('p>code')`,
        stack: `document.querySelectorAll('figure.diagram')[0]`, save: `document.querySelectorAll('figure.diagram')[1]`,
        loop: `document.querySelectorAll('figure.diagram')[2]`, charts: `document.querySelector('figure.graph')`,
        strip: `document.querySelector('figure.strip')`, wide: `document.querySelector('.cols-7, .cols-6')`,
        deep: `document.getElementById('${'4-5'}')||[...document.querySelectorAll('h3')].find(h=>h.textContent.startsWith('2.5'))`,
      };
      for (const [name, find] of Object.entries(spots)) {
        const found = await t.run(`(()=>{const e=${find};if(!e)return false;e.scrollIntoView();scrollBy(0,-24);return true})()`);
        if (!found) continue;
        await sleep(150);
        await t.shot(join(out, `${name}-${w}-${mode}.png`));
      }
      if (w === '393') {
        await t.run(`scrollTo(0,0);const d=document.getElementById('contents');d.open=true;d.scrollIntoView()`);
        await sleep(150);
        await t.shot(join(out, `contents-${w}-${mode}.png`));
      }
      await t.close();
    }
  }
  console.log(overflow.join('\n'));
  await browser.close();
}

// An old phone on a poor line: CPU 20 times slower, Chrome's "Fast 3G", nothing cached.
async function time(base) {
  const browser = await launch();
  for (const [name, url] of [['front', base], ['post', base + 'starling-office/']]) {
    const runs = [];
    for (let i = 0; i < 5; i++) {
      const t = await tab(browser, { ...SIZES[393], dark: false });
      await t.send('Network.setCacheDisabled', { cacheDisabled: true });
      await t.send('Network.emulateNetworkConditions', { offline: false, latency: 562.5, downloadThroughput: 180000, uploadThroughput: 84375 });
      await t.send('Emulation.setCPUThrottlingRate', { rate: 20 });
      await t.send('Page.addScriptToEvaluateOnNewDocument', { source:
        `new PerformanceObserver(l=>{for(const e of l.getEntries())window.__lcp=e.startTime}).observe({type:'largest-contentful-paint',buffered:true})` });
      const from = await t.goto(url);
      await sleep(1500);
      const m = await t.run(`({fcp:performance.getEntriesByName('first-contentful-paint')[0]?.startTime, lcp:window.__lcp,
        dcl:performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd, load:performance.getEntriesByType('navigation')[0].loadEventEnd,
        files:[['',performance.getEntriesByType('navigation')[0]],...performance.getEntriesByType('resource').map(r=>[r.name,r])].map(([n,r])=>[n.split('/').pop()||'page',r.encodedBodySize,r.decodedBodySize])})`);
      runs.push(m);
      await t.close();
    }
    const mid = (k) => Math.round(runs.map((r) => r[k]).sort((a, b) => a - b)[2]);
    console.log(`${name}: first text ${mid('fcp')} ms, largest paint ${mid('lcp')} ms, DOM ready ${mid('dcl')} ms, load ${mid('load')} ms (median of 5)`);
    console.log('   files (name, sent, unpacked):', JSON.stringify(runs[0].files));
  }
  await browser.close();
}

// The cover (front page card and share image): the post's stack diagram on a 16:9 card.
async function cover(base, out) {
  const browser = await launch();
  const t = await tab(browser, { width: 960, height: 540, dpr: 1.25, dark: false, mobile: false });
  await t.goto(base + 'starling-office/');
  await t.run(SETTLE);
  await t.run(`(()=>{const f=document.querySelector('figure.diagram .flow');document.body.innerHTML='';document.body.appendChild(f);
    f.style.cssText='width:900px;margin:0 auto';const z=Math.min(1,500/f.getBoundingClientRect().height);
    document.body.style.cssText='height:540px;display:flex;align-items:center;justify-content:center';f.style.zoom=z;f.style.width=Math.min(920/z,1000)+'px'})()`);
  await sleep(200);
  await t.shot(out);
  await browser.close();
}

const [what, a, b] = process.argv.slice(2);
if (what === 'shots') await shots(a, b); else if (what === 'cover') await cover(a, b); else await time(a);
