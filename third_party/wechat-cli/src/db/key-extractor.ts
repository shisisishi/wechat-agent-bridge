import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { verifyKey } from "./db-decrypt.js";
import {
  findWechatPids,
  openProcess,
  closeProcess,
  enumRegions,
  readMemory,
  type MemRegion,
} from "../win/memory-reader.js";

const CONFIG_CIPHER_NAME = Buffer.from("com.Tencent.WCDB.Config.Cipher", "ascii");
const CONFIG_XOR_MASK = Buffer.from(
  "d2c7442458020000004889442450488b450048844c2448488944254048584c24",
  "hex"
);
const MAX_USER_ADDRESS = 0x0000800000000000n;
const CONFIG_BLOB_MAX = 1024;

interface DbFileInfo {
  rel: string;
  path: string;
  salt: string;
  page1: Buffer;
  size: number;
}

function collectDbFiles(dbDir: string): DbFileInfo[] {
  const results: DbFileInfo[] = [];
  function scan(dir: string) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const fullPath = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        scan(fullPath);
      } else if (entry.name.endsWith(".db") && !entry.name.endsWith("-wal") && !entry.name.endsWith("-shm")) {
        const size = fs.statSync(fullPath).size;
        if (size < 4096) continue;
        const page1 = Buffer.alloc(4096);
        const fd = fs.openSync(fullPath, "r");
        fs.readSync(fd, page1, 0, 4096, 0);
        fs.closeSync(fd);
        const salt = page1.subarray(0, 16).toString("hex");
        results.push({ rel: path.relative(dbDir, fullPath), path: fullPath, salt, page1, size });
      }
    }
  }
  scan(dbDir);
  return results;
}

function tryMatchHexKey(
  hexStr: string,
  saltToDbs: Map<string, DbFileInfo[]>,
  keyMap: Map<string, string>,
  remainingSalts: Set<string>
): boolean {
  const hexLen = hexStr.length;

  const attempt = (encKeyHex: string, saltHex: string): boolean => {
    if (!remainingSalts.has(saltHex)) return false;
    const encKey = Buffer.from(encKeyHex, "hex");
    const dbs = saltToDbs.get(saltHex);
    if (!dbs) return false;
    if (verifyKey(encKey, dbs[0].page1)) {
      keyMap.set(saltHex, encKeyHex);
      remainingSalts.delete(saltHex);
      return true;
    }
    return false;
  };

  if (hexLen === 96) {
    return attempt(hexStr.substring(0, 64), hexStr.substring(64));
  } else if (hexLen === 64 && remainingSalts.size > 0) {
    const encKey = Buffer.from(hexStr, "hex");
    for (const [saltHex, dbs] of saltToDbs) {
      if (!remainingSalts.has(saltHex)) continue;
      if (verifyKey(encKey, dbs[0].page1)) {
        keyMap.set(saltHex, hexStr);
        remainingSalts.delete(saltHex);
        return true;
      }
    }
  } else if (hexLen > 96 && hexLen % 2 === 0) {
    return attempt(hexStr.substring(0, 64), hexStr.substring(hexLen - 32));
  }
  return false;
}

function crossVerify(
  saltToDbs: Map<string, DbFileInfo[]>,
  keyMap: Map<string, string>
): void {
  const missing = new Set([...saltToDbs.keys()].filter((s) => !keyMap.has(s)));
  if (missing.size === 0 || keyMap.size === 0) return;

  const knownKeys = [...keyMap.values()];
  for (const saltHex of missing) {
    const dbs = saltToDbs.get(saltHex);
    if (!dbs) continue;
    for (const keyHex of knownKeys) {
      if (verifyKey(Buffer.from(keyHex, "hex"), dbs[0].page1)) {
        keyMap.set(saltHex, keyHex);
        break;
      }
    }
  }
}

function probable32ByteKey(buf: Buffer): boolean {
  if (buf.length !== 32) return false;
  const uniq = new Set<number>();
  for (let i = 0; i < buf.length; i++) uniq.add(buf[i]);
  return uniq.size >= 15;
}

function xorRepeat(data: Buffer, mask: Buffer): Buffer {
  const out = Buffer.allocUnsafe(data.length);
  for (let i = 0; i < data.length; i++) {
    out[i] = data[i] ^ mask[i % mask.length];
  }
  return out;
}

function extractConfigCipherCandidates(blob: Buffer): Array<[string, string | null]> {
  if (!blob.length || blob.length > CONFIG_BLOB_MAX) return [];
  const decoded = xorRepeat(blob, CONFIG_XOR_MASK).toString("latin1");
  const re = /[xX]'([0-9a-fA-F]{64,192})'/g;
  const out: Array<[string, string | null]> = [];
  const seen = new Set<string>();

  let m: RegExpExecArray | null;
  while ((m = re.exec(decoded)) !== null) {
    const run = m[1].toLowerCase();
    const starts = new Set<number>([0]);
    if (run.length > 96) {
      for (let s = 0; s <= run.length - 64; s += 32) starts.add(s);
      starts.add(run.length - 64);
    }
    for (const start of starts) {
      if (start < 0 || start + 64 > run.length) continue;
      const encKeyHex = run.substring(start, start + 64);
      const encKey = Buffer.from(encKeyHex, "hex");
      if (!probable32ByteKey(encKey)) continue;
      const embeddedSalt = start + 96 <= run.length ? run.substring(start + 64, start + 96) : null;
      const k = `${encKeyHex}:${embeddedSalt || ""}`;
      if (!seen.has(k)) {
        seen.add(k);
        out.push([encKeyHex, embeddedSalt]);
      }
    }
  }
  return out;
}

function findBytesInRegions(handle: any, regions: MemRegion[], needle: Buffer): Set<bigint> {
  const addresses = new Set<bigint>();
  const overlap = Math.max(0, needle.length - 1);
  const chunkSize = 2 * 1024 * 1024;

  for (const { base, size } of regions) {
    let offset = 0n;
    let tail = Buffer.alloc(0);
    let tailBase = base;

    while (offset < size) {
      const rem = size - offset;
      const curSize = rem < BigInt(chunkSize) ? rem : BigInt(chunkSize);
      const chunk = readMemory(handle, base + offset, curSize);
      const dataBase = tail.length > 0 ? tailBase : base + offset;
      const data = chunk ? (tail.length > 0 ? Buffer.concat([tail, chunk]) : chunk) : tail;

      if (data.length >= needle.length) {
        let pos = data.indexOf(needle);
        while (pos >= 0) {
          addresses.add(dataBase + BigInt(pos));
          pos = data.indexOf(needle, pos + 1);
        }
        if (overlap > 0 && chunk) {
          tail = Buffer.from(data.subarray(Math.max(0, data.length - overlap)));
          tailBase = dataBase + BigInt(Math.max(0, data.length - tail.length));
        } else {
          tail = Buffer.alloc(0);
          tailBase = base + offset + curSize;
        }
      } else {
        tail = Buffer.alloc(0);
        tailBase = base + offset + curSize;
      }
      offset += curSize;
    }
  }
  return addresses;
}

function scanConfigCipher(
  handle: any,
  regions: MemRegion[],
  saltToDbs: Map<string, DbFileInfo[]>,
  keyMap: Map<string, string>,
  remainingSalts: Set<string>,
  details: string[]
): number {
  if (remainingSalts.size === 0) return 0;

  const needleAddrs = findBytesInRegions(handle, regions, CONFIG_CIPHER_NAME);
  if (needleAddrs.size === 0) return 0;
  details.push(`  Config.Cipher 扫描: 找到 ${needleAddrs.size} 个名称匹配`);

  const patterns: Buffer[] = [];
  for (const addr of needleAddrs) {
    const p = Buffer.alloc(16);
    p.writeBigUInt64LE(addr, 0);
    p.writeBigUInt64LE(BigInt(CONFIG_CIPHER_NAME.length), 8);
    patterns.push(p);
  }

  const seenCandidates = new Set<string>();
  let matchedCount = 0;

  for (const { base, size } of regions) {
    if (remainingSalts.size === 0) break;
    const data = readMemory(handle, base, size);
    if (!data) continue;

    for (const pattern of patterns) {
      let pos = data.indexOf(pattern);
      while (pos >= 0 && remainingSalts.size > 0) {
        const qaddr = base + BigInt(pos);
        if (qaddr >= 0x10n) {
          const node = readMemory(handle, qaddr - 0x10n, 0x50n);
          if (node && node.length >= 0x40) {
            const namePtr = node.readBigUInt64LE(0x10);
            const nameLen = node.readBigUInt64LE(0x18);
            const configPtr = node.readBigUInt64LE(0x28);
            if (
              needleAddrs.has(namePtr) &&
              nameLen === BigInt(CONFIG_CIPHER_NAME.length) &&
              configPtr >= 0x10000n &&
              configPtr < MAX_USER_ADDRESS
            ) {
              const obj = readMemory(handle, configPtr + 0x88n, 0x28n);
              if (obj && obj.length >= 0x18) {
                const dataPtr = obj.readBigUInt64LE(0x08);
                const dataLen = obj.readBigUInt64LE(0x10);
                if (
                  dataLen > 0n &&
                  dataLen <= BigInt(CONFIG_BLOB_MAX) &&
                  dataPtr >= 0x10000n &&
                  dataPtr < MAX_USER_ADDRESS
                ) {
                  const blob = readMemory(handle, dataPtr, dataLen);
                  if (blob && BigInt(blob.length) === dataLen) {
                    for (const [encKeyHex, embeddedSalt] of extractConfigCipherCandidates(blob)) {
                      const ck = `${encKeyHex}:${embeddedSalt || ""}`;
                      if (seenCandidates.has(ck)) continue;
                      seenCandidates.add(ck);

                      const encKey = Buffer.from(encKeyHex, "hex");
                      const targetSalts =
                        embeddedSalt && remainingSalts.has(embeddedSalt)
                          ? [embeddedSalt]
                          : [...remainingSalts];
                      for (const saltHex of targetSalts) {
                        if (!remainingSalts.has(saltHex)) continue;
                        const dbs = saltToDbs.get(saltHex);
                        if (dbs && verifyKey(encKey, dbs[0].page1)) {
                          keyMap.set(saltHex, encKeyHex);
                          remainingSalts.delete(saltHex);
                          matchedCount++;
                          break;
                        }
                      }
                    }
                  }
                }
              }
            }
          }
        }
        pos = data.indexOf(pattern, pos + 1);
      }
    }
  }

  if (matchedCount > 0) {
    details.push(`  Config.Cipher 命中 ${matchedCount} 个 salt (候选=${seenCandidates.size})`);
  }
  return matchedCount;
}

export interface ExtractDbKeysResult {
  keys: Record<string, unknown>;
  details: string[];
}

export function extractDbKeys(dbDir: string): ExtractDbKeysResult {
  const details: string[] = [];

  const dbFiles = collectDbFiles(dbDir);
  const saltToDbs = new Map<string, DbFileInfo[]>();
  for (const db of dbFiles) {
    if (!saltToDbs.has(db.salt)) saltToDbs.set(db.salt, []);
    saltToDbs.get(db.salt)!.push(db);
  }

  details.push(`找到 ${dbFiles.length} 个数据库, ${saltToDbs.size} 个不同的 salt`);

  const pids = findWechatPids();
  if (pids.length === 0) {
    details.push("Weixin.exe 未运行，请先启动微信");
    return { keys: {}, details };
  }

  const keyMap = new Map<string, string>();
  const remainingSalts = new Set(saltToDbs.keys());
  const hexRe = /x'([0-9a-fA-F]{64,192})'/g;

  for (const { pid, memKb } of pids) {
    details.push(`扫描 PID=${pid} (${Math.round(memKb / 1024)}MB)`);
    const handle = openProcess(pid);
    if (!handle) continue;

    try {
      const regions = enumRegions(handle);
      let totalMb = 0;
      for (const r of regions) totalMb += Number(r.size) / 1048576;
      details.push(`  ${regions.length} regions, ${Math.round(totalMb)}MB`);

      // Prefer Windows WeChat 4.1+ Config.Cipher XOR scanner first
      scanConfigCipher(handle, regions, saltToDbs, keyMap, remainingSalts, details);

      // Fallback to raw x'<hex>' scan for older 4.0 / 4.1.9 builds
      for (let i = 0; i < regions.length && remainingSalts.size > 0; i++) {
        const data = readMemory(handle, regions[i].base, regions[i].size);
        if (!data) continue;

        const text = data.toString("latin1");
        hexRe.lastIndex = 0;
        let match: RegExpExecArray | null;
        while ((match = hexRe.exec(text)) !== null && remainingSalts.size > 0) {
          tryMatchHexKey(match[1], saltToDbs, keyMap, remainingSalts);
        }
      }
    } finally {
      closeProcess(handle);
    }

    if (remainingSalts.size === 0) {
      details.push("所有密钥已找到");
      break;
    }
  }

  crossVerify(saltToDbs, keyMap);

  const keys: Record<string, unknown> = {};
  for (const db of dbFiles) {
    if (keyMap.has(db.salt)) {
      keys[db.rel] = {
        enc_key: keyMap.get(db.salt),
        salt: db.salt,
        size_mb: Math.round(db.size / 1048576 * 10) / 10,
      };
    } else {
      details.push(`MISSING: ${db.rel}`);
    }
  }
  keys["_db_dir"] = dbDir;

  details.push(`结果: ${keyMap.size}/${saltToDbs.size} salts 找到密钥`);

  return { keys, details };
}

const SIG_V2 = Buffer.from([0x07, 0x08, 0x56, 0x32, 0x08, 0x07]);
const SIG_V1 = Buffer.from([0x07, 0x08, 0x56, 0x31, 0x08, 0x07]);
const MEM_PRIVATE = 0x20000;
const PAGE_READWRITE = 0x04;

function isValidJpegStart(dec: Buffer): boolean {
  if (dec.length < 4) return false;
  if (dec[0] !== 0xff || dec[1] !== 0xd8 || dec[2] !== 0xff) return false;
  const marker = dec[3];
  return (
    (marker >= 0xe0 && marker <= 0xef) ||
    marker === 0xdb ||
    marker === 0xc0 ||
    marker === 0xc2 ||
    marker === 0xfe
  );
}

function isRecognizedImageStart(dec: Buffer): boolean {
  if (dec.length < 4) return false;
  if (isValidJpegStart(dec)) return true;
  if (dec[0] === 0x89 && dec[1] === 0x50 && dec[2] === 0x4e && dec[3] === 0x47) return true; // PNG
  if (dec[0] === 0x47 && dec[1] === 0x49 && dec[2] === 0x46 && dec[3] === 0x38) return true; // GIF8
  if (dec[0] === 0x52 && dec[1] === 0x49 && dec[2] === 0x46 && dec[3] === 0x46) return true; // RIFF/WebP
  if (dec[0] === 0x77 && dec[1] === 0x78 && dec[2] === 0x67 && dec[3] === 0x66) return true; // wxgf
  if (dec[0] === 0x42 && dec[1] === 0x4d) return true; // BMP
  return false;
}

export function verifyImageAesKeyBytes(
  templates: Buffer[],
  keyBytes: Buffer,
  confirmedJpeg: boolean
): boolean {
  if (keyBytes.length !== 16 || templates.length === 0) return false;
  try {
    for (const ciphertext of templates) {
      const decipher = crypto.createDecipheriv("aes-128-ecb", keyBytes, null);
      decipher.setAutoPadding(false);
      const dec = Buffer.concat([decipher.update(ciphertext), decipher.final()]);
      const ok = confirmedJpeg ? isValidJpegStart(dec) : isRecognizedImageStart(dec);
      if (!ok) return false;
    }
    return true;
  } catch {
    return false;
  }
}

function readDatHeaderAndTail(fullPath: string): {
  size: number;
  header: Buffer;
  tail2: Buffer;
} | null {
  let fd: number | null = null;
  try {
    const stat = fs.statSync(fullPath);
    if (!stat.isFile() || stat.size < 2) return null;
    fd = fs.openSync(fullPath, "r");
    const hdrLen = Math.min(31, stat.size);
    const header = Buffer.allocUnsafe(hdrLen);
    const r1 = fs.readSync(fd, header, 0, hdrLen, 0);
    const tail2 = Buffer.allocUnsafe(2);
    const r2 = fs.readSync(fd, tail2, 0, 2, stat.size - 2);
    if (r1 < hdrLen || r2 < 2) return null;
    return { size: stat.size, header, tail2 };
  } catch {
    return null;
  } finally {
    if (fd !== null) {
      try { fs.closeSync(fd); } catch { /* ignore */ }
    }
  }
}

export function deriveXorKeyFromAttach(attachBase: string): number | null {
  if (!attachBase || !fs.existsSync(attachBase)) return null;
  const thumbVotes = new Map<number, number>();
  const otherVotes = new Map<number, number>();
  let thumbSampled = 0;
  let otherSampled = 0;
  let filesVisited = 0;

  function sampleFile(fullPath: string, isThumb: boolean) {
    const info = readDatHeaderAndTail(fullPath);
    if (!info) return;
    if (info.header.length >= 15) {
      const sig = info.header.subarray(0, 6);
      if (sig.equals(SIG_V2) || sig.equals(SIG_V1)) {
        const xorSize = info.header.readUInt32LE(10);
        if (xorSize < 2) return;
      }
    }
    const xorFF = info.tail2[0] ^ 0xff;
    const xorD9 = info.tail2[1] ^ 0xd9;
    if (xorFF !== xorD9) return;
    const target = isThumb ? thumbVotes : otherVotes;
    target.set(xorFF, (target.get(xorFF) || 0) + 1);
    if (isThumb) thumbSampled++;
    else otherSampled++;
  }

  function scan(dir: string, depth: number) {
    if (thumbSampled >= 60 || filesVisited >= 1500 || depth > 5) return;
    let entries: fs.Dirent[];
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch { return; }
    for (const entry of entries) {
      if (thumbSampled >= 60 || filesVisited >= 1500) return;
      const fullPath = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        scan(fullPath, depth + 1);
      } else if (entry.name.endsWith("_t.dat")) {
        filesVisited++;
        sampleFile(fullPath, true);
      } else if (entry.name.endsWith(".dat") && otherSampled < 40) {
        filesVisited++;
        sampleFile(fullPath, false);
      }
    }
  }

  scan(attachBase, 0);
  const chosen = thumbSampled >= 3 || otherSampled === 0 ? thumbVotes : otherVotes;
  if (chosen.size === 0) {
    const merged = thumbVotes.size > 0 ? thumbVotes : otherVotes;
    if (merged.size === 0) return null;
    let bestKey: number | null = null;
    let bestCount = 0;
    for (const [k, count] of merged) {
      if (count > bestCount) { bestCount = count; bestKey = k; }
    }
    return bestKey;
  }

  let bestKey: number | null = null;
  let bestCount = 0;
  for (const [k, count] of chosen) {
    if (count > bestCount) { bestCount = count; bestKey = k; }
  }
  return bestKey;
}

export function collectV2TemplateCiphertexts(
  attachBase: string,
  xorKey: number
): { templates: Buffer[]; confirmedJpeg: boolean } {
  if (!attachBase || !fs.existsSync(attachBase)) {
    return { templates: [], confirmedJpeg: false };
  }

  const jpegDistinct: Buffer[] = [];
  const jpegSeenHex = new Set<string>();
  const jpegAll: Buffer[] = [];
  const fallbackAny: Buffer[] = [];
  let visited = 0;

  function inspectFile(fullPath: string) {
    const info = readDatHeaderAndTail(fullPath);
    if (!info || info.header.length < 31) return;
    if (!info.header.subarray(0, 6).equals(SIG_V2)) return;
    const aesSize = info.header.readUInt32LE(6);
    const xorSize = info.header.readUInt32LE(10);
    if (aesSize < 16) return;

    const ct = Buffer.from(info.header.subarray(15, 31));
    const ctHex = ct.toString("hex");
    if (fallbackAny.length < 3) {
      fallbackAny.push(ct);
    }

    if (xorSize >= 2 && (info.tail2[0] ^ xorKey) === 0xff && (info.tail2[1] ^ xorKey) === 0xd9) {
      if (jpegAll.length < 3) jpegAll.push(ct);
      if (!jpegSeenHex.has(ctHex)) {
        jpegSeenHex.add(ctHex);
        jpegDistinct.push(ct);
      }
    }
  }

  function scan(dir: string, depth: number) {
    if (jpegDistinct.length >= 3 || visited >= 600 || depth > 5) return;
    let entries: fs.Dirent[];
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch { return; }
    // Prefer _t.dat files in this directory first
    const thumbs: string[] = [];
    const others: string[] = [];
    const subdirs: string[] = [];
    for (const entry of entries) {
      const fullPath = path.join(dir, entry.name);
      if (entry.isDirectory()) subdirs.push(fullPath);
      else if (entry.name.endsWith("_t.dat")) thumbs.push(fullPath);
      else if (entry.name.endsWith(".dat")) others.push(fullPath);
    }
    for (const fp of thumbs) {
      if (jpegDistinct.length >= 3 || visited >= 600) return;
      visited++;
      inspectFile(fp);
    }
    for (const fp of others) {
      if (jpegDistinct.length >= 3 || visited >= 600) return;
      visited++;
      inspectFile(fp);
    }
    for (const sub of subdirs) {
      if (jpegDistinct.length >= 3 || visited >= 600) return;
      scan(sub, depth + 1);
    }
  }

  scan(attachBase, 0);

  if (jpegDistinct.length > 0) {
    return { templates: jpegDistinct.slice(0, 3), confirmedJpeg: true };
  }
  if (jpegAll.length > 0) {
    return { templates: jpegAll.slice(0, 3), confirmedJpeg: true };
  }
  return { templates: fallbackAny.slice(0, 3), confirmedJpeg: false };
}

export interface ExtractImageKeyResult {
  key: string;
  xor_key: number;
  key_encoding?: "ascii16" | "raw_hex";
}

export function extractImageKey(attachBase: string): ExtractImageKeyResult | null {
  const xorKey = deriveXorKeyFromAttach(attachBase);
  if (xorKey === null) return null;

  const { templates, confirmedJpeg } = collectV2TemplateCiphertexts(attachBase, xorKey);
  if (templates.length === 0) return null;

  const pids = findWechatPids().slice(0, 4);
  if (pids.length === 0) return null;

  const lowerHex32Re = /(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])/g;
  const anyHex32Re = /(?<![0-9a-fA-F])[0-9a-fA-F]{32}(?![0-9a-fA-F])/g;
  const alnum16Re = /(?<![a-zA-Z0-9])[a-z0-9]{16}(?![a-zA-Z0-9])/g;
  const utf16Hex32Re = /(?:[0-9a-fA-F]\x00){32}/g;

  const seenAscii = new Set<string>();
  const seenRaw = new Set<string>();

  const testAscii = (fullKey: string): ExtractImageKeyResult | null => {
    const k16 = fullKey.substring(0, 16);
    if (seenAscii.has(k16)) return null;
    seenAscii.add(k16);
    if (verifyImageAesKeyBytes(templates, Buffer.from(k16, "ascii"), confirmedJpeg)) {
      return { key: fullKey, xor_key: xorKey, key_encoding: "ascii16" };
    }
    return null;
  };

  const testRawHex = (hex32: string): ExtractImageKeyResult | null => {
    const norm = hex32.toLowerCase();
    if (seenRaw.has(norm)) return null;
    seenRaw.add(norm);
    const raw = Buffer.from(norm, "hex");
    if (raw.length === 16 && verifyImageAesKeyBytes(templates, raw, confirmedJpeg)) {
      return { key: norm, xor_key: xorKey, key_encoding: "raw_hex" };
    }
    return null;
  };

  // Pass 1: Fast heap pass (MEM_PRIVATE + PAGE_READWRITE, lowercase 32-hex)
  for (const { pid } of pids) {
    const handle = openProcess(pid);
    if (!handle) continue;
    try {
      const regions = enumRegions(handle);
      const fastRegions = regions.filter(
        (r) =>
          (r.type === undefined || r.type === MEM_PRIVATE) &&
          (r.protect === undefined || r.protect === PAGE_READWRITE)
      );
      for (const { base, size } of fastRegions) {
        const data = readMemory(handle, base, size);
        if (!data) continue;
        const text = data.toString("latin1");
        lowerHex32Re.lastIndex = 0;
        let m: RegExpExecArray | null;
        while ((m = lowerHex32Re.exec(text)) !== null) {
          const hit = testAscii(m[0]);
          if (hit) return hit;
        }
      }
    } finally {
      closeProcess(handle);
    }
  }

  // Pass 2: Thorough fallback across all readable regions & encodings
  for (const { pid } of pids) {
    const handle = openProcess(pid);
    if (!handle) continue;
    try {
      const regions = enumRegions(handle);
      for (const { base, size } of regions) {
        const data = readMemory(handle, base, size);
        if (!data) continue;
        const text = data.toString("latin1");

        anyHex32Re.lastIndex = 0;
        let m: RegExpExecArray | null;
        while ((m = anyHex32Re.exec(text)) !== null) {
          const s = m[0];
          const hitA = testAscii(s) || testAscii(s.toLowerCase());
          if (hitA) return hitA;
          const hitR = testRawHex(s);
          if (hitR) return hitR;
        }

        alnum16Re.lastIndex = 0;
        while ((m = alnum16Re.exec(text)) !== null) {
          const hit = testAscii(m[0]);
          if (hit) return hit;
        }

        utf16Hex32Re.lastIndex = 0;
        while ((m = utf16Hex32Re.exec(text)) !== null) {
          let decoded = "";
          for (let i = 0; i < m[0].length; i += 2) decoded += m[0][i];
          const hit = testAscii(decoded) || testAscii(decoded.toLowerCase()) || testRawHex(decoded);
          if (hit) return hit;
        }
      }
    } finally {
      closeProcess(handle);
    }
  }

  return null;
}
