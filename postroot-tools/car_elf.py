#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通过 SSH 从车机 ELF 动态符号表解析函数入口（300.12 等新固件用）。

车机上没有 python/readelf/nm，只能借用 busybox dd/gzip/base64/strings：
  1. 读 ELF header / program header / section header（几十字节~几 KB）
  2. 用 strings -t d 在 .dynstr 里精确找到目标符号名的偏移（只回传命中的几行）
  3. gzip 压缩下载 .dynsym（首次约 0.3~1.4 MB），缓存到本地 cache/
  4. 由 .dynsym 的 st_name 匹配得到 st_value，经 PT_LOAD 换算成文件偏移

每次调用按车机上文件的 `size:mtime` 做缓存键，OTA 换库后会自动重新解析。
"""
import os
import re
import json
import gzip
import base64
import struct
import hashlib

ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(ROOT, "cache")
import car_ssh  # noqa: E402


def _cache_name(path, fp=""):
    h = hashlib.sha1(("%s|%s" % (path, fp)).encode()).hexdigest()[:16]
    base = re.sub(r"[^A-Za-z0-9_.]", "_", os.path.basename(path))[-40:]
    return os.path.join(CACHE_DIR, base + "-" + h)


def _ensure_cache_dir():
    os.makedirs(CACHE_DIR, exist_ok=True)


def _sh_quote(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


def fingerprint(path):
    """车机上文件的 size:mtime（同步单次 ssh）。"""
    ok, o, e = car_ssh.ssh_ok("stat -c '%%s:%%Y' %s 2>/dev/null" % _sh_quote(path), timeout=30)
    if not ok or ":" not in (o or ""):
        raise RuntimeError("读取车机文件信息失败 %s: %s" % (path, (e or o).strip()))
    return o.strip()


def _read_ranges_remote(path, ranges):
    """一次 ssh 读取多个 (offset, length)，返回 [bytes, ...]。"""
    cmds = []
    for i, (off, ln) in enumerate(ranges):
        cmds.append(
            "printf 'R%d '; dd if=%s iflag=skip_bytes,count_bytes skip=%d count=%d bs=1 2>/dev/null "
            "| gzip -1 | base64 | tr -d '\\n'; echo" % (i, _sh_quote(path), off, ln))
    script = "; ".join(cmds)
    ok, o, e = car_ssh.ssh(script, timeout=240)
    if ok != 0:
        raise RuntimeError("读取车机数据失败 %s: %s" % (path, e or o))
    out = {}
    for line in (o or "").splitlines():
        m = re.match(r"^R(\d+)\s+(\S*)\s*$", line.strip())
        if not m:
            continue
        i = int(m.group(1))
        raw = base64.b64decode(m.group(2))
        out[i] = gzip.decompress(raw) if raw else b""
    res = []
    for i, (off, ln) in enumerate(ranges):
        if i not in out:
            raise RuntimeError("车机读取返回缺少段 %d（%s @%d）: %s" % (i, path, off, (o or "")[:200]))
        res.append(out[i])
    return res


def read_at(path, off, length, fp=None):
    """读取车机上某文件的一段字节（不缓存）。"""
    return _read_ranges_remote(path, [(int(off), int(length))])[0]


def load_meta(path, fp=None):
    """解析并缓存 ELF 头 / PT_LOAD / 关键 section 信息。"""
    _ensure_cache_dir()
    fp = fp or fingerprint(path)
    key = _cache_name(path, fp)
    mf = key + ".meta.json"
    if os.path.exists(mf):
        try:
            return json.load(open(mf, encoding="utf-8"))
        except Exception:
            pass

    hdr = _read_ranges_remote(path, [(0, 64)])[0]
    if hdr[:4] != b"\x7fELF" or hdr[4] != 2 or hdr[5] != 1:
        raise RuntimeError("%s 不是 ELF64 little-endian" % path)
    e_phoff = struct.unpack_from("<Q", hdr, 32)[0]
    e_shoff = struct.unpack_from("<Q", hdr, 40)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", hdr, 54)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", hdr, 58)

    ranges = [(e_phoff, e_phentsize * e_phnum),
              (e_shoff, e_shentsize * e_shnum)]
    phraw, shraw = _read_ranges_remote(path, ranges)
    phdrs = []
    for i in range(e_phnum):
        p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = \
            struct.unpack_from("<IIQQQQQQ", phraw, i * e_phentsize)
        if p_type == 1:  # PT_LOAD
            phdrs.append({"offset": p_offset, "vaddr": p_vaddr, "filesz": p_filesz,
                          "memsz": p_memsz, "flags": p_flags})
    shdrs = []
    for i in range(e_shnum):
        vals = struct.unpack_from("<IIQQQQIIQQ", shraw, i * e_shentsize)
        shdrs.append(vals)
    shstr_off, shstr_size = shdrs[e_shstrndx][4], shdrs[e_shstrndx][5]
    shstr = _read_ranges_remote(path, [(shstr_off, shstr_size)])[0]
    sections = {}
    for vals in shdrs:
        name_off, typ, flags, addr, off, size, link, info, align, entsize = vals
        end = shstr.find(b"\0", name_off)
        name = shstr[name_off:end].decode("ascii", "ignore") if end >= 0 else ""
        if name in (".dynsym", ".dynstr", ".symtab", ".strtab"):
            sections[name] = {"offset": off, "size": size, "entsize": entsize,
                              "link": link, "addr": addr}
    meta = {"path": path, "fp": fp, "phdrs": phdrs, "sections": sections}
    with open(mf, "w", encoding="utf-8") as f:
        json.dump(meta, f)
    return meta


def _parse_dynsym(path, fp, meta):
    """读取并缓存 .dynsym（压缩传输）→ list of (st_name, st_value, st_size, st_info, st_shndx)。"""
    _ensure_cache_dir()
    key = _cache_name(path, fp)
    rawf = key + ".dynsym.bin"
    if os.path.exists(rawf):
        raw = open(rawf, "rb").read()
    else:
        sec = meta["sections"].get(".dynsym")
        if not sec:
            raise RuntimeError("%s 没有 .dynsym 段" % path)
        raw = _read_ranges_remote(path, [(sec["offset"], sec["size"])])[0]
        with open(rawf, "wb") as f:
            f.write(raw)
    entsize = meta["sections"][".dynsym"].get("entsize") or 24
    syms = []
    for off in range(0, len(raw) - entsize + 1, entsize):
        st_name, st_info, st_other, st_shndx, st_value, st_size = \
            struct.unpack_from("<IBBHQQ", raw, off)
        syms.append((st_name, st_value, st_size, st_info, st_shndx))
    return syms


def _vaddr_to_offset(meta, vaddr):
    for seg in meta["phdrs"]:
        if seg["vaddr"] <= vaddr < seg["vaddr"] + seg["filesz"]:
            return seg["offset"] + (vaddr - seg["vaddr"])
    return None


def lookup(path, names, fp=None):
    """解析若干符号，返回 {name: {"value","size","offset","info"}}（找不到的值为 None）。"""
    fp = fp or fingerprint(path)
    meta = load_meta(path, fp)
    dynstr = meta["sections"].get(".dynstr")
    if not dynstr:
        raise RuntimeError("%s 没有 .dynstr 段" % path)
    names = sorted(set(names))
    # 在车机上用 strings -t d 精确找目标符号名在 .dynstr 里的偏移（只回传命中的行）
    pat = "|".join(re.escape(n) for n in names)
    cmd = ("dd if=%s iflag=skip_bytes,count_bytes skip=%d count=%d bs=1 2>/dev/null "
           "| strings -t d -n 4 | grep -E ' (%s)$'"
           % (_sh_quote(path), dynstr["offset"], dynstr["size"], pat))
    rc, o, e = car_ssh.ssh(cmd, timeout=240)
    name_off = {}
    for line in (o or "").splitlines():
        m = re.match(r"^\s*(\d+)\s+(\S+)\s*$", line)
        if m and m.group(2) in names:
            name_off[m.group(2)] = int(m.group(1))
    syms = _parse_dynsym(path, fp, meta)
    # st_name 等于 name_off；可能有多个同 name 的条目（版本符号等），优先 FUNC 且有值
    by_name = {}
    for nm, noff in name_off.items():
        cands = [s for s in syms if s[0] == noff and s[1] != 0]
        if not cands:
            continue
        cands.sort(key=lambda s: (0 if (s[3] & 0xf) == 2 else 1, 0 if (s[3] >> 4) == 1 else 1))
        st_name, st_value, st_size, st_info, st_shndx = cands[0]
        off = _vaddr_to_offset(meta, st_value)
        if off is None:
            continue
        by_name[nm] = {"value": st_value, "size": st_size, "offset": off,
                       "info": st_info, "shndx": st_shndx}
    return {n: by_name.get(n) for n in names}


def hexdump_region(path, off, length, fp=None):
    return read_at(path, off, length, fp).hex()
