/**
 * DEV ONLY (`vite serve`, never a build): a synthetic illustrative image for the record's report
 * viewer while the local file service can't serve image content (its encryption key is stale, so
 * it answers 503). Started with SHRI_DEV_IMAGE_FILES=<fileId,...> (the dev patient's image ids),
 * it answers GET /api/v1/files/{fileId}/content for those ids only, with a generated grayscale PNG
 * (600x800) labelled SYNTHETIC in a corner. Not a real scan, not CQ500 and not patient data (D12):
 * soft shapes drawn from arithmetic. Every other request goes on to the API as before.
 */

import type { IncomingMessage, ServerResponse } from 'node:http'
import { deflateSync } from 'node:zlib'

import type { Plugin } from 'vite'

const WIDTH = 600
const HEIGHT = 800

// A 5x7 pixel font for the label's letters only.
const GLYPHS: Record<string, string[]> = {
  S: ['01111', '10000', '10000', '01110', '00001', '00001', '11110'],
  Y: ['10001', '10001', '01010', '00100', '00100', '00100', '00100'],
  N: ['10001', '11001', '10101', '10011', '10001', '10001', '10001'],
  T: ['11111', '00100', '00100', '00100', '00100', '00100', '00100'],
  H: ['10001', '10001', '10001', '11111', '10001', '10001', '10001'],
  E: ['11111', '10000', '10000', '11110', '10000', '10000', '11111'],
  I: ['01110', '00100', '00100', '00100', '00100', '00100', '01110'],
  C: ['01111', '10000', '10000', '10000', '10000', '10000', '01111'],
}

/** Grayscale pixels: a dark field, a soft oval, a column of rounded blocks, and the label. */
export function syntheticPixels(width = WIDTH, height = HEIGHT): Uint8Array {
  const px = new Uint8Array(width * height)
  const cx = width / 2
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const ox = (x - cx) / (width * 0.38)
      const oy = (y - height / 2) / (height * 0.46)
      const oval = Math.max(0, 1 - (ox * ox + oy * oy))
      let v = 18 + 70 * Math.sqrt(oval)
      // A column of eight rounded blocks with soft gaps between them.
      const block = height / 10
      const by = (y - block) / block
      const inColumn = Math.abs(x - cx) < width * 0.12 && by >= 0 && by < 8
      if (inColumn) {
        const edge = Math.min(by - Math.floor(by), 1 - (by - Math.floor(by)))
        v += edge > 0.12 ? 120 - 160 * Math.abs(x - cx) / width : 30
      }
      px[y * width + x] = Math.max(0, Math.min(255, Math.round(v)))
    }
  }
  // "SYNTHETIC" in the top-left corner, scale 3, on a dark plate.
  const scale = 3
  const label = 'SYNTHETIC'
  const left = 14
  const top = 14
  for (let y = top - 6; y < top + 7 * scale + 6; y++) for (let x = left - 6; x < left + label.length * 6 * scale + 3; x++) px[y * width + x] = 0
  for (const [i, ch] of [...label].entries()) {
    const rows = GLYPHS[ch]!
    for (let r = 0; r < 7; r++)
      for (let c = 0; c < 5; c++)
        if (rows[r]![c] === '1')
          for (let dy = 0; dy < scale; dy++) for (let dx = 0; dx < scale; dx++) px[(top + r * scale + dy) * width + left + (i * 6 + c) * scale + dx] = 235
  }
  return px
}

const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
  return c >>> 0
})
function crc32(buf: Buffer): number {
  let c = 0xffffffff
  for (const b of buf) c = CRC_TABLE[(c ^ b) & 0xff]! ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}
function chunk(type: string, data: Buffer): Buffer {
  const len = Buffer.alloc(4)
  len.writeUInt32BE(data.length)
  const body = Buffer.concat([Buffer.from(type, 'ascii'), data])
  const crc = Buffer.alloc(4)
  crc.writeUInt32BE(crc32(body))
  return Buffer.concat([len, body, crc])
}

/** The pixels as an 8-bit grayscale PNG. */
export function syntheticPng(width = WIDTH, height = HEIGHT): Buffer {
  const px = syntheticPixels(width, height)
  const raw = Buffer.alloc((width + 1) * height)
  for (let y = 0; y < height; y++) {
    raw[y * (width + 1)] = 0
    raw.set(px.subarray(y * width, (y + 1) * width), y * (width + 1) + 1)
  }
  const header = Buffer.alloc(13)
  header.writeUInt32BE(width, 0)
  header.writeUInt32BE(height, 4)
  header.set([8, 0, 0, 0, 0], 8)
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', header), chunk('IDAT', deflateSync(raw)), chunk('IEND', Buffer.alloc(0))])
}

/** Serves the synthetic image for the listed file ids, in front of the proxy; `vite serve` only. */
export function devImageStub(fileIds: string[]): Plugin {
  const ids = new Set(fileIds.map((id) => id.trim()).filter(Boolean))
  let png: Buffer | null = null
  return {
    name: 'shri-dev-synthetic-image',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use((req: IncomingMessage, res: ServerResponse, next: () => void) => {
        const match = /^\/api\/v1\/files\/([0-9a-f-]{36})\/content(?:\?|$)/.exec(req.url ?? '')
        if (req.method !== 'GET' || !match || !ids.has(match[1]!)) return next()
        png ??= syntheticPng()
        res.statusCode = 200
        res.setHeader('Content-Type', 'image/png')
        res.setHeader('Cache-Control', 'no-store')
        res.end(png)
      })
    },
  }
}
