import ctypes
import json
import os
import re
import struct
import sys
from collections import Counter

V1_FIXED_AES_KEY = b"cfcd208495d565ef"
SIG_V2 = b"\x07\x08V2\x08\x07"
SIG_V1 = b"\x07\x08V1\x08\x07"


def _is_valid_jpeg_start(dec: bytes) -> bool:
    if len(dec) < 4 or dec[:3] != b"\xff\xd8\xff":
        return False
    m = dec[3]
    return (0xE0 <= m <= 0xEF) or m in (0xDB, 0xC0, 0xC2, 0xFE)


def _is_valid_image_start(dec: bytes) -> bool:
    if len(dec) < 4:
        return False
    return (
        _is_valid_jpeg_start(dec)
        or dec[:4] == b"\x89PNG"
        or dec[:4] == b"RIFF"
        or dec[:4] == b"GIF8"
        or dec[:4] == b"wxgf"
        or dec[:2] == b"BM"
    )


def _resolve_attach_dir() -> str:
    attach_base = os.environ.get("WECHAT_ATTACH_DIR", "").strip()
    if attach_base and os.path.isdir(attach_base):
        return attach_base
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env")
    if os.path.isfile(env_path):
        try:
            with open(env_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("WECHAT_DB_SRC_PATH="):
                        src_db = line.split("=", 1)[1].strip().strip('"').strip("'")
                        cand = os.path.join(os.path.dirname(src_db), "msg", "attach")
                        if os.path.isdir(cand):
                            return cand
        except OSError:
            pass
    return ""


def decrypt_v2_dat(dat_path, aes_key=None, xor_key=0xD5):
    from Crypto.Cipher import AES

    with open(dat_path, "rb") as f:
        data = f.read()

    if len(data) < 15:
        return None

    sig = data[:6]
    if sig not in (SIG_V2, SIG_V1):
        return None

    aes_size = struct.unpack_from("<I", data, 6)[0]
    xor_size = struct.unpack_from("<I", data, 10)[0]
    file_data = data[15:]

    if sig == SIG_V1:
        key_bytes = V1_FIXED_AES_KEY
    else:
        if not aes_key:
            return None
        if isinstance(aes_key, str):
            aes_key = aes_key.strip()[:16].encode("ascii")
        if len(aes_key) < 16:
            return None
        key_bytes = aes_key[:16]

    aligned_sizes = []
    pkcs7_aligned = aes_size + (16 - (aes_size % 16))
    if pkcs7_aligned <= len(file_data):
        aligned_sizes.append(pkcs7_aligned)
    if aes_size > 0 and aes_size % 16 == 0 and aes_size <= len(file_data) and aes_size != pkcs7_aligned:
        aligned_sizes.append(aes_size)

    for aligned_aes_size in aligned_sizes:
        remaining = file_data[aligned_aes_size:]
        if len(remaining) < xor_size:
            continue
        aes_part = file_data[:aligned_aes_size]
        try:
            cipher = AES.new(key_bytes, AES.MODE_ECB)
            dec_raw = cipher.decrypt(aes_part)
            pad_len = dec_raw[-1]
            if 0 < pad_len <= 16 and all(b == pad_len for b in dec_raw[-pad_len:]):
                dec_aes = dec_raw[:-pad_len]
            else:
                dec_aes = dec_raw
        except (ValueError, KeyError):
            continue

        if not _is_valid_image_start(dec_aes):
            continue

        raw_len = len(remaining) - xor_size
        raw_data = remaining[:raw_len]
        xor_data = remaining[raw_len:]
        eff_xor = xor_key
        if dec_aes[:3] == b"\xff\xd8\xff" and len(xor_data) >= 2:
            if (xor_data[-2] ^ eff_xor) != 0xFF or (xor_data[-1] ^ eff_xor) != 0xD9:
                k0 = xor_data[-2] ^ 0xFF
                k1 = xor_data[-1] ^ 0xD9
                if k0 == k1:
                    eff_xor = k0
        dec_xor = bytes(b ^ eff_xor for b in xor_data)
        decrypted = dec_aes + raw_data + dec_xor

        fmt = "bin"
        if decrypted[:3] == b"\xff\xd8\xff":
            fmt = "jpg"
        elif decrypted[:4] == b"\x89PNG":
            fmt = "png"
        elif decrypted[:4] == b"RIFF":
            fmt = "webp"
        elif decrypted[:3] == b"GIF":
            fmt = "gif"
        elif decrypted[:4] == b"wxgf":
            fmt = "wxgf"
        return {"data": decrypted, "format": fmt}

    return None


def get_xor_key(attach_base):
    votes = Counter()
    visited = 0
    for root, _dirs, files in os.walk(attach_base):
        for fn in files:
            if not fn.endswith("_t.dat"):
                continue
            visited += 1
            if visited > 1500:
                break
            try:
                p = os.path.join(root, fn)
                sz = os.path.getsize(p)
                if sz < 2:
                    continue
                with open(p, "rb") as f:
                    hdr = f.read(min(15, sz))
                    if len(hdr) >= 15 and hdr[:6] in (SIG_V2, SIG_V1):
                        xor_sz = struct.unpack_from("<I", hdr, 10)[0]
                        if xor_sz < 2:
                            continue
                    f.seek(sz - 2)
                    tail = f.read(2)
                k0 = tail[0] ^ 0xFF
                k1 = tail[1] ^ 0xD9
                if k0 == k1:
                    votes[k0] += 1
                    if sum(votes.values()) >= 60:
                        break
            except OSError:
                pass
        if sum(votes.values()) >= 60 or visited > 1500:
            break

    if not votes:
        return None
    return votes.most_common(1)[0][0]


def get_template_ciphertexts(attach_base, xor_key):
    jpeg_templates = []
    seen = set()
    fallback_templates = []
    visited = 0

    for root, _dirs, files in os.walk(attach_base):
        ordered = [f for f in files if f.endswith("_t.dat")] + [
            f for f in files if f.endswith(".dat") and not f.endswith("_t.dat")
        ]
        for fn in ordered:
            visited += 1
            if visited > 600 or len(jpeg_templates) >= 3:
                break
            try:
                p = os.path.join(root, fn)
                sz = os.path.getsize(p)
                if sz < 0x1F:
                    continue
                with open(p, "rb") as f:
                    hdr = f.read(0x1F)
                    if hdr[:6] != SIG_V2:
                        continue
                    xor_sz = struct.unpack_from("<I", hdr, 10)[0]
                    ct = hdr[0x0F:0x1F]
                    if len(fallback_templates) < 3:
                        fallback_templates.append(ct)
                    if xor_sz >= 2:
                        f.seek(sz - 2)
                        tail = f.read(2)
                        if (tail[0] ^ xor_key) == 0xFF and (tail[1] ^ xor_key) == 0xD9:
                            if ct not in seen:
                                seen.add(ct)
                                jpeg_templates.append(ct)
            except OSError:
                pass
        if visited > 600 or len(jpeg_templates) >= 3:
            break

    if jpeg_templates:
        return jpeg_templates, True
    return fallback_templates, False


def verify_aes_key(templates, key_bytes, confirmed_jpeg=True):
    from Crypto.Cipher import AES

    if len(key_bytes) != 16 or not templates:
        return False
    try:
        cipher = AES.new(key_bytes, AES.MODE_ECB)
        for ct in templates:
            dec = cipher.decrypt(ct)
            ok = _is_valid_jpeg_start(dec) if confirmed_jpeg else _is_valid_image_start(dec)
            if not ok:
                return False
        return True
    except Exception:
        return False


def find_v2_key():
    import psutil

    attach_base = _resolve_attach_dir()
    if not attach_base:
        return None, "WECHAT_ATTACH_DIR not set and not found via .env"

    xor_key = get_xor_key(attach_base)
    if xor_key is None:
        return None, "Cannot determine XOR key from _t.dat files"

    templates, confirmed_jpeg = get_template_ciphertexts(attach_base, xor_key)
    if not templates:
        return None, "No V2 template .dat found"

    pids = []
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        if (p.info.get("name") or "").lower() != "weixin.exe":
            continue
        mem = p.info["memory_info"].rss if p.info.get("memory_info") else 0
        pids.append((mem, p.info["pid"]))
    pids.sort(reverse=True)
    if not pids:
        return None, "WeChat process not found"

    PROCESS_VM_READ = 0x0010
    PROCESS_QUERY_INFORMATION = 0x0400

    class MBI(ctypes.Structure):
        _fields_ = [
            ("BaseAddress", ctypes.c_void_p),
            ("AllocationBase", ctypes.c_void_p),
            ("AllocationProtect", ctypes.c_ulong),
            ("RegionSize", ctypes.c_size_t),
            ("State", ctypes.c_ulong),
            ("Protect", ctypes.c_ulong),
            ("Type", ctypes.c_ulong),
        ]

    kernel32 = ctypes.windll.kernel32
    hex32_re = re.compile(rb"(?<![0-9a-fA-F])[0-9a-fA-F]{32}(?![0-9a-fA-F])")
    seen_ascii = set()
    seen_raw = set()

    for _mem, pid in pids[:4]:
        handle = kernel32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
        if not handle:
            continue
        try:
            mbi = MBI()
            addr = 0x10000
            regions = []
            while addr < 0x7FFFFFFFFFFF:
                res = kernel32.VirtualQueryEx(handle, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi))
                if res == 0:
                    break
                if (
                    mbi.State == 0x1000
                    and not (mbi.Protect & 0x100)
                    and not (mbi.Protect & 0x01)
                    and 0 < mbi.RegionSize <= 80 * 1024 * 1024
                ):
                    is_priv_rw = (mbi.Type == 0x20000 and mbi.Protect == 0x04)
                    regions.append((0 if is_priv_rw else 1, mbi.BaseAddress, mbi.RegionSize))
                nxt = (mbi.BaseAddress or 0) + mbi.RegionSize
                if nxt <= addr:
                    break
                addr = nxt

            regions.sort(key=lambda item: item[0])
            for _prio, base, size in regions:
                buf = (ctypes.c_ubyte * size)()
                bytes_read = ctypes.c_size_t()
                if not kernel32.ReadProcessMemory(handle, ctypes.c_void_p(base), buf, size, ctypes.byref(bytes_read)):
                    continue
                if bytes_read.value < 32:
                    continue
                data = bytes(buf[: bytes_read.value])
                for m in hex32_re.finditer(data):
                    raw_match = m.group(0)
                    k16 = raw_match[:16]
                    if k16 not in seen_ascii:
                        seen_ascii.add(k16)
                        if verify_aes_key(templates, k16, confirmed_jpeg):
                            key_str = raw_match.decode("ascii")
                            res_obj = {"key": key_str, "xor_key": xor_key, "key_encoding": "ascii16"}
                            key_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "image_key.txt")
                            with open(key_file, "w", encoding="utf-8") as f:
                                json.dump(res_obj, f)
                            return res_obj, None
                    raw16 = bytes.fromhex(raw_match.decode("ascii"))
                    if raw16 not in seen_raw:
                        seen_raw.add(raw16)
                        if verify_aes_key(templates, raw16, confirmed_jpeg):
                            key_str = raw_match.decode("ascii").lower()
                            res_obj = {"key": key_str, "xor_key": xor_key, "key_encoding": "raw_hex"}
                            key_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "image_key.txt")
                            with open(key_file, "w", encoding="utf-8") as f:
                                json.dump(res_obj, f)
                            return res_obj, None
        finally:
            kernel32.CloseHandle(handle)

    return None, "AES key not found in WeChat memory"


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python decrypt_image.py <command>")
        print("Commands: find-key, decrypt <dat_path>")
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "find-key":
        result, err = find_v2_key()
        if result:
            print(json.dumps(result))
        else:
            print(f"Error: {err}", file=sys.stderr)
            sys.exit(1)
    elif cmd == "decrypt":
        if len(sys.argv) < 3:
            print("Usage: python decrypt_image.py decrypt <dat_path> [key] [xor_key]")
            sys.exit(1)
        dat_path = sys.argv[2]
        key = sys.argv[3] if len(sys.argv) > 3 else None
        xor_key = int(sys.argv[4]) if len(sys.argv) > 4 else 0xD5

        key_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "image_key.txt")
        if not key and os.path.exists(key_file):
            with open(key_file, encoding="utf-8") as f:
                kd = json.load(f)
                key = kd.get("key")
                xor_key = kd.get("xor_key", 0xD5)

        result = decrypt_v2_dat(dat_path, key, xor_key)
        if result:
            sys.stdout.buffer.write(result["data"])
        else:
            print("Decrypt failed", file=sys.stderr)
            sys.exit(1)
