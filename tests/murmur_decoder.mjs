// Run against /app/dist extracted from the pinned Murmur image.
// Uses a disposable browser and an in-memory RFB server; no Hermes or NAS writes.
import { chromium, devices } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { resolve, extname } from 'node:path'
import assert from 'node:assert/strict'
import { WebSocketServer } from 'ws'

const root = resolve(process.argv[2])
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH, args: ['--no-sandbox'] })
const mime = { '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml' }
try {
  for (const stuck of ['config', 'flush', 'supported', 'rejected']) {
    const context = await browser.newContext({ ...devices['Pixel 7'], serviceWorkers: 'block' })
    await context.grantPermissions(['local-network-access'])
    const page = await context.newPage()
    page.on('console', m => { if(m.type() === 'error') console.log(m.text()) })
    await page.addInitScript((stuck) => {
      window.probes = 0
      window.decoderClosed = false
      window.flushed = false
      window.VideoDecoder = class {
        static isConfigSupported() {
          window.probes++
          if (stuck === 'rejected') return Promise.reject(new Error('Decoder unavailable'))
          return stuck === 'config' ? new Promise(() => {}) : Promise.resolve({ supported: true })
        }
        constructor({ output }) { this.output = output }
        configure() {}
        decode() { if (stuck === 'supported') this.output({ close() {} }) }
        flush() { window.flushed = true; return stuck === 'supported' ? Promise.resolve() : new Promise(() => {}) }
        close() { window.decoderClosed = true }
      }
      window.EncodedVideoChunk = class {}
    }, stuck)
    await page.route('https://127.0.0.1/**', async route => {
      const path = new URL(route.request().url()).pathname
      if (path === '/murmur/session') return route.fulfill({ json: { required: true, signedIn: false } })
      const file = resolve(root, path === '/' ? 'index.html' : path.slice(1))
      if (!file.startsWith(root + '/')) return route.abort()
      try {
        let body = await readFile(file)
        // Expose only the bundled RFB constructor in this disposable page. The
        // npm source misses the WebCodecs transform in Murmur's Vite build.
        if (file.endsWith('.js') && body.includes('_sendEncodings(){')) {
          body = body.toString().replace('_sendEncodings(){', 'static {window.TestRFB=this} _sendEncodings(){')
        }
        await route.fulfill({ body, contentType: mime[extname(file)] ?? 'application/octet-stream' })
      }
      catch { await route.fulfill({ status: 404 }) }
    })
    await page.goto('https://127.0.0.1/')
    await page.getByRole('button', { name: 'Continue', exact: true }).waitFor({ timeout: 5000 })
    await page.waitForFunction(() => window.TestRFB && window.probes > 0, null, { timeout: 5000 })

    let encodings
    const server = new WebSocketServer({ host: '127.0.0.1', port: 0 })
    await new Promise(resolve => server.once('listening', resolve))
    // Do not leave a listener running if an assertion fails.
    context.on('close', () => server.close())
    server.on('connection', ws => {
      let phase = 0
      ws.send(Buffer.from('RFB 003.008\n'))
      ws.on('message', message => {
        const b = Buffer.from(message)
        if (phase === 0) { phase++; return ws.send(Buffer.from([1, 1])) }
        if (phase === 1) { phase++; return ws.send(Buffer.alloc(4)) }
        if (phase === 2) {
          phase++
          const init = Buffer.alloc(28)
          init.writeUInt16BE(2, 0); init.writeUInt16BE(2, 2)
          init[4] = 32; init[5] = 24; init[7] = 1
          init.writeUInt16BE(255, 8); init.writeUInt16BE(255, 10); init.writeUInt16BE(255, 12)
          init[14] = 16; init[15] = 8; init[16] = 0
          init.writeUInt32BE(4, 20); init.write('test', 24)
          return ws.send(init)
        }
        if (b[0] === 2) {
          encodings = Array.from({ length: b.readUInt16BE(2) }, (_, i) => b.readInt32BE(4 + i * 4))
        }
        if (b[0] === 3) {
          const update = Buffer.alloc(32)
          update.writeUInt16BE(1, 2)
          update.writeUInt16BE(2, 8); update.writeUInt16BE(2, 10)
          for (let i = 16; i < 32; i += 4) update[i] = 255
          ws.send(update)
        }
      })
    })
    await page.evaluate(port => {
      const screen = document.body.appendChild(document.createElement('div'))
      screen.style.cssText = 'width:200px;height:200px'
      screen.id = 'viewer-test'
      window.rfb = new window.TestRFB(screen, `ws://127.0.0.1:${port}`)
    }, server.address().port)
    await page.waitForFunction(() => {
      const c = document.querySelector('#viewer-test canvas')
      return c && c.width === 2 && c.getContext('2d').getImageData(0, 0, 1, 1).data[0] === 255
    }, null, { timeout: 5000 })
    assert(encodings.includes(0), 'raw encoding remains available')
    assert.equal(encodings.includes(50), stuck === 'supported', 'advertise H.264 only after a successful probe')
    if (stuck === 'flush' || stuck === 'supported') {
      await page.waitForFunction(() => window.flushed && window.decoderClosed, null, { timeout: 4000 })
    }
    console.log(`PASS ${stuck}: sign-in loads; capability negotiation matches probe; RFB connects and renders raw pixels`)
    await context.close()
    for (const client of server.clients) client.terminate()
  }
} finally { await browser.close() }
