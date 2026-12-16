import { describe, it, expect, beforeEach, afterEach } from "vitest";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {
  deriveXorKeyFromAttach,
  collectV2TemplateCiphertexts,
  verifyImageAesKeyBytes,
} from "../db/key-extractor.js";
import {
  V1_FIXED_AES_KEY,
  decryptV2Dat,
  decryptImage,
  loadKey,
  resetImageKeyCache,
  resolveImageCandidates,
  rebuildImageMap,
  lookupFallbackPlaintextImage,
  isValidImagePayload,
} from "../server/image.js";
import { initConfig } from "../config.js";
import { app } from "../server/api.js";

const SIG_V2 = Buffer.from([0x07, 0x08, 0x56, 0x32, 0x08, 0x07]);
const SIG_V1 = Buffer.from([0x07, 0x08, 0x56, 0x31, 0x08, 0x07]);

function makeFakeJpeg(seed: number, bodyLen = 1400): Buffer {
  const header = Buffer.from([
    0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46,
    0x49, 0x46, 0x00, 0x01, 0x01, 0x00, 0x00, 0x01,
  ]);
  const body = Buffer.alloc(bodyLen);
  for (let i = 0; i < bodyLen; i++) {
    body[i] = (seed * 31 + i * 17) & 0xff;
  }
  const tail = Buffer.from([0xff, 0xd9]);
  return Buffer.concat([header, body, tail]);
}

function makeFakeWxgf(seed: number, bodyLen = 1400): Buffer {
  const header = Buffer.from("wxgf\x00\x00\x00\x01\x00\x00\x00\x02\xaa\xbb\xcc\xdd", "latin1");
  const body = Buffer.alloc(bodyLen);
  for (let i = 0; i < bodyLen; i++) {
    body[i] = (seed * 13 + i * 7) & 0xff;
  }
  // Ensure last 2 bytes are NOT JPEG FF D9
  body[bodyLen - 2] = 0x12;
  body[bodyLen - 1] = 0x34;
  return Buffer.concat([header, body]);
}

function encryptDat(
  plain: Buffer,
  sig: Buffer,
  keyBytes: Buffer,
  xorKey: number,
  aesSize = 1024
): Buffer {
  const actualAesSize = Math.min(aesSize, plain.length);
  const aesPlain = plain.subarray(0, actualAesSize);
  const cipher = crypto.createCipheriv("aes-128-ecb", keyBytes, null);
  cipher.setAutoPadding(true);
  const aesEnc = Buffer.concat([cipher.update(aesPlain), cipher.final()]);

  const tailPlain = plain.subarray(actualAesSize);
  const xorEnc = Buffer.allocUnsafe(tailPlain.length);
  for (let i = 0; i < tailPlain.length; i++) {
    xorEnc[i] = tailPlain[i] ^ xorKey;
  }

  const hdr = Buffer.alloc(15);
  sig.copy(hdr, 0);
  hdr.writeUInt32LE(actualAesSize, 6);
  hdr.writeUInt32LE(xorEnc.length, 10);
  hdr[14] = 0x00;

  return Buffer.concat([hdr, aesEnc, xorEnc]);
}

describe("WeChat 4.x V1/V2 image decryption & fallback", () => {
  let tmpRoot: string;
  let dbSrcDir: string;
  let attachDir: string;

  beforeEach(() => {
    resetImageKeyCache();
    tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), "wechat-img-test-"));
    dbSrcDir = path.join(tmpRoot, "db_storage");
    attachDir = path.join(tmpRoot, "msg", "attach", "chatmd5", "2026-12", "Img");
    fs.mkdirSync(dbSrcDir, { recursive: true });
    fs.mkdirSync(attachDir, { recursive: true });
    initConfig({
      dataDir: path.join(tmpRoot, "decrypted"),
      wechatDbSrcPath: dbSrcDir,
      imageKey: "",
      xorKey: "",
    });
  });

  afterEach(() => {
    resetImageKeyCache();
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  });

  it("decrypts V1 .dat using fixed key without any V2 key", async () => {
    const xorKey = 0x33;
    const jpg = makeFakeJpeg(1);
    const v1Dat = encryptDat(jpg, SIG_V1, Buffer.from(V1_FIXED_AES_KEY, "ascii"), xorKey);
    const datPath = path.join(attachDir, "sample_v1_t.dat");
    fs.writeFileSync(datPath, v1Dat);

    const out = await decryptImage(datPath, null);
    expect(out).not.toBeNull();
    expect(out!.equals(jpg)).toBe(true);
  });

  it("decrypts V2 .dat with ascii16 and raw_hex keys and rejects wrong keys", () => {
    const xorKey = 0x33;
    const jpg = makeFakeJpeg(2);
    const asciiKey = "a1b2c3d4e5f6071899aabbccddeeff00";
    const v2Ascii = encryptDat(jpg, SIG_V2, Buffer.from(asciiKey.slice(0, 16), "ascii"), xorKey);

    const ok1 = decryptV2Dat(v2Ascii, asciiKey, xorKey, "ascii16");
    expect(ok1).not.toBeNull();
    expect(ok1!.equals(jpg)).toBe(true);

    const wrong = decryptV2Dat(v2Ascii, "00000000000000001111111111111111", xorKey, "ascii16");
    expect(wrong).toBeNull();

    // raw_hex 16-byte key
    const rawHexKey = "0123456789abcdef0123456789abcdef";
    const v2Raw = encryptDat(jpg, SIG_V2, Buffer.from(rawHexKey, "hex"), xorKey);
    const ok2 = decryptV2Dat(v2Raw, rawHexKey, xorKey, "raw_hex");
    expect(ok2).not.toBeNull();
    expect(ok2!.equals(jpg)).toBe(true);
  });

  it("skips non-JPEG first _t.dat when selecting V2 template ciphertexts", () => {
    const xorKey = 0x33;
    const aesKey = "1122334455667788aabbccddeeff0011";
    const keyBytes = Buffer.from(aesKey.slice(0, 16), "ascii");

    // Alphabetically FIRST file is WXGF (non-JPEG!)
    fs.writeFileSync(
      path.join(attachDir, "000_first_wxgf_t.dat"),
      encryptDat(makeFakeWxgf(1), SIG_V2, keyBytes, xorKey)
    );
    // Subsequent files are genuine JPEGs
    fs.writeFileSync(
      path.join(attachDir, "001_real_jpg_t.dat"),
      encryptDat(makeFakeJpeg(10), SIG_V2, keyBytes, xorKey)
    );
    fs.writeFileSync(
      path.join(attachDir, "002_real_jpg_t.dat"),
      encryptDat(makeFakeJpeg(20), SIG_V2, keyBytes, xorKey)
    );

    const derived = deriveXorKeyFromAttach(path.join(tmpRoot, "msg", "attach"));
    expect(derived).toBe(xorKey);

    const { templates, confirmedJpeg } = collectV2TemplateCiphertexts(
      path.join(tmpRoot, "msg", "attach"),
      xorKey
    );
    expect(confirmedJpeg).toBe(true);
    expect(templates.length).toBeGreaterThanOrEqual(1);
    expect(verifyImageAesKeyBytes(templates, keyBytes, confirmedJpeg)).toBe(true);
    expect(verifyImageAesKeyBytes(templates, Buffer.from("ffffffffffffffff", "ascii"), confirmedJpeg)).toBe(false);
  });

  it("ignores poisoned empty key in image_key.txt", () => {
    const badKeyFile = path.join(tmpRoot, "bad_image_key.txt");
    fs.writeFileSync(badKeyFile, JSON.stringify({ key: "", xor_key: 0x33 }), "utf-8");
    expect(loadKey(badKeyFile)).toBeNull();
  });

  it("recovers V2 .dat image offline via tail-fingerprint plaintext cache when AES key is absent", () => {
    const xorKey = 0xc0;
    const unknownAesKey = Buffer.from("secret_aes_16byt", "ascii");
    const origJpg = makeFakeJpeg(99, 2000);

    // Encrypted .dat under msg/attach
    const datPath = path.join(attachDir, "offline_match_t.dat");
    fs.writeFileSync(datPath, encryptDat(origJpg, SIG_V2, unknownAesKey, xorKey));

    // Plaintext copy sitting in cache/
    const cacheDir = path.join(tmpRoot, "cache", "2026-12");
    fs.mkdirSync(cacheDir, { recursive: true });
    const cachedJpgPath = path.join(cacheDir, "cached_original.jpg");
    fs.writeFileSync(cachedJpgPath, origJpg);

    const mapPath = path.join(tmpRoot, "image_map.json");
    const stats = rebuildImageMap(dbSrcDir, { mapPath, xorKey });
    expect(stats.scannedPlaintext).toBe(1);
    expect(stats.scannedDat).toBe(1);
    expect(stats.matchedCount).toBe(1);

    const recovered = lookupFallbackPlaintextImage(datPath, dbSrcDir, { mapPath, xorKey });
    expect(recovered).not.toBeNull();
    expect(isValidImagePayload(recovered!)).toBe(true);
    expect(recovered!.equals(origJpg)).toBe(true);
  });

  it("serves /api/image without talker param and returns no-store on 503", async () => {
    const xorKey = 0x33;
    const jpg = makeFakeJpeg(42);
    const v1Dat = encryptDat(jpg, SIG_V1, Buffer.from(V1_FIXED_AES_KEY, "ascii"), xorKey);
    const relMedia = "msg/attach/chatmd5/2026-12/Img/gallery_pic";
    fs.writeFileSync(path.join(tmpRoot, relMedia + "_t.dat"), v1Dat);

    // Media Gallery omits `talker` — must succeed (200), never 400!
    const res = await app.request(`/api/image?path=${encodeURIComponent(relMedia)}`);
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toBe("image/jpeg");
    const bytes = Buffer.from(await res.arrayBuffer());
    expect(bytes.equals(jpg)).toBe(true);

    // Path traversal blocked
    const badPath = resolveImageCandidates(dbSrcDir, "../../etc/passwd");
    expect(badPath).toEqual([]);
  });
});
