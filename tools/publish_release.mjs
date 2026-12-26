import crypto from 'node:crypto'
import fs from 'node:fs/promises'
import path from 'node:path'

// Publikasi rilis YurLaps:
// - installer + blockmap diunggah ke Cloudflare R2 (bucket publik / custom domain)
// - latest.yml + manifest.json tetap diunggah ke Supabase (dibaca lewat
//   https://www.yurlaps.com/releases/...) dan menunjuk ke URL R2.
// Kode aplikasi (Electron publish.url & DEFAULT_MANIFEST_URL) tidak berubah.

const supabaseUrl = (process.env.YURLAPS_SUPABASE_URL || '').replace(/\/+$/, '')
const supabaseKey = process.env.YURLAPS_SUPABASE_SERVICE_ROLE_KEY || ''
const supabaseBucket = process.env.YURLAPS_RELEASE_BUCKET || 'yurlaps-releases'
const dir = process.env.YURLAPS_RELEASE_DIR || 'dist-electron'
const version = (process.env.YURLAPS_RELEASE_VERSION || '').replace(/^v/, '')
const notes = process.env.YURLAPS_RELEASE_NOTES || ''

const accountId = (process.env.R2_ACCOUNT_ID || '').trim()
const accessKeyId = (process.env.R2_ACCESS_KEY_ID || '').trim()
const secretAccessKey = (process.env.R2_SECRET_ACCESS_KEY || '').trim()
const r2Bucket = (process.env.R2_BUCKET || 'yurlaps-releases').trim()
const publicBase = (process.env.R2_PUBLIC_BASE_URL || '').trim().replace(/\/+$/, '')

if (!supabaseUrl || !supabaseKey) throw new Error('Supabase release variables are incomplete')
if (!/^\d+\.\d+\.\d+$/.test(version)) throw new Error(`Versi rilis tidak valid: ${version || '(kosong)'}`)
if (!accountId || !accessKeyId || !secretAccessKey) throw new Error('Cloudflare R2 credentials are incomplete')
if (!/^https:\/\//.test(publicBase)) throw new Error('R2_PUBLIC_BASE_URL harus diawali https://')

const exeName = `YurLaps-Setup-${version}.exe`
const blockmapName = `${exeName}.blockmap`
const latestName = 'latest.yml'
const read = async name => fs.readFile(path.join(dir, name))

const sha256Hex = data => crypto.createHash('sha256').update(data).digest('hex')
const hmac = (key, data) => crypto.createHmac('sha256', key).update(data).digest()

// --- Cloudflare R2 (S3-compatible API, AWS Signature Version 4) ------------
const r2Host = `${accountId}.r2.cloudflarestorage.com`

function encodeKey(name) {
  return name.split('/').map(part => encodeURIComponent(part)).join('/')
}

async function r2Upload(name, data, contentType) {
  const now = new Date()
  const amzDate = now.toISOString().replace(/[:-]|\.\d{3}/g, '')
  const dateStamp = amzDate.slice(0, 8)
  const payloadHash = sha256Hex(data)
  const canonicalUri = `/${r2Bucket}/${encodeKey(name)}`
  const signedHeaders = 'host;x-amz-content-sha256;x-amz-date'
  const canonicalHeaders = `host:${r2Host}\nx-amz-content-sha256:${payloadHash}\nx-amz-date:${amzDate}\n`
  const canonicalRequest = `PUT\n${canonicalUri}\n\n${canonicalHeaders}\n${signedHeaders}\n${payloadHash}`
  const scope = `${dateStamp}/auto/s3/aws4_request`
  const stringToSign = `AWS4-HMAC-SHA256\n${amzDate}\n${scope}\n${sha256Hex(Buffer.from(canonicalRequest))}`
  const signingKey = hmac(hmac(hmac(hmac(`AWS4${secretAccessKey}`, dateStamp), 'auto'), 's3'), 'aws4_request')
  const signature = crypto.createHmac('sha256', signingKey).update(stringToSign).digest('hex')
  const authorization = `AWS4-HMAC-SHA256 Credential=${accessKeyId}/${scope}, SignedHeaders=${signedHeaders}, Signature=${signature}`

  let lastError = ''
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      const response = await fetch(`https://${r2Host}${canonicalUri}`, {
        method: 'PUT',
        headers: {
          Authorization: authorization,
          'Content-Type': contentType,
          'Content-Length': String(data.length),
          'x-amz-content-sha256': payloadHash,
          'x-amz-date': amzDate,
        },
        body: data,
      })
      if (response.ok) return
      lastError = `HTTP ${response.status} ${await response.text()}`
      if (response.status < 500) break
    } catch (error) {
      lastError = error.message
    }
    await new Promise(resolve => setTimeout(resolve, attempt * 2000))
  }
  throw new Error(`R2 upload ${name} failed: ${lastError}`)
}

async function waitForPublic(url, expectedSize) {
  let last = ''
  for (let attempt = 1; attempt <= 10; attempt += 1) {
    try {
      const response = await fetch(url, { method: 'HEAD', cache: 'no-store' })
      if (response.ok) {
        const size = Number(response.headers.get('content-length') || 0)
        if (!size || size === expectedSize) return
        last = `content-length ${size} != ${expectedSize}`
      } else {
        last = `HTTP ${response.status}`
      }
    } catch (error) {
      last = error.message
    }
    await new Promise(resolve => setTimeout(resolve, 2000))
  }
  throw new Error(`URL R2 belum bisa diakses publik: ${url} (${last})`)
}

// --- 1. Baca hasil build ----------------------------------------------------
const exe = await read(exeName)
const blockmap = await read(blockmapName).catch(() => null)
let latest = (await read(latestName)).toString('utf8')

const assetUrl = `${publicBase}/${encodeKey(exeName)}`
const exePattern = exeName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
const urlPattern = new RegExp(`(url:\\s*)${exePattern}`, 'g')
if (!urlPattern.test(latest)) throw new Error(`${latestName} tidak memuat url: ${exeName}`)
// electron-updater membaca latest.yml dari website lalu mengunduh file dari
// URL di dalamnya, jadi URL harus absolut ke hosting sendiri (bukan GitHub).
latest = latest.replace(new RegExp(`(url:\\s*)${exePattern}`, 'g'), `$1${assetUrl}`)

// --- 2. Unggah installer ke R2 dan pastikan bisa diunduh publik ------------
await r2Upload(exeName, exe, 'application/octet-stream')
if (blockmap) await r2Upload(blockmapName, blockmap, 'application/octet-stream')
await waitForPublic(assetUrl, exe.length)

// --- 3. Unggah latest.yml + manifest.json ke Supabase ----------------------
const base = `${supabaseUrl}/storage/v1/object/${supabaseBucket}`
async function supabaseUpload(name, data, contentType) {
  const response = await fetch(`${base}/${encodeURIComponent(name)}`, {
    method: 'POST',
    headers: {
      apikey: supabaseKey,
      Authorization: `Bearer ${supabaseKey}`,
      'Content-Type': contentType,
      'x-upsert': 'true',
    },
    body: data,
  })
  if (!response.ok) throw new Error(`Upload ${name} failed: ${response.status} ${await response.text()}`)
}

await supabaseUpload(latestName, Buffer.from(latest), 'text/yaml')
const manifest = {
  version,
  published_at: new Date().toISOString(),
  notes,
  installer: { name: exeName, url: assetUrl, size: exe.length },
}
await supabaseUpload('manifest.json', Buffer.from(JSON.stringify(manifest, null, 2)), 'application/json')
for (const name of [latestName, 'manifest.json']) {
  const response = await fetch(`${supabaseUrl}/storage/v1/object/public/${supabaseBucket}/${encodeURIComponent(name)}?v=${Date.now()}`)
  if (!response.ok) throw new Error(`Release file ${name} is not public: ${response.status} ${await response.text()}`)
}
const published = await (await fetch(`${supabaseUrl}/storage/v1/object/public/${supabaseBucket}/manifest.json?t=${Date.now()}`)).json()
if (published?.installer?.url !== assetUrl || String(published?.version) !== version) {
  throw new Error('manifest.json publik belum menunjuk ke installer di R2')
}

console.log(`Published YurLaps ${version}: installer on R2 (${assetUrl}), latest.yml + manifest.json on Supabase`)
