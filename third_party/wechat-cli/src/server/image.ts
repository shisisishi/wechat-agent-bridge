import { spawn, spawnSync } from "node:child_process";
import crypto from "node:crypto";
import path from "node:path";
import fs from "node:fs";
import os from "node:os";
import { fileURLToPath } from "node:url";
import { getConfig } from "../config.js";
import { deriveXorKeyFromAttach, type ExtractImageKeyResult } from "../db/key-extractor.js";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PACKAGE_ROOT = path.resolve(__dirname, "..", "..");
const PYTHON_DIR = path.join(PACKAGE_ROOT, "python");
const DATA_DIR = path.join(PACKAGE_ROOT, "data");
const IMAGE_KEY_FILE = path.join(PYTHON_DIR, "image_key.txt");
const IMAGE_MAP_FILE = path.join(DATA_DIR, "image_map.json");
const CAPTURED_IMAGES_DIR = path.join(DATA_DIR, "captured_images");

export const V1_FIXED_AES_KEY = "cfcd208495d565ef";
const AUTO_SCAN_COOLDOWN_MS = 60_000;
const PLAINTEXT_INDEX_TTL_MS = 5 * 60_000;
const TAIL_FP_LEN_PRIMARY = 128;
const TAIL_FP_LEN_FALLBACK = 64;

export interface ImageKeyData {
  key: string;
  xor_key: number;
  key_encoding?: "ascii16" | "raw_hex";
}

interface ImageMapFileData {
  version: number;
  updatedAt: string;
  xorKey: number | null;
  entries: Record<string, string>;
}

let cachedKey: ImageKeyData | null = null;
let cachedDerivedXorKey: { srcPath: string; value: number | null } | null = null;
let inFlightScan: Promise<ImageKeyData | null> | null = null;
let lastFailedScanAt = 0;

let cachedImageMap: { mtimeMs: number; data: ImageMapFileData } | null = null;
let cachedPlaintextIndex: {
  srcRoot: string;
  builtAt: number;
  fp128: Map<string, string>;
  fp64: Map<string, string>;
} | null = null;

const SIG_V2 = Buffer.from([0x07, 0x08, 0x56, 0x32, 0x08, 0x07]);
const SIG_V1 = Buffer.from([0x07, 0x08, 0x56, 0x31, 0x08, 0x07]);
const PNG_IEND = Buffer.from([0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82]);
const KNOWN_HEADERS: Buffer[] = [
  Buffer.from([0xff, 0xd8, 0xff]),
  Buffer.from([0x89, 0x50, 0x4e, 0x47]),
  Buffer.from([0x47, 0x49, 0x46, 0x38]),
  Buffer.from([0x52, 0x49, 0x46, 0x46]),
];
const PLAINTEXT_IMAGE_EXTS = new Set([".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"]);

export function resetImageKeyCache(): void {
  cachedKey = null;
  cachedDerivedXorKey = null;
  inFlightScan = null;
  lastFailedScanAt = 0;
  cachedImageMap = null;
  cachedPlaintextIndex = null;
}

export function detectMime(buf: Buffer): string {
  if (buf.length < 4) return "application/octet-stream";
  if (buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) return "image/jpeg";
  const pfx4 = buf.subarray(0, 4).toString("ascii");
  if (pfx4 === "\x89PNG") return "image/png";
  if (pfx4 === "RIFF" && buf.length >= 12 && buf.subarray(8, 12).toString("ascii") === "WEBP") {
    return "image/webp";
  }
  if (pfx4 === "RIFF") return "image/webp";
  if (pfx4 === "GIF8") return "image/gif";
  if (buf[0] === 0x42 && buf[1] === 0x4d) return "image/bmp";
  return "application/octet-stream";
}

export function isWxgf(buf: Buffer): boolean {
  return buf.length >= 4 && buf.subarray(0, 4).toString("ascii") === "wxgf";
}

export function isValidImagePayload(buf: Buffer): boolean {
  if (!buf || buf.length < 4) return false;
  if (isWxgf(buf)) return true;
  if (buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) {
    const m = buf[3];
    return (m >= 0xe0 && m <= 0xef) || m === 0xdb || m === 0xc0 || m === 0xc2 || m === 0xfe;
  }
  if (buf[0] === 0x89 && buf[1] === 0x50 && buf[2] === 0x4e && buf[3] === 0x47) return true;
  if (buf[0] === 0x47 && buf[1] === 0x49 && buf[2] === 0x46 && buf[3] === 0x38) return true;
  if (buf[0] === 0x52 && buf[1] === 0x49 && buf[2] === 0x46 && buf[3] === 0x46) return true;
  if (buf[0] === 0x42 && buf[1] === 0x4d && buf.length >= 14) return true;
  return false;
}

let ffmpegPath: string | null | undefined;

function findFfmpeg(): string | null {
  if (ffmpegPath !== undefined) return ffmpegPath;
  try {
    const r = spawnSync("ffmpeg", ["-version"], { stdio: "ignore", timeout: 3000 });
    ffmpegPath = r.status === 0 ? "ffmpeg" : null;
  } catch {
    ffmpegPath = null;
  }
  if (!ffmpegPath && process.platform === "win32") {
    const candidates = [
      path.join(process.env.PROGRAMFILES || "C:\\Program Files", "ffmpeg", "bin", "ffmpeg.exe"),
      "C:\\ffmpeg\\bin\\ffmpeg.exe",
    ];
    for (const p of candidates) {
      if (fs.existsSync(p)) {
        ffmpegPath = p;
        break;
      }
    }
  }
  return ffmpegPath;
}

function findHevcStart(data: Buffer): number {
  for (let i = 0; i < data.length - 5; i++) {
    if (data[i] === 0 && data[i + 1] === 0 && data[i + 2] === 0 && data[i + 3] === 1) {
      const naluType = (data[i + 4] >> 1) & 0x3f;
      if (naluType === 32 || naluType === 33 || naluType === 34 || naluType === 19 || naluType === 20) return i;
    }
  }
  for (let i = 0; i < data.length - 5; i++) {
    if (data[i] === 0 && data[i + 1] === 0 && data[i + 2] === 0 && data[i + 3] === 1) return i;
    if (data[i] === 0 && data[i + 1] === 0 && data[i + 2] === 1) return i;
  }
  return -1;
}

export async function convertWxgfToJpg(decryptedData: Buffer): Promise<Buffer | null> {
  const tmpDir = path.join(os.tmpdir(), "wechat-cli");
  if (!fs.existsSync(tmpDir)) fs.mkdirSync(tmpDir, { recursive: true });
  const tmpId = Date.now() + "-" + Math.random().toString(36).slice(2, 8);
  const tmpInput = path.join(tmpDir, `wxgf_${tmpId}.265`);
  const tmpOutput = path.join(tmpDir, `wxgf_${tmpId}.jpg`);

  try {
    const hevcOffset = findHevcStart(decryptedData);
    if (hevcOffset < 0) return null;
    fs.writeFileSync(tmpInput, decryptedData.subarray(hevcOffset));

    const ffmpeg = findFfmpeg();
    if (ffmpeg) {
      const r = spawnSync(ffmpeg, ["-i", tmpInput, "-frames:v", "1", "-q:v", "2", "-y", tmpOutput], {
        stdio: "ignore",
        timeout: 10000,
      });
      if (r.status === 0 && fs.existsSync(tmpOutput)) {
        return fs.readFileSync(tmpOutput);
      }
    }

    const scriptPath = path.join(PYTHON_DIR, "convert_wxgf.py");
    const pyBin = getConfig().pythonPath || "python";
    const result = await new Promise<boolean>((resolve) => {
      const proc = spawn(pyBin, [scriptPath, tmpInput, tmpOutput], { cwd: PYTHON_DIR });
      proc.stderr.on("data", () => {});
      proc.on("close", (code) => resolve(code === 0));
      proc.on("error", () => resolve(false));
    });
    if (result && fs.existsSync(tmpOutput)) {
      return fs.readFileSync(tmpOutput);
    }
    return null;
  } finally {
    if (fs.existsSync(tmpInput)) fs.unlinkSync(tmpInput);
    if (fs.existsSync(tmpOutput)) fs.unlinkSync(tmpOutput);
  }
}

function parseXorKeyValue(raw?: string | number | null): number | null {
  if (typeof raw === "number" && Number.isInteger(raw) && raw >= 0 && raw <= 255) {
    return raw;
  }
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const parsed = trimmed.toLowerCase().startsWith("0x")
    ? parseInt(trimmed.slice(2), 16)
    : parseInt(trimmed, 10);
  if (Number.isInteger(parsed) && parsed >= 0 && parsed <= 255) return parsed;
  return null;
}

function getAttachBase(srcPath?: string): string | null {
  const effective = srcPath || getConfig().wechatDbSrcPath;
  if (!effective) return null;
  return path.join(path.dirname(effective), "msg", "attach");
}

function getCachedDerivedXorKey(srcPath?: string): number | null {
  const attachBase = getAttachBase(srcPath);
  if (!attachBase) return null;
  if (cachedDerivedXorKey && cachedDerivedXorKey.srcPath === attachBase) {
    return cachedDerivedXorKey.value;
  }
  const derived = deriveXorKey(attachBase);
  cachedDerivedXorKey = { srcPath: attachBase, value: derived };
  return derived;
}

export function loadKey(keyFilePath: string = IMAGE_KEY_FILE): ImageKeyData | null {
  if (cachedKey && cachedKey.key && cachedKey.key.length >= 16) {
    return cachedKey;
  }

  const config = getConfig();
  const envKey = (config.imageKey || "").trim();
  if (envKey.length >= 16) {
    const envXor = parseXorKeyValue(config.xorKey);
    const xorVal = envXor ?? getCachedDerivedXorKey(config.wechatDbSrcPath) ?? 0xd5;
    cachedKey = { key: envKey, xor_key: xorVal, key_encoding: "ascii16" };
    return cachedKey;
  }

  if (fs.existsSync(keyFilePath)) {
    try {
      const data = JSON.parse(fs.readFileSync(keyFilePath, "utf-8"));
      const keyStr = typeof data?.key === "string" ? data.key.trim() : "";
      if (keyStr.length >= 16) {
        const xorVal = parseXorKeyValue(data?.xor_key) ?? getCachedDerivedXorKey(config.wechatDbSrcPath) ?? 0xd5;
        const enc = data?.key_encoding === "raw_hex" ? "raw_hex" : "ascii16";
        cachedKey = { key: keyStr, xor_key: xorVal, key_encoding: enc };
        return cachedKey;
      }
    } catch {
      return null;
    }
  }
  return null;
}

function isWithinRoot(rootDir: string, candidatePath: string): boolean {
  const rel = path.relative(path.resolve(rootDir), path.resolve(candidatePath));
  return !!rel && !rel.startsWith("..") && !path.isAbsolute(rel);
}

export function resolveImageCandidates(
  srcPath: string,
  mediaPath: string,
  preferOriginal = false
): string[] {
  if (!srcPath || !mediaPath) return [];
  if (mediaPath.includes("..") || path.isAbsolute(mediaPath)) return [];

  const srcRoot = path.dirname(srcPath);
  const ext = path.extname(mediaPath).toLowerCase();
  const suffixes = preferOriginal
    ? ["_h.dat", ".dat", "_t.dat"]
    : ["_t.dat", ".dat", "_h.dat"];

  const rawPaths: string[] = [];
  if (ext === ".dat" || PLAINTEXT_IMAGE_EXTS.has(ext)) {
    rawPaths.push(path.join(srcRoot, mediaPath));
  }
  const stem = ext === ".dat" ? mediaPath.slice(0, -4) : mediaPath;
  for (const sfx of suffixes) {
    rawPaths.push(path.join(srcRoot, stem + sfx));
  }

  const out: string[] = [];
  const seen = new Set<string>();
  for (const p of rawPaths) {
    const resolved = path.resolve(p);
    const key = resolved.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    if (!isWithinRoot(srcRoot, resolved)) continue;
    if (fs.existsSync(resolved) && fs.statSync(resolved).isFile()) {
      out.push(resolved);
    }
  }
  return out;
}

export function resolveImagePath(
  srcPath: string,
  _talker: string,
  mediaPath: string,
  preferOriginal = false
): string | null {
  return resolveImageCandidates(srcPath, mediaPath, preferOriginal)[0] ?? null;
}

export function resolveVideoPath(srcPath: string, mediaPath: string): string | null {
  if (!srcPath || !mediaPath) return null;
  if (mediaPath.includes("..") || path.isAbsolute(mediaPath)) return null;

  const srcRoot = path.dirname(srcPath);
  const extensions = [".mp4", ".dat", ""];
  for (const ext of extensions) {
    const fullPath = path.join(srcRoot, mediaPath + ext);
    if (isWithinRoot(srcRoot, fullPath) && fs.existsSync(fullPath)) return fullPath;
  }

  const videoDir = path.dirname(path.join(srcRoot, mediaPath));
  if (isWithinRoot(srcRoot, videoDir) && fs.existsSync(videoDir)) {
    const baseName = path.basename(mediaPath);
    const files = fs.readdirSync(videoDir);
    for (const f of files) {
      if (f.startsWith(baseName)) {
        const candidate = path.join(videoDir, f);
        if (isWithinRoot(srcRoot, candidate)) return candidate;
      }
    }
  }

  return null;
}

function unpadPkcs7(decRaw: Buffer): Buffer {
  if (decRaw.length === 0) return decRaw;
  const padLen = decRaw[decRaw.length - 1];
  if (padLen > 0 && padLen <= 16 && decRaw.length >= padLen) {
    let valid = true;
    for (let i = decRaw.length - padLen; i < decRaw.length; i++) {
      if (decRaw[i] !== padLen) {
        valid = false;
        break;
      }
    }
    if (valid) return decRaw.subarray(0, decRaw.length - padLen);
  }
  return decRaw;
}

function resolveTailXorKey(decHeader: Buffer, rawTail: Buffer, defaultXorKey: number): number {
  if (rawTail.length === 0) return defaultXorKey;
  if (
    decHeader.length >= 3 &&
    decHeader[0] === 0xff &&
    decHeader[1] === 0xd8 &&
    decHeader[2] === 0xff &&
    rawTail.length >= 2
  ) {
    const b0 = rawTail[rawTail.length - 2];
    const b1 = rawTail[rawTail.length - 1];
    if ((b0 ^ defaultXorKey) === 0xff && (b1 ^ defaultXorKey) === 0xd9) {
      return defaultXorKey;
    }
    const k0 = b0 ^ 0xff;
    const k1 = b1 ^ 0xd9;
    if (k0 === k1) return k0;
  } else if (
    decHeader.length >= 4 &&
    decHeader[0] === 0x89 &&
    decHeader[1] === 0x50 &&
    decHeader[2] === 0x4e &&
    decHeader[3] === 0x47 &&
    rawTail.length >= PNG_IEND.length
  ) {
    const start = rawTail.length - PNG_IEND.length;
    const k = rawTail[start] ^ PNG_IEND[0];
    let ok = true;
    for (let i = 1; i < PNG_IEND.length; i++) {
      if ((rawTail[start + i] ^ k) !== PNG_IEND[i]) {
        ok = false;
        break;
      }
    }
    if (ok) return k;
  } else if (
    decHeader.length >= 4 &&
    decHeader[0] === 0x47 &&
    decHeader[1] === 0x49 &&
    decHeader[2] === 0x46 &&
    decHeader[3] === 0x38
  ) {
    const last = rawTail[rawTail.length - 1];
    if ((last ^ defaultXorKey) === 0x3b) return defaultXorKey;
    return last ^ 0x3b;
  }
  return defaultXorKey;
}

function tryDecryptWithKeyBytes(
  fileData: Buffer,
  aesSize: number,
  xorSize: number,
  keyBytes: Buffer,
  xorKey: number
): Buffer | null {
  if (keyBytes.length !== 16) return null;

  const candidateAlignedSizes: number[] = [];
  const pkcs7Aligned = aesSize + (16 - (aesSize % 16));
  if (pkcs7Aligned <= fileData.length) candidateAlignedSizes.push(pkcs7Aligned);
  if (aesSize > 0 && aesSize % 16 === 0 && aesSize <= fileData.length && aesSize !== pkcs7Aligned) {
    candidateAlignedSizes.push(aesSize);
  }

  for (const alignedAesSize of candidateAlignedSizes) {
    const remaining = fileData.subarray(alignedAesSize);
    if (remaining.length < xorSize) continue;

    try {
      const aesPart = fileData.subarray(0, alignedAesSize);
      const decipher = crypto.createDecipheriv("aes-128-ecb", keyBytes, null);
      decipher.setAutoPadding(false);
      const decRaw = Buffer.concat([decipher.update(aesPart), decipher.final()]);
      const decAes = unpadPkcs7(decRaw);

      if (!isValidImagePayload(decAes)) continue;

      const rawLen = remaining.length - xorSize;
      const rawData = remaining.subarray(0, rawLen);
      const rawXorTail = remaining.subarray(rawLen);
      const effectiveXor = resolveTailXorKey(decAes, rawXorTail, xorKey);
      const xorData = Buffer.from(rawXorTail);
      for (let i = 0; i < xorData.length; i++) xorData[i] ^= effectiveXor;

      return Buffer.concat([decAes, rawData, xorData]);
    } catch {
      continue;
    }
  }
  return null;
}

export function decryptV2Dat(
  data: Buffer,
  aesKey: string | null | undefined,
  xorKey: number,
  keyEncoding: "ascii16" | "raw_hex" = "ascii16"
): Buffer | null {
  if (data.length < 15) return null;

  const sig = data.subarray(0, 6);
  const isV1 = sig.equals(SIG_V1);
  const isV2 = sig.equals(SIG_V2);
  if (!isV1 && !isV2) return null;

  const aesSize = data.readUInt32LE(6);
  const xorSize = data.readUInt32LE(10);
  const fileData = data.subarray(15);

  if (isV1) {
    return tryDecryptWithKeyBytes(
      fileData,
      aesSize,
      xorSize,
      Buffer.from(V1_FIXED_AES_KEY, "ascii"),
      xorKey
    );
  }

  const trimmed = (aesKey || "").trim();
  if (trimmed.length < 16) return null;

  const keyCandidates: Buffer[] = [];
  if (keyEncoding === "raw_hex" && /^[0-9a-fA-F]{32}$/.test(trimmed)) {
    keyCandidates.push(Buffer.from(trimmed, "hex"));
    keyCandidates.push(Buffer.from(trimmed.substring(0, 16), "ascii"));
  } else {
    keyCandidates.push(Buffer.from(trimmed.substring(0, 16), "ascii"));
    if (/^[0-9a-fA-F]{32}$/.test(trimmed)) {
      keyCandidates.push(Buffer.from(trimmed, "hex"));
    }
  }

  for (const keyBytes of keyCandidates) {
    const out = tryDecryptWithKeyBytes(fileData, aesSize, xorSize, keyBytes, xorKey);
    if (out) return out;
  }
  return null;
}

function decryptSimpleXor(data: Buffer): Buffer | null {
  if (data.length < 4) return null;
  for (const header of KNOWN_HEADERS) {
    const candidate = data[0] ^ header[0];
    let match = true;
    for (let i = 1; i < header.length; i++) {
      if ((data[i] ^ candidate) !== header[i]) {
        match = false;
        break;
      }
    }
    if (match) {
      const result = Buffer.from(data);
      for (let i = 0; i < result.length; i++) result[i] ^= candidate;
      if (isValidImagePayload(result)) return result;
    }
  }
  return null;
}

export async function decryptImage(datPath: string, keyOverride?: ImageKeyData | null): Promise<Buffer | null> {
  let data: Buffer;
  try {
    data = fs.readFileSync(datPath);
  } catch {
    return null;
  }

  if (isValidImagePayload(data)) {
    return data;
  }

  const key = keyOverride !== undefined ? keyOverride : loadKey();
  if (data.length >= 15) {
    const sig = data.subarray(0, 6);
    if (sig.equals(SIG_V1)) {
      const xorVal = key?.xor_key ?? getCachedDerivedXorKey() ?? 0xd5;
      const v1Result = decryptV2Dat(data, V1_FIXED_AES_KEY, xorVal, "ascii16");
      if (v1Result) return v1Result;
    } else if (sig.equals(SIG_V2)) {
      if (key && key.key && key.key.length >= 16) {
        const v2Result = decryptV2Dat(data, key.key, key.xor_key, key.key_encoding || "ascii16");
        if (v2Result) return v2Result;
      }
      return null;
    }
  }

  return decryptSimpleXor(data);
}

export function deriveXorKey(attachBase: string): number | null {
  return deriveXorKeyFromAttach(attachBase);
}

async function runImageKeyScan(): Promise<ImageKeyData | null> {
  const config = getConfig();
  if (!config.wechatDbSrcPath) return null;

  const srcRoot = path.dirname(config.wechatDbSrcPath);
  const attachBase = path.join(srcRoot, "msg", "attach");
  if (!fs.existsSync(attachBase)) return null;

  try {
    const { extractImageKey } = await import("../db/key-extractor.js");
    const result: ExtractImageKeyResult | null = extractImageKey(attachBase);
    if (result && result.key && result.key.trim().length >= 16) {
      const saved: ImageKeyData = {
        key: result.key.trim(),
        xor_key: result.xor_key,
        key_encoding: result.key_encoding || "ascii16",
      };
      cachedKey = saved;
      lastFailedScanAt = 0;
      try {
        fs.mkdirSync(path.dirname(IMAGE_KEY_FILE), { recursive: true });
        fs.writeFileSync(IMAGE_KEY_FILE, JSON.stringify(saved), "utf-8");
      } catch {
        /* ignore write failure */
      }
      return saved;
    }
    lastFailedScanAt = Date.now();
    return null;
  } catch {
    lastFailedScanAt = Date.now();
    return null;
  }
}

export async function scanImageKey(opts?: { force?: boolean }): Promise<ImageKeyData | null> {
  if (inFlightScan) return inFlightScan;
  if (!opts?.force) {
    const existing = loadKey();
    if (existing) return existing;
    if (lastFailedScanAt > 0 && Date.now() - lastFailedScanAt < AUTO_SCAN_COOLDOWN_MS) {
      return null;
    }
  }

  inFlightScan = runImageKeyScan().finally(() => {
    inFlightScan = null;
  });
  return inFlightScan;
}

export async function ensureImageKeyAuto(): Promise<ImageKeyData | null> {
  const existing = loadKey();
  if (existing) return existing;
  return scanImageKey({ force: false });
}

// ============================================================================
// Tier 3: Offline Tail-Fingerprint Plaintext Cache Fallback
// ============================================================================

function sha256Hex(buf: Buffer): string {
  return crypto.createHash("sha256").update(buf).digest("hex");
}

export function computeDatTailFingerprint(
  datPath: string,
  xorKey: number
): { fp128: string | null; fp64: string | null } | null {
  let fd: number | null = null;
  try {
    fd = fs.openSync(datPath, "r");
    const stat = fs.fstatSync(fd);
    if (!stat.isFile() || stat.size < 15 + TAIL_FP_LEN_FALLBACK) return null;
    const hdr = Buffer.allocUnsafe(15);
    if (fs.readSync(fd, hdr, 0, 15, 0) < 15) return null;
    const sig = hdr.subarray(0, 6);
    if (!sig.equals(SIG_V2) && !sig.equals(SIG_V1)) return null;
    const xorSize = hdr.readUInt32LE(10);
    if (xorSize < TAIL_FP_LEN_FALLBACK) return null;

    const readLen = Math.min(TAIL_FP_LEN_PRIMARY, xorSize, stat.size - 15);
    const tail = Buffer.allocUnsafe(readLen);
    if (fs.readSync(fd, tail, 0, readLen, stat.size - readLen) < readLen) return null;
    for (let i = 0; i < tail.length; i++) tail[i] ^= xorKey;

    const fp128 = readLen >= TAIL_FP_LEN_PRIMARY ? sha256Hex(tail.subarray(tail.length - TAIL_FP_LEN_PRIMARY)) : null;
    const fp64 = sha256Hex(tail.subarray(tail.length - TAIL_FP_LEN_FALLBACK));
    return { fp128, fp64 };
  } catch {
    return null;
  } finally {
    if (fd !== null) {
      try { fs.closeSync(fd); } catch { /* ignore */ }
    }
  }
}

export function computePlaintextTailFingerprint(
  imgPath: string
): { fp128: string | null; fp64: string } | null {
  let fd: number | null = null;
  try {
    fd = fs.openSync(imgPath, "r");
    const stat = fs.fstatSync(fd);
    if (!stat.isFile() || stat.size < 256 || stat.size > 30 * 1024 * 1024) return null;
    const hdr = Buffer.allocUnsafe(14);
    if (fs.readSync(fd, hdr, 0, 14, 0) < 14) return null;
    if (!isValidImagePayload(hdr) || isWxgf(hdr)) return null;

    const readLen = Math.min(TAIL_FP_LEN_PRIMARY, stat.size);
    const tail = Buffer.allocUnsafe(readLen);
    if (fs.readSync(fd, tail, 0, readLen, stat.size - readLen) < readLen) return null;

    const fp128 = readLen >= TAIL_FP_LEN_PRIMARY ? sha256Hex(tail.subarray(tail.length - TAIL_FP_LEN_PRIMARY)) : null;
    const fp64 = sha256Hex(tail.subarray(tail.length - TAIL_FP_LEN_FALLBACK));
    return { fp128, fp64 };
  } catch {
    return null;
  } finally {
    if (fd !== null) {
      try { fs.closeSync(fd); } catch { /* ignore */ }
    }
  }
}

function getPlaintextSearchDirs(srcRoot: string, extraDirs?: string[]): string[] {
  const dirs = [
    path.join(srcRoot, "msg"),
    path.join(srcRoot, "cache"),
    path.join(srcRoot, "temp"),
    path.join(srcRoot, "business"),
    CAPTURED_IMAGES_DIR,
  ];
  const envExtra = (process.env.EXTRA_IMAGE_DIRS || "").trim();
  if (envExtra) {
    for (const part of envExtra.split(/[;,]/)) {
      const p = part.trim();
      if (p) dirs.push(p);
    }
  }
  if (extraDirs) {
    for (const p of extraDirs) {
      if (p) dirs.push(p);
    }
  }
  const unique: string[] = [];
  const seen = new Set<string>();
  for (const d of dirs) {
    const resolved = path.resolve(d);
    const k = resolved.toLowerCase();
    if (!seen.has(k) && fs.existsSync(resolved) && fs.statSync(resolved).isDirectory()) {
      seen.add(k);
      unique.push(resolved);
    }
  }
  return unique;
}

function buildPlaintextTailIndex(
  srcRoot: string,
  extraDirs?: string[],
  maxFiles = 15_000,
  timeBudgetMs = 8_000
): { fp128: Map<string, string>; fp64: Map<string, string>; scanned: number } {
  const fp128 = new Map<string, string>();
  const fp64 = new Map<string, string>();
  let scanned = 0;
  const deadline = Date.now() + timeBudgetMs;
  const skipAttachLower = path.resolve(srcRoot, "msg", "attach").toLowerCase();

  function walk(dir: string, depth: number) {
    if (scanned >= maxFiles || depth > 8 || Date.now() > deadline) return;
    if (path.resolve(dir).toLowerCase() === skipAttachLower) return;
    let entries: fs.Dirent[];
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch { return; }
    for (const entry of entries) {
      if (scanned >= maxFiles || Date.now() > deadline) return;
      const fullPath = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        walk(fullPath, depth + 1);
      } else {
        const ext = path.extname(entry.name).toLowerCase();
        if (!PLAINTEXT_IMAGE_EXTS.has(ext)) continue;
        scanned++;
        const fps = computePlaintextTailFingerprint(fullPath);
        if (!fps) continue;
        if (fps.fp128 && !fp128.has(fps.fp128)) fp128.set(fps.fp128, fullPath);
        if (!fp64.has(fps.fp64)) fp64.set(fps.fp64, fullPath);
      }
    }
  }

  for (const dir of getPlaintextSearchDirs(srcRoot, extraDirs)) {
    walk(dir, 0);
  }
  return { fp128, fp64, scanned };
}

function loadImageMap(mapPath: string = IMAGE_MAP_FILE): ImageMapFileData {
  try {
    if (!fs.existsSync(mapPath)) {
      return { version: 1, updatedAt: "", xorKey: null, entries: {} };
    }
    const stat = fs.statSync(mapPath);
    if (cachedImageMap && cachedImageMap.mtimeMs === stat.mtimeMs) {
      return cachedImageMap.data;
    }
    const parsed = JSON.parse(fs.readFileSync(mapPath, "utf-8"));
    const entries = parsed && typeof parsed.entries === "object" && parsed.entries !== null
      ? parsed.entries
      : {};
    const data: ImageMapFileData = {
      version: 1,
      updatedAt: String(parsed?.updatedAt || ""),
      xorKey: parseXorKeyValue(parsed?.xorKey),
      entries,
    };
    cachedImageMap = { mtimeMs: stat.mtimeMs, data };
    return data;
  } catch {
    return { version: 1, updatedAt: "", xorKey: null, entries: {} };
  }
}

function saveImageMapAtomic(data: ImageMapFileData, mapPath: string = IMAGE_MAP_FILE): void {
  try {
    fs.mkdirSync(path.dirname(mapPath), { recursive: true });
    const tmp = `${mapPath}.tmp.${process.pid}`;
    fs.writeFileSync(tmp, JSON.stringify(data, null, 2), "utf-8");
    fs.renameSync(tmp, mapPath);
    const stat = fs.statSync(mapPath);
    cachedImageMap = { mtimeMs: stat.mtimeMs, data };
  } catch {
    /* ignore write error */
  }
}

function normalizeRelPosix(srcRoot: string, targetPath: string): string {
  return path.relative(path.resolve(srcRoot), path.resolve(targetPath)).replace(/\\/g, "/");
}

export interface RebuildImageMapResult {
  scannedDat: number;
  scannedPlaintext: number;
  matchedCount: number;
  xorKey: number | null;
  mapPath: string;
}

export function rebuildImageMap(
  srcPath?: string,
  opts?: { extraDirs?: string[]; mapPath?: string; xorKey?: number | null }
): RebuildImageMapResult {
  const effectiveSrc = srcPath || getConfig().wechatDbSrcPath;
  const mapPath = opts?.mapPath || IMAGE_MAP_FILE;
  if (!effectiveSrc) {
    return { scannedDat: 0, scannedPlaintext: 0, matchedCount: 0, xorKey: null, mapPath };
  }

  const srcRoot = path.dirname(effectiveSrc);
  const attachBase = path.join(srcRoot, "msg", "attach");
  const xorKey =
    opts?.xorKey !== undefined
      ? opts.xorKey
      : loadKey()?.xor_key ?? getCachedDerivedXorKey(effectiveSrc);

  if (xorKey === null || !fs.existsSync(attachBase)) {
    return { scannedDat: 0, scannedPlaintext: 0, matchedCount: 0, xorKey, mapPath };
  }

  const index = buildPlaintextTailIndex(srcRoot, opts?.extraDirs);
  cachedPlaintextIndex = {
    srcRoot: path.resolve(srcRoot),
    builtAt: Date.now(),
    fp128: index.fp128,
    fp64: index.fp64,
  };

  const entries: Record<string, string> = {};
  let scannedDat = 0;
  const maxDat = 30_000;
  const datDeadline = Date.now() + 15_000;

  function scanDat(dir: string, depth: number) {
    if (scannedDat >= maxDat || depth > 6 || Date.now() > datDeadline) return;
    let items: fs.Dirent[];
    try { items = fs.readdirSync(dir, { withFileTypes: true }); } catch { return; }
    // Visit newest YYYY-MM subdirectories first
    items.sort((a, b) => b.name.localeCompare(a.name));
    for (const item of items) {
      if (scannedDat >= maxDat || Date.now() > datDeadline) return;
      const fullPath = path.join(dir, item.name);
      if (item.isDirectory()) {
        scanDat(fullPath, depth + 1);
      } else if (item.name.endsWith(".dat")) {
        scannedDat++;
        const fps = computeDatTailFingerprint(fullPath, xorKey!);
        if (!fps) continue;
        const matched =
          (fps.fp128 && index.fp128.get(fps.fp128)) ||
          (fps.fp64 && index.fp64.get(fps.fp64));
        if (matched) {
          entries[normalizeRelPosix(srcRoot, fullPath)] = matched;
        }
      }
    }
  }

  if (index.fp64.size > 0) {
    scanDat(attachBase, 0);
  }

  const mapData: ImageMapFileData = {
    version: 1,
    updatedAt: new Date().toISOString(),
    xorKey,
    entries,
  };
  saveImageMapAtomic(mapData, mapPath);

  return {
    scannedDat,
    scannedPlaintext: index.scanned,
    matchedCount: Object.keys(entries).length,
    xorKey,
    mapPath,
  };
}

export function lookupFallbackPlaintextImage(
  datPath: string,
  srcPath?: string,
  opts?: { extraDirs?: string[]; mapPath?: string; xorKey?: number | null }
): Buffer | null {
  const effectiveSrc = srcPath || getConfig().wechatDbSrcPath;
  if (!effectiveSrc) return null;

  const srcRoot = path.resolve(path.dirname(effectiveSrc));
  const mapPath = opts?.mapPath || IMAGE_MAP_FILE;
  const relKey = normalizeRelPosix(srcRoot, datPath);

  // 1. Check persisted image_map.json
  const mapData = loadImageMap(mapPath);
  const mappedTarget = mapData.entries[relKey];
  if (mappedTarget && fs.existsSync(mappedTarget)) {
    try {
      const buf = fs.readFileSync(mappedTarget);
      if (isValidImagePayload(buf)) return buf;
    } catch {
      /* fall through to live match */
    }
  }

  // 2. Live on-the-fly tail fingerprint match against cached plaintext index
  const xorKey =
    opts?.xorKey !== undefined
      ? opts.xorKey
      : loadKey()?.xor_key ?? mapData.xorKey ?? getCachedDerivedXorKey(effectiveSrc);
  if (xorKey === null) return null;

  const datFp = computeDatTailFingerprint(datPath, xorKey);
  if (!datFp) return null;

  const now = Date.now();
  if (
    !cachedPlaintextIndex ||
    cachedPlaintextIndex.srcRoot !== srcRoot ||
    now - cachedPlaintextIndex.builtAt > PLAINTEXT_INDEX_TTL_MS
  ) {
    const built = buildPlaintextTailIndex(srcRoot, opts?.extraDirs);
    cachedPlaintextIndex = {
      srcRoot,
      builtAt: now,
      fp128: built.fp128,
      fp64: built.fp64,
    };
  }

  const matchedPath =
    (datFp.fp128 && cachedPlaintextIndex.fp128.get(datFp.fp128)) ||
    (datFp.fp64 && cachedPlaintextIndex.fp64.get(datFp.fp64));
  if (!matchedPath || !fs.existsSync(matchedPath)) return null;

  try {
    const buf = fs.readFileSync(matchedPath);
    if (!isValidImagePayload(buf)) return null;
    mapData.entries[relKey] = matchedPath;
    mapData.xorKey = xorKey;
    mapData.updatedAt = new Date().toISOString();
    saveImageMapAtomic(mapData, mapPath);
    return buf;
  } catch {
    return null;
  }
}

export function getImageKeyStatus(): {
  available: boolean;
  key?: string;
  xor_key?: number | null;
  key_encoding?: string;
  scanning: boolean;
  mappedCount: number;
} {
  const key = loadKey();
  const mapData = loadImageMap();
  return {
    available: !!(key && key.key && key.key.length >= 16),
    key: key?.key,
    xor_key: key?.xor_key ?? getCachedDerivedXorKey(),
    key_encoding: key?.key_encoding,
    scanning: !!inFlightScan,
    mappedCount: Object.keys(mapData.entries).length,
  };
}
