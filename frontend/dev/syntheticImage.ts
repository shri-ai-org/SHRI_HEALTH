/**
 * DEV ONLY (`vite serve`, never a build): a synthetic illustrative image for the record's report
 * viewer while the local file service can't serve image content (its encryption key is stale, so
 * it answers 503). Started with SHRI_DEV_IMAGE_FILES=<fileId,...> (the dev patient's image ids),
 * it answers GET /api/v1/files/{fileId}/content for those ids only, with a generated grayscale PNG
 * (600x800) in the manner of a sagittal lumbar spine MRI, labelled SYNTHETIC in a corner. Not a real
 * scan, not CQ500 and not patient data (D12): shapes, noise and blur drawn from arithmetic. Every other request goes on to the API as before.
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

/** Smooth 0..1 ramp from edge0 to edge1. */
function smooth(edge0: number, edge1: number, x: number): number {
  const t = Math.max(0, Math.min(1, (x - edge0) / (edge1 - edge0)))
  return t * t * (3 - 2 * t)
}

/** Signed distance to a rounded rectangle centred at the origin (negative inside). */
function roundedRect(x: number, y: number, halfW: number, halfH: number, r: number): number {
  const qx = Math.abs(x) - halfW + r
  const qy = Math.abs(y) - halfH + r
  return Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - r
}

/**
 * Grayscale pixels in the manner of a sagittal T2 lumbar spine MRI, drawn from arithmetic only: a
 * dark field, a soft body outline, a gently curved column of rounded vertebral bodies with darker
 * discs between them, a lighter spinal canal behind them and faint spinous processes, then light
 * noise and a gentle blur, and the SYNTHETIC label.
 */
export function syntheticPixels(width = WIDTH, height = HEIGHT): Uint8Array {
  const field = new Float32Array(width * height)
  const top = height * 0.12
  const bodyH = height * 0.095
  const discH = height * 0.028
  const levels = 6
  const span = levels * (bodyH + discH)
  const halfW = width * 0.1
  // The column's centre line: a gentle lordotic curve, forward (left) in the middle.
  const columnX = (y: number) => width * 0.47 - width * 0.05 * Math.sin((Math.PI * (y - top)) / span)
  for (let y = 0; y < height; y++) {
    const cx = columnX(Math.max(top, Math.min(top + span, y)))
    for (let x = 0; x < width; x++) {
      // A soft body outline: brighter tissue inside, fading to the dark field.
      const ox = (x - width * 0.52) / (width * 0.44)
      const oy = (y - height * 0.52) / (height * 0.6)
      let v = 12 + 42 * smooth(1.05, 0.75, Math.hypot(ox, oy))
      // Vertebral bodies (rounded, slightly textured) and the darker discs between them.
      const local = y - top
      if (local >= 0 && local < span) {
        const level = Math.floor(local / (bodyH + discH))
        const within = local - level * (bodyH + discH)
        const dx = x - cx
        if (within < bodyH) {
          const d = roundedRect(dx, within - bodyH / 2, halfW, bodyH / 2, 14)
          v = Math.max(v, (120 + 18 * Math.sin(x * 0.21) * Math.sin(y * 0.17)) * smooth(3, -3, d))
        } else {
          const d = roundedRect(dx, within - bodyH - discH / 2, halfW * 0.92, discH / 2, 6)
          v = Math.max(v, 62 * smooth(3, -3, d))
        }
        // The spinal canal: a lighter band just behind (right of) the column.
        const canal = Math.abs(dx - halfW - 24) - 11
        v = Math.max(v, 185 * smooth(4, -4, canal))
        // Faint spinous processes behind the canal, one per level.
        if (within < bodyH) {
          const d = roundedRect(dx - halfW - 78, within - bodyH / 2, 30, bodyH * 0.28, 10)
          v = Math.max(v, 88 * smooth(3, -3, d))
        }
      }
      field[y * width + x] = v
    }
  }
  // Light noise from a small fixed generator, so every run draws the same picture.
  let seed = 7
  for (let i = 0; i < field.length; i++) {
    seed = (seed * 1103515245 + 12345) & 0x7fffffff
    field[i]! += ((seed / 0x7fffffff) - 0.5) * 14
  }
  // A gentle blur: two passes of a 3x3 box.
  for (let pass = 0; pass < 2; pass++) {
    const copy = field.slice()
    for (let y = 1; y < height - 1; y++)
      for (let x = 1; x < width - 1; x++) {
        let sum = 0
        for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) sum += copy[(y + dy) * width + x + dx]!
        field[y * width + x] = sum / 9
      }
  }
  const px = new Uint8Array(width * height)
  for (let i = 0; i < px.length; i++) px[i] = Math.max(0, Math.min(255, Math.round(field[i]!)))
  // "SYNTHETIC" in the labelTop-labelLeft corner, scale 3, on a dark plate.
  const scale = 3
  const label = 'SYNTHETIC'
  const labelLeft = 14
  const labelTop = 14
  for (let y = labelTop - 6; y < labelTop + 7 * scale + 6; y++) for (let x = labelLeft - 6; x < labelLeft + label.length * 6 * scale + 3; x++) px[y * width + x] = 0
  for (const [i, ch] of [...label].entries()) {
    const rows = GLYPHS[ch]!
    for (let r = 0; r < 7; r++)
      for (let c = 0; c < 5; c++)
        if (rows[r]![c] === '1')
          for (let dy = 0; dy < scale; dy++) for (let dx = 0; dx < scale; dx++) px[(labelTop + r * scale + dy) * width + labelLeft + (i * 6 + c) * scale + dx] = 235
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
