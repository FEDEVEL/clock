// Drives clock_setup.html in headless Chromium with a fake Web Serial port.
// Every serial read/write is forwarded to the Python test (the emulated clock)
// as one JSON line on stdout; the Python side answers with one JSON line on stdin.
// Usage: node webserial_bridge.js <path to clock_setup.html>
const { chromium } = require('playwright');
const readline = require('readline');

const rl = readline.createInterface({ input: process.stdin });
const waiting = [];
rl.on('line', (line) => { const w = waiting.shift(); if (w) w(JSON.parse(line)); });
function call(msg) {
  return new Promise((resolve) => { waiting.push(resolve); process.stdout.write(JSON.stringify(msg) + '\n'); });
}

const FAKE_SERIAL = () => {
  const port = {
    open: async () => {},
    writable: new WritableStream({ write: async (chunk) => { await window.pyCall({ op: 'write', data: Array.from(chunk) }); } }),
    readable: new ReadableStream({
      pull: async (controller) => {
        for (;;) {
          const r = await window.pyCall({ op: 'read' });
          if (r.data.length) { controller.enqueue(new Uint8Array(r.data)); return; }
          await new Promise((res) => setTimeout(res, 20));
        }
      },
    }),
  };
  Object.defineProperty(navigator, 'serial', { value: { requestPort: async () => port } });
};

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({ timezoneId: 'Europe/Bratislava' });
  const page = await context.newPage();
  await page.exposeFunction('pyCall', (msg) => call(msg));
  await page.addInitScript(FAKE_SERIAL);
  let lastDialog = null;
  page.on('dialog', async (d) => { lastDialog = d.message(); await call({ op: 'dialog', message: d.message() }); await d.accept(); });
  const waitDialog = async () => { lastDialog = null; await page.waitForFunction(() => true); for (let i = 0; i < 200 && lastDialog === null; i++) await page.waitForTimeout(25); return lastDialog; };

  await page.goto('file://' + process.argv[2]);
  await page.click('#connectButton');
  await page.waitForFunction(() => document.getElementById('buzzer_frequency').value !== '');
  const form = await page.evaluate(() => ({
    color: document.getElementById('display_default_color').value,
    dst: document.getElementById('dst_mode').value,
  }));
  await call({ op: 'form', form });

  // 1) change the default color and save
  await page.evaluate(() => { document.getElementById('display_default_color').value = '#0a141e'; });
  await page.click('#sendButton');
  await waitDialog();

  // 2) an invalid value (hour 30) must be reported by the clock
  await page.evaluate(() => { document.getElementById('night_color_hours_start').closest('details').open = true; });
  await page.fill('#night_color_hours_start', '30');
  await page.click('#sendButton');
  await waitDialog();
  await page.fill('#night_color_hours_start', '22');

  // 3) sync time
  await page.evaluate(() => { document.getElementById('syncTimeButton').closest('details').open = true; });
  await page.click('#syncTimeButton');
  await waitDialog();

  await call({ op: 'done' });
  await browser.close();
  process.exit(0);
})().catch(async (e) => { await call({ op: 'error', message: String(e && e.stack || e) }); process.exit(1); });
