#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tesla INFOZ 车机远程桌面控制工具（零第三方依赖，复用 car_ssh.py）。

架构：
  - 车机侧：使用原厂自带 /usr/bin/x11vnc 仅监听 127.0.0.1:<remote_port>；
    触摸事件写入经独立 SSH 管道 `exec dd bs=24 iflag=fullblock > /dev/input/touch`
    写入标准 Linux MT Type B 24 字节 struct input_event（不依赖缺失的 evemu-event）。
  - Mac 侧：纯 Python 3 标准库 asyncio 提供双接入端：
      1) 内置 HTML5 Web 远程桌面：http://127.0.0.1:6080（支持电脑/手机触屏）
      2) 原生 VNC 代理：          vnc://127.0.0.1:5900（macOS 屏幕共享 / TigerVNC）
"""
import os
import sys
import json
import time
import zlib
import base64
import signal
import socket
import struct
import shutil
import hashlib
import argparse
import asyncio
import webbrowser
import subprocess
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import car_ssh  # noqa: E402

WEB_HTML_PATH = os.path.join(ROOT, "car_vnc_web.html")
REMOTE_PID_FILE = "/tmp/car-vnc-x11vnc.pid"
REMOTE_LOG_FILE = "/tmp/car-vnc-x11vnc.log"
REMOTE_TOUCH_DEV = "/dev/input/touch"
REMOTE_CHECK_PARK = "/opt/games/usr/appstore/bin/appstore-ctl.sh"
REMOTE_X11VNC = "/usr/bin/x11vnc"

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# Linux input_event constants (x86_64: 24 bytes = <qqHHi)
EV_SYN = 0
SYN_REPORT = 0
EV_KEY = 1
BTN_TOUCH = 330
EV_ABS = 3
ABS_MT_SLOT = 47
ABS_MT_TOUCH_MAJOR = 48
ABS_MT_POSITION_X = 53
ABS_MT_POSITION_Y = 54
ABS_MT_TRACKING_ID = 57
ABS_MT_PRESSURE = 58

# Allowed RFB encodings when forwarding SetEncodings from native VNC clients
_STANDARD_ENCODINGS = {0, 1, 2, 5, 6, 7, 16, -223, -239, -232}


def _log(msg):
    print(msg, flush=True)


def _ssh_base_args(host, port, user, key):
    known_hosts = "NUL" if os.name == "nt" else "/dev/null"
    return [
        car_ssh._ssh_exe(),
        "-i", key,
        "-p", str(port),
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=" + known_hosts,
        "-o", "IdentitiesOnly=yes",
        "-o", "ConnectTimeout=8",
        "-o", "BatchMode=yes",
        "-o", "LogLevel=ERROR",
        "-o", "ControlMaster=no",
        "-o", "ControlPath=none",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=3",
    ]


def _pick_free_port(host="127.0.0.1"):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


def _check_port_available(host, port):
    """Check whether a local TCP host:port can be bound before touching the car."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((host, int(port)))
        return True, ""
    except OSError as exc:
        return False, str(exc)


def pack_input_event(ev_type, ev_code, ev_value):
    """Pack one 24-byte Linux x86_64 struct input_event."""
    return struct.pack("<qqHHi", 0, 0, ev_type, ev_code, ev_value)


def filter_encodings(encodings):
    """Keep standard RFB pixel encodings, JPEG/compress levels, and safe pseudo-encodings."""
    out = []
    for e in encodings:
        if (
            e in _STANDARD_ENCODINGS
            or (-32 <= e <= -23)
            or (-256 <= e <= -247)
        ):
            out.append(e)
    if not out:
        out = [0]
    return out


def encode_png_rgbx(width, height, rgbx_bytes):
    """Minimal pure-stdlib RGBX -> RGB PNG encoder."""
    expected = width * height * 4
    if len(rgbx_bytes) < expected:
        raise ValueError("RGBX buffer too short: %d < %d" % (len(rgbx_bytes), expected))

    stride = width * 4
    rows = bytearray()
    mv = memoryview(rgbx_bytes)
    for y in range(height):
        rows.append(0)  # filter type None
        row = mv[y * stride:(y + 1) * stride]
        rgb = bytearray(width * 3)
        rgb[0::3] = row[0::4]
        rgb[1::3] = row[1::4]
        rgb[2::3] = row[2::4]
        rows.extend(rgb)

    def chunk(ctype, data):
        crc = zlib.crc32(ctype)
        crc = zlib.crc32(data, crc) & 0xffffffff
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 6)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def ws_accept_key(client_key):
    digest = hashlib.sha1((client_key.strip() + WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def ws_build_frame(opcode, payload):
    """Build an unmasked server-to-client RFC 6455 WebSocket frame."""
    header = bytearray([0x80 | (opcode & 0x0f)])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack(">H", length))
    else:
        header.append(127)
        header.extend(struct.pack(">Q", length))
    return bytes(header) + payload


async def ws_read_frame(reader):
    """Read one (possibly fragmented) RFC 6455 WebSocket frame.

    Returns (opcode, payload_bytes) or None on EOF.
    """
    fragments = []
    first_opcode = None
    while True:
        try:
            hdr = await reader.readexactly(2)
        except asyncio.IncompleteReadError:
            return None
        b0, b1 = hdr[0], hdr[1]
        fin = bool(b0 & 0x80)
        opcode = b0 & 0x0f
        masked = bool(b1 & 0x80)
        length = b1 & 0x7f
        if length == 126:
            length = struct.unpack(">H", await reader.readexactly(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", await reader.readexactly(8))[0]
        mask_key = await reader.readexactly(4) if masked else None
        payload = await reader.readexactly(length) if length else b""
        if masked and payload:
            arr = bytearray(payload)
            mk = mask_key
            for i in range(len(arr)):
                arr[i] ^= mk[i & 3]
            payload = bytes(arr)

        if opcode >= 0x8:
            # Control frame (may interleave with fragmented data frames)
            return opcode, payload

        if first_opcode is None:
            first_opcode = opcode
        fragments.append(payload)
        if fin:
            return first_opcode, b"".join(fragments)


def parse_rfb_client_header_size(msg_type):
    """Return fixed message length for fixed-size RFB client-to-server messages, else None."""
    fixed = {
        0: 20,   # SetPixelFormat
        3: 10,   # FramebufferUpdateRequest
        4: 8,    # KeyEvent
        5: 6,    # PointerEvent
        150: 10, # EnableContinuousUpdates
    }
    return fixed.get(msg_type)


class TouchInjector:
    """Injects Linux MT Type B touch events to /dev/input/touch over a persistent SSH dd pipe."""

    def __init__(
        self,
        fb_width=1920,
        fb_height=1200,
        touch_max_x=1920,
        touch_max_y=1200,
        view_only=False,
        hard_locked=False,
        move_interval=0.016,
    ):
        self.fb_width = int(fb_width)
        self.fb_height = int(fb_height)
        self.touch_max_x = int(touch_max_x)
        self.touch_max_y = int(touch_max_y)
        self.view_only = bool(view_only or hard_locked)
        self.hard_locked = bool(hard_locked)
        self.move_interval = float(move_interval)

        self.tracking_id = 0
        self.finger_down = False
        self._last_pos = None
        self._last_up_pos = None
        self._last_move_ts = 0.0

        self._proc = None
        self._lock = asyncio.Lock()
        self._closed = False

    def is_locked(self):
        return self.hard_locked or self.view_only

    def set_fb_size(self, w, h):
        if w > 0 and h > 0:
            self.fb_width = int(w)
            self.fb_height = int(h)

    def scale_clamp(self, x, y):
        if self.fb_width > 0 and self.fb_width != self.touch_max_x:
            tx = int(round(x * (self.touch_max_x / float(self.fb_width))))
        else:
            tx = int(round(x))
        if self.fb_height > 0 and self.fb_height != self.touch_max_y:
            ty = int(round(y * (self.touch_max_y / float(self.fb_height))))
        else:
            ty = int(round(y))
        tx = max(0, min(self.touch_max_x, tx))
        ty = max(0, min(self.touch_max_y, ty))
        return tx, ty

    def encode_syn(self):
        return pack_input_event(EV_SYN, SYN_REPORT, 0)

    def encode_down(self, x, y):
        tx, ty = self.scale_clamp(x, y)
        self.tracking_id = 1 if self.tracking_id >= 65535 else self.tracking_id + 1
        events = [
            pack_input_event(EV_ABS, ABS_MT_SLOT, 0),
            pack_input_event(EV_ABS, ABS_MT_TRACKING_ID, self.tracking_id),
            pack_input_event(EV_ABS, ABS_MT_POSITION_X, tx),
            pack_input_event(EV_ABS, ABS_MT_POSITION_Y, ty),
            pack_input_event(EV_ABS, ABS_MT_TOUCH_MAJOR, 32),
            pack_input_event(EV_ABS, ABS_MT_PRESSURE, 500),
            pack_input_event(EV_KEY, BTN_TOUCH, 1),
            pack_input_event(EV_SYN, SYN_REPORT, 0),
        ]
        # Avoid Linux evdev dedup when pressing the exact same coordinates as last release
        if self._last_up_pos == (tx, ty):
            y_nudge = ty - 1 if ty >= self.touch_max_y else ty + 1
            events.extend([
                pack_input_event(EV_ABS, ABS_MT_POSITION_Y, y_nudge),
                pack_input_event(EV_SYN, SYN_REPORT, 0),
                pack_input_event(EV_ABS, ABS_MT_POSITION_Y, ty),
                pack_input_event(EV_SYN, SYN_REPORT, 0),
            ])
        self.finger_down = True
        self._last_pos = (tx, ty)
        self._last_move_ts = time.monotonic()
        return b"".join(events)

    def encode_move(self, x, y, force=False):
        if not self.finger_down:
            return b""
        tx, ty = self.scale_clamp(x, y)
        if not force and self._last_pos == (tx, ty):
            return b""
        now = time.monotonic()
        if not force and (now - self._last_move_ts) < self.move_interval:
            return b""
        self._last_pos = (tx, ty)
        self._last_move_ts = now
        return b"".join([
            pack_input_event(EV_ABS, ABS_MT_SLOT, 0),
            pack_input_event(EV_ABS, ABS_MT_POSITION_X, tx),
            pack_input_event(EV_ABS, ABS_MT_POSITION_Y, ty),
            pack_input_event(EV_ABS, ABS_MT_PRESSURE, 500),
            pack_input_event(EV_SYN, SYN_REPORT, 0),
        ])

    def encode_up(self):
        if not self.finger_down:
            return b""
        self._last_up_pos = self._last_pos
        self._last_pos = None
        self.finger_down = False
        return b"".join([
            pack_input_event(EV_ABS, ABS_MT_SLOT, 0),
            pack_input_event(EV_ABS, ABS_MT_TRACKING_ID, -1),
            pack_input_event(EV_KEY, BTN_TOUCH, 0),
            pack_input_event(EV_SYN, SYN_REPORT, 0),
        ])

    async def _ensure_pipe(self):
        if self._proc is not None and self._proc.returncode is None and self._proc.stdin is not None:
            return
        host, port, user, key = car_ssh.ssh_paths()
        if not os.path.exists(key):
            raise RuntimeError("找不到 SSH 私钥：%s" % key)
        remote_cmd = "exec dd bs=24 iflag=fullblock > %s 2>/dev/null" % REMOTE_TOUCH_DEV
        args = _ssh_base_args(host, port, user, key) + ["%s@%s" % (user, host), remote_cmd]
        self._proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )

    async def _write_locked(self, data):
        if not data or self._closed:
            return
        for attempt in range(2):
            try:
                await self._ensure_pipe()
                assert self._proc is not None and self._proc.stdin is not None
                self._proc.stdin.write(data)
                await self._proc.stdin.drain()
                return
            except (BrokenPipeError, ConnectionResetError, OSError, asyncio.CancelledError) as exc:
                if isinstance(exc, asyncio.CancelledError):
                    raise
                await self._drop_pipe_locked()
                if attempt == 1:
                    _log("[touch] 写入失败，已放弃本次事件: %s" % exc)

    async def _drop_pipe_locked(self):
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin and not proc.stdin.is_closing():
                proc.stdin.close()
        except Exception:
            pass
        if proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    async def send_syn_probe(self):
        """Send a harmless 24-byte (EV_SYN, SYN_REPORT, 0) packet to verify the touch pipe."""
        async with self._lock:
            await self._write_locked(self.encode_syn())

    async def down(self, x, y):
        if self.is_locked():
            return
        async with self._lock:
            data = self.encode_down(x, y)
            await self._write_locked(data)

    async def move(self, x, y, force=False):
        if self.is_locked():
            return
        async with self._lock:
            data = self.encode_move(x, y, force=force)
            await self._write_locked(data)

    async def up(self):
        async with self._lock:
            data = self.encode_up()
            await self._write_locked(data)

    async def ensure_up(self):
        if self.finger_down:
            await self.up()

    async def scroll(self, x, y, dy):
        if self.is_locked() or self.finger_down or dy == 0:
            return
        tx, ty = self.scale_clamp(x, y)
        # Positive dy (wheel down) -> drag finger up to reveal lower content
        delta = -120 if dy > 0 else 120
        target_y = max(0, min(self.touch_max_y, ty + delta))
        if target_y == ty:
            return
        steps = 5
        await self.down(tx, ty)
        try:
            for i in range(1, steps + 1):
                await asyncio.sleep(0.012)
                ny = int(round(ty + (target_y - ty) * (i / float(steps))))
                await self.move(tx, ny, force=True)
        finally:
            await self.up()

    async def close(self):
        async with self._lock:
            if self.finger_down and not self._closed:
                try:
                    data = self.encode_up()
                    if self._proc and self._proc.returncode is None and self._proc.stdin:
                        self._proc.stdin.write(data)
                        await self._proc.stdin.drain()
                except Exception:
                    pass
            self._closed = True
            await self._drop_pipe_locked()


class CarVncManager:
    """Manages remote x11vnc lifecycle and local SSH port forwarding."""

    def __init__(self, remote_port=5900, wait_ms=25):
        self.remote_port = int(remote_port)
        self.wait_ms = int(wait_ms)
        self.local_upstream_port = None
        self._tunnel_proc = None

    def check_ssh(self):
        ok, out, err = car_ssh.ssh_ok("echo __CAR_VNC_OK__", timeout=15)
        return ok and "__CAR_VNC_OK__" in out, err

    def check_park(self):
        rc, out, err = car_ssh.ssh(
            "/bin/bash %s check-park 2>&1" % REMOTE_CHECK_PARK, timeout=15
        )
        label = (out or err or "").strip().splitlines()
        summary = label[-1].strip() if label else ("rc=%d" % rc)
        return rc == 0, summary

    def get_resolution(self):
        rc, out, _ = car_ssh.ssh(
            "DISPLAY=:0 xwininfo -root 2>/dev/null | "
            "awk '/Width:/{w=$2} /Height:/{h=$2} END{if(w&&h) print w\"x\"h}'",
            timeout=15,
        )
        if rc == 0:
            line = out.strip()
            if "x" in line:
                parts = line.split("x", 1)
                try:
                    return int(parts[0]), int(parts[1])
                except ValueError:
                    pass
        return 1920, 1200

    def remote_status(self):
        cmd = (
            "pid=''; running=0; cmdline=''; "
            "if [ -f {pidf} ]; then "
            "  pid=$(cat {pidf} 2>/dev/null); "
            "  if [ -n \"$pid\" ] && kill -0 \"$pid\" 2>/dev/null; then "
            "    cmdline=$(tr '\\0' ' ' < /proc/$pid/cmdline 2>/dev/null); "
            "    case \"$cmdline\" in *x11vnc*) running=1;; esac; "
            "  fi; "
            "fi; "
            "stray=$(ps -eo pid,comm,args 2>/dev/null | awk -v skip=\"$pid\" '$2 == \"x11vnc\" && $1 != skip' | head -n 3); "
            "echo \"PID=$pid\"; echo \"RUNNING=$running\"; echo \"CMDLINE=$cmdline\"; "
            "echo \"STRAY=$stray\""
        ).format(pidf=REMOTE_PID_FILE)
        rc, out, err = car_ssh.ssh(cmd, timeout=15)
        info = {"ok": rc == 0, "pid": "", "running": False, "cmdline": "", "stray": "", "err": err}
        for line in out.splitlines():
            if line.startswith("PID="):
                info["pid"] = line[4:].strip()
            elif line.startswith("RUNNING="):
                info["running"] = line[8:].strip() == "1"
            elif line.startswith("CMDLINE="):
                info["cmdline"] = line[8:].strip()
            elif line.startswith("STRAY="):
                info["stray"] = line[6:].strip()
        return info

    def stop_remote(self, force_pattern=False):
        extra = ""
        if force_pattern:
            extra = (
                "for p in $(ps -eo pid,comm,args 2>/dev/null | "
                "awk '$2 == \"x11vnc\" && /-rfbport {port}/ && /-display :0/ {{print $1}}'); do "
                "  kill \"$p\" 2>/dev/null || true; "
                "done; "
            ).format(port=self.remote_port)
        cmd = (
            "if [ -f {pidf} ]; then "
            "  pid=$(cat {pidf} 2>/dev/null); "
            "  if [ -n \"$pid\" ] && [ -r \"/proc/$pid/cmdline\" ]; then "
            "    case \"$(tr '\\0' ' ' < /proc/$pid/cmdline 2>/dev/null)\" in "
            "      *x11vnc*) "
            "        kill \"$pid\" 2>/dev/null || true; "
            "        i=0; while [ $i -lt 15 ] && kill -0 \"$pid\" 2>/dev/null; do sleep 0.1; i=$((i+1)); done; "
            "        kill -9 \"$pid\" 2>/dev/null || true; "
            "      ;; "
            "    esac; "
            "  fi; "
            "  rm -f {pidf}; "
            "fi; "
            "{extra}"
            "rm -f {logf}; "
            "echo __STOP_OK__"
        ).format(pidf=REMOTE_PID_FILE, logf=REMOTE_LOG_FILE, extra=extra)
        ok, out, err = car_ssh.ssh_ok(cmd, timeout=20)
        return ok and "__STOP_OK__" in out, err

    def start_remote(self, view_only=False):
        self.stop_remote(force_pattern=False)
        args = [
            REMOTE_X11VNC,
            "-display", ":0",
            "-localhost",
            "-noipv6",
            "-rfbport", str(self.remote_port),
            "-forever",
            "-shared",
            "-nopw",
            "-nowf",
            "-noshm",
            "-noxdamage",
            "-cursor", "none",
            "-threads",
            "-wait", str(self.wait_ms),
            "-defer", str(self.wait_ms),
            "-nodragging",
        ]
        if view_only:
            args.append("-viewonly")
        cmd_str = " ".join(args)
        shell_cmd = (
            "nohup {cmd} </dev/null >{logf} 2>&1 & "
            "pid=$!; echo \"$pid\" > {pidf}; "
            "sleep 0.4; "
            "if kill -0 \"$pid\" 2>/dev/null; then "
            "  echo \"__START_OK__:$pid\"; "
            "else "
            "  echo \"__START_FAIL__\"; tail -n 30 {logf} 2>/dev/null || true; exit 1; "
            "fi"
        ).format(cmd=cmd_str, logf=REMOTE_LOG_FILE, pidf=REMOTE_PID_FILE)
        ok, out, err = car_ssh.ssh_ok(shell_cmd, timeout=20)
        if not ok or "__START_OK__:" not in out:
            detail = (out + "\n" + err).strip()
            raise RuntimeError("车机 x11vnc 启动失败:\n%s" % detail)
        return out.split("__START_OK__:", 1)[1].strip().splitlines()[0]

    async def start_tunnel(self):
        host, port, user, key = car_ssh.ssh_paths()
        if not os.path.exists(key):
            raise RuntimeError("找不到 SSH 私钥：%s" % key)
        local_port = _pick_free_port("127.0.0.1")
        args = _ssh_base_args(host, port, user, key) + [
            "-o", "ExitOnForwardFailure=yes",
            "-N",
            "-L", "127.0.0.1:%d:127.0.0.1:%d" % (local_port, self.remote_port),
            "%s@%s" % (user, host),
        ]
        self._tunnel_proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        self.local_upstream_port = local_port

        deadline = time.monotonic() + 12.0
        last_err = ""
        while time.monotonic() < deadline:
            if self._tunnel_proc.returncode is not None:
                stderr_data = b""
                if self._tunnel_proc.stderr:
                    try:
                        stderr_data = await self._tunnel_proc.stderr.read()
                    except Exception:
                        pass
                raise RuntimeError(
                    "SSH 隧道提前退出 (rc=%s): %s"
                    % (self._tunnel_proc.returncode, stderr_data.decode("utf-8", "replace").strip())
                )
            try:
                r, w = await asyncio.wait_for(
                    asyncio.open_connection("127.0.0.1", local_port), timeout=1.5
                )
                try:
                    banner = await asyncio.wait_for(r.readexactly(12), timeout=1.5)
                    if banner.startswith(b"RFB "):
                        return local_port
                    last_err = "意外 banner: %r" % (banner,)
                finally:
                    w.close()
                    try:
                        await w.wait_closed()
                    except Exception:
                        pass
            except Exception as exc:
                last_err = str(exc)
            await asyncio.sleep(0.25)

        await self.stop_tunnel()
        raise RuntimeError("等待车机 x11vnc 隧道就绪超时: %s" % last_err)

    async def stop_tunnel(self):
        proc = self._tunnel_proc
        self._tunnel_proc = None
        self.local_upstream_port = None
        if proc is None:
            return
        if proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    async def stop_all(self):
        await self.stop_tunnel()
        ok, err = await asyncio.to_thread(self.stop_remote, False)
        if not ok:
            _log("[warn] 停止车机 x11vnc 失败: %s" % err)


class RfbClient:
    """Minimal async RFB 3.8 client speaking 32-bit RGBX with persistent Zlib + CopyRect + Raw."""

    def __init__(self, host, port, on_rect=None, on_init=None, on_close=None):
        self.host = host
        self.port = int(port)
        self.on_rect = on_rect
        self.on_init = on_init
        self.on_close = on_close

        self.fb_width = 0
        self.fb_height = 0
        self.reader = None
        self.writer = None
        self._write_lock = asyncio.Lock()
        self._task = None
        self._closed = False
        self._zobj = zlib.decompressobj()
        self._need_full = True

    async def connect(self):
        self.reader, self.writer = await asyncio.open_connection(self.host, self.port)
        banner = await self.reader.readexactly(12)
        if not banner.startswith(b"RFB "):
            raise RuntimeError("无效 RFB banner: %r" % (banner,))

        self.writer.write(b"RFB 003.008\n")
        await self.writer.drain()

        num_sec = (await self.reader.readexactly(1))[0]
        if num_sec == 0:
            reason_len = struct.unpack(">I", await self.reader.readexactly(4))[0]
            reason = (await self.reader.readexactly(reason_len)).decode("utf-8", "replace")
            raise RuntimeError("VNC 服务器拒绝连接: %s" % reason)
        sec_types = list(await self.reader.readexactly(num_sec))
        if 1 not in sec_types:
            raise RuntimeError("VNC 服务器未提供无密码本地通道 (sec_types=%r)" % sec_types)
        self.writer.write(b"\x01")
        await self.writer.drain()

        sec_result = struct.unpack(">I", await self.reader.readexactly(4))[0]
        if sec_result != 0:
            raise RuntimeError("VNC SecurityResult 失败: %d" % sec_result)

        # ClientInit: shared = 1
        self.writer.write(b"\x01")
        await self.writer.drain()

        # ServerInit: w(2) h(2) pixel_format(16) name_len(4) name(n)
        sinit = await self.reader.readexactly(24)
        self.fb_width, self.fb_height = struct.unpack(">HH", sinit[:4])
        name_len = struct.unpack(">I", sinit[20:24])[0]
        if name_len:
            await self.reader.readexactly(name_len)

        # SetPixelFormat: 32-bit RGBX (little-endian, R=0 G=8 B=16)
        spf = struct.pack(
            ">BBBBBBBBHHHBBBxxx",
            0,      # msg type: SetPixelFormat
            0, 0, 0,# padding
            32,     # bits-per-pixel
            24,     # depth
            0,      # big-endian-flag
            1,      # true-color-flag
            255, 255, 255,  # r/g/b max
            0, 8, 16,       # r/g/b shift
        )
        # SetEncodings: [Zlib(6), CopyRect(1), Raw(0)]
        encs = (6, 1, 0)
        senc = struct.pack(">BBH", 2, 0, len(encs)) + struct.pack(">%di" % len(encs), *encs)
        self.writer.write(spf + senc)
        await self.writer.drain()

        if self.on_init:
            await self.on_init(self.fb_width, self.fb_height)

    async def request_update(self, incremental=True):
        if self._closed or self.writer is None:
            return
        msg = struct.pack(
            ">BBHHHH",
            3,
            1 if incremental else 0,
            0,
            0,
            self.fb_width,
            self.fb_height,
        )
        async with self._write_lock:
            if not self._closed and self.writer is not None:
                self.writer.write(msg)
                await self.writer.drain()

    def request_full_refresh(self):
        self._need_full = True

    async def send_key(self, keysym, down):
        if self._closed or self.writer is None:
            return
        msg = struct.pack(">BBxxI", 4, 1 if down else 0, keysym & 0xffffffff)
        async with self._write_lock:
            if not self._closed and self.writer is not None:
                self.writer.write(msg)
                await self.writer.drain()

    def start(self):
        self._task = asyncio.create_task(self._run_loop())

    async def _run_loop(self):
        try:
            while not self._closed:
                inc = not self._need_full
                self._need_full = False
                await self.request_update(incremental=inc)

                msg_type = (await self.reader.readexactly(1))[0]
                if msg_type == 0:
                    # FramebufferUpdate
                    _, num_rects = struct.unpack(">BH", await self.reader.readexactly(3))
                    for _ in range(num_rects):
                        rx, ry, rw, rh, enc = struct.unpack(
                            ">HHHHi", await self.reader.readexactly(12)
                        )
                        if enc == 0:
                            raw = await self.reader.readexactly(rw * rh * 4) if (rw and rh) else b""
                            if self.on_rect and rw and rh:
                                await self.on_rect(("raw", rx, ry, rw, rh, raw))
                        elif enc == 1:
                            sx, sy = struct.unpack(">HH", await self.reader.readexactly(4))
                            if self.on_rect and rw and rh:
                                await self.on_rect(("copy", rx, ry, rw, rh, sx, sy))
                        elif enc == 6:
                            zlen = struct.unpack(">I", await self.reader.readexactly(4))[0]
                            zdata = await self.reader.readexactly(zlen) if zlen else b""
                            raw = self._zobj.decompress(zdata)
                            if self.on_rect and rw and rh:
                                await self.on_rect(("raw", rx, ry, rw, rh, raw))
                        else:
                            raise RuntimeError("收到未请求的 RFB 编码: %d" % enc)
                elif msg_type == 1:
                    # SetColorMapEntries
                    _, _, n = struct.unpack(">BHH", await self.reader.readexactly(5))
                    if n:
                        await self.reader.readexactly(n * 6)
                elif msg_type == 2:
                    # Bell
                    pass
                elif msg_type == 3:
                    # ServerCutText
                    await self.reader.readexactly(3)
                    tlen = struct.unpack(">I", await self.reader.readexactly(4))[0]
                    if tlen:
                        await self.reader.readexactly(tlen)
                else:
                    raise RuntimeError("未知 RFB 服务端消息: %d" % msg_type)
        except asyncio.CancelledError:
            pass
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        except Exception as exc:
            _log("[rfb] 客户端异常退出: %s" % exc)
        finally:
            await self.close()
            if self.on_close:
                await self.on_close()

    async def close(self):
        if self._closed:
            return
        self._closed = True
        task = self._task
        self._task = None
        if task and task is not asyncio.current_task() and not task.done():
            task.cancel()
        if self.writer is not None:
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except Exception:
                pass
            self.writer = None


async def capture_screenshot(upstream_port, out_path, timeout=15.0):
    """Capture one complete framebuffer from upstream x11vnc and save as PNG."""
    fb = bytearray()
    dims = [0, 0]
    covered = set()
    done = asyncio.Event()

    async def on_init(w, h):
        dims[0], dims[1] = w, h
        fb.extend(b"\x00" * (w * h * 4))

    async def on_rect(rect):
        if rect[0] != "raw":
            return
        _, rx, ry, rw, rh, raw = rect
        w, h = dims
        row_bytes = rw * 4
        stride = w * 4
        for dy in range(rh):
            src_off = dy * row_bytes
            dst_off = (ry + dy) * stride + rx * 4
            fb[dst_off:dst_off + row_bytes] = raw[src_off:src_off + row_bytes]
        if rx == 0 and ry == 0 and rw == w and rh == h:
            done.set()
            return
        # Track vertical/horizontal coverage in case server splits full update into tiles
        if rw * rh > 0:
            covered.add((rx, ry, rw, rh))
            area = sum(a[2] * a[3] for a in covered)
            if area >= w * h:
                done.set()

    client = RfbClient("127.0.0.1", upstream_port, on_rect=on_rect, on_init=on_init)
    await client.connect()
    client.start()
    try:
        await asyncio.wait_for(done.wait(), timeout=timeout)
    finally:
        await client.close()

    w, h = dims
    if w <= 0 or h <= 0:
        raise RuntimeError("截图失败：未获取到画面尺寸")
    png_data = encode_png_rgbx(w, h, fb)
    out_dir = os.path.dirname(os.path.abspath(out_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(png_data)
    return w, h, len(png_data)


class RfbProxyServer:
    """Native VNC proxy: relays pixels unchanged, redirects PointerEvent to TouchInjector."""

    def __init__(self, host, port, upstream_port, touch):
        self.host = host
        self.port = int(port)
        self.upstream_port = int(upstream_port)
        self.touch = touch
        self._server = None
        self._tasks = set()
        self._writers = set()

    async def start(self):
        self._server = await asyncio.start_server(self._handle_client, self.host, self.port)

    async def stop(self):
        srv = self._server
        self._server = None
        if srv is not None:
            srv.close()
        for w in list(self._writers):
            try:
                w.close()
            except Exception:
                pass
        self._writers.clear()
        tasks = list(self._tasks)
        for t in tasks:
            t.cancel()
        if tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*tasks, return_exceptions=True), timeout=2.0
                )
            except asyncio.TimeoutError:
                pass
        if srv is not None:
            try:
                await asyncio.wait_for(srv.wait_closed(), timeout=1.5)
            except asyncio.TimeoutError:
                if hasattr(srv, "abort_clients"):
                    try:
                        srv.abort_clients()
                    except Exception:
                        pass

    async def _handle_client(self, c_reader, c_writer):
        task = asyncio.current_task()
        self._tasks.add(task)
        self._writers.add(c_writer)
        s_reader = s_writer = None
        peer = c_writer.get_extra_info("peername")
        _log("[vnc] 客户端连接: %s" % (peer,))
        try:
            s_reader, s_writer = await asyncio.open_connection("127.0.0.1", self.upstream_port)
            self._writers.add(s_writer)

            # 1. ProtocolVersion handshake
            sv = await s_reader.readexactly(12)
            c_writer.write(sv)
            await c_writer.drain()
            cv = await c_reader.readexactly(12)
            s_writer.write(cv)
            await s_writer.drain()
            try:
                minor = int(cv[8:11])
            except ValueError:
                minor = 8

            # 2. Security handshake
            if minor >= 7:
                n_sec = await s_reader.readexactly(1)
                c_writer.write(n_sec)
                if n_sec[0] == 0:
                    rlen = await s_reader.readexactly(4)
                    reason = await s_reader.readexactly(struct.unpack(">I", rlen)[0])
                    c_writer.write(rlen + reason)
                    await c_writer.drain()
                    return
                sec_list = await s_reader.readexactly(n_sec[0])
                c_writer.write(sec_list)
                await c_writer.drain()
                choice = await c_reader.readexactly(1)
                s_writer.write(choice)
                await s_writer.drain()
                if choice[0] == 1 and minor >= 8:
                    sres = await s_reader.readexactly(4)
                    c_writer.write(sres)
                    await c_writer.drain()
                    if struct.unpack(">I", sres)[0] != 0:
                        return
                elif choice[0] != 1:
                    _log("[vnc] 不支持的安全类型 %d，关闭连接" % choice[0])
                    return
            else:
                sec = await s_reader.readexactly(4)
                c_writer.write(sec)
                await c_writer.drain()
                if struct.unpack(">I", sec)[0] != 1:
                    return

            # 3. ClientInit / ServerInit
            cinit = await c_reader.readexactly(1)
            s_writer.write(cinit)
            await s_writer.drain()

            sinit = await s_reader.readexactly(24)
            fb_w, fb_h = struct.unpack(">HH", sinit[:4])
            name_len = struct.unpack(">I", sinit[20:24])[0]
            name_bytes = await s_reader.readexactly(name_len) if name_len else b""
            c_writer.write(sinit + name_bytes)
            await c_writer.drain()
            self.touch.set_fb_size(fb_w, fb_h)

            s2c = asyncio.create_task(self._relay_s2c(s_reader, c_writer))
            c2s = asyncio.create_task(self._relay_c2s(c_reader, s_writer))
            done, pending = await asyncio.wait(
                [s2c, c2s], return_when=asyncio.FIRST_COMPLETED
            )
            for p in pending:
                p.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for d in done:
                exc = d.exception()
                if exc and not isinstance(exc, (asyncio.IncompleteReadError, ConnectionError, OSError)):
                    _log("[vnc] 中继异常: %s" % exc)
        except asyncio.CancelledError:
            pass
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            await self.touch.ensure_up()
            for w in (c_writer, s_writer):
                if w is not None:
                    self._writers.discard(w)
                    try:
                        w.close()
                        await asyncio.wait_for(w.wait_closed(), timeout=1.0)
                    except Exception:
                        pass
            self._tasks.discard(task)
            _log("[vnc] 客户端断开: %s" % (peer,))

    async def _relay_s2c(self, s_reader, c_writer):
        while True:
            data = await s_reader.read(65536)
            if not data:
                return
            c_writer.write(data)
            await c_writer.drain()

    async def _relay_c2s(self, c_reader, s_writer):
        prev_btn = 0
        while True:
            mtype = (await c_reader.readexactly(1))[0]
            fixed_len = parse_rfb_client_header_size(mtype)
            if fixed_len is not None:
                rest = await c_reader.readexactly(fixed_len - 1)
                msg = bytes([mtype]) + rest
                if mtype == 4:
                    # KeyEvent: drop when locked/view-only
                    if not self.touch.is_locked():
                        s_writer.write(msg)
                        await s_writer.drain()
                elif mtype == 5:
                    # PointerEvent: intercept & route to TouchInjector (never forward to x11vnc)
                    _, btn, x, y = struct.unpack(">BBHH", msg)
                    if not self.touch.is_locked():
                        left_now = bool(btn & 1)
                        left_prev = bool(prev_btn & 1)
                        if left_now and not left_prev:
                            await self.touch.down(x, y)
                        elif left_now and left_prev:
                            await self.touch.move(x, y)
                        elif not left_now and left_prev:
                            await self.touch.up()
                        if (btn & 8) and not (prev_btn & 8):
                            asyncio.create_task(self.touch.scroll(x, y, -120))
                        elif (btn & 16) and not (prev_btn & 16):
                            asyncio.create_task(self.touch.scroll(x, y, 120))
                    prev_btn = btn
                else:
                    s_writer.write(msg)
                    await s_writer.drain()
            elif mtype == 2:
                # SetEncodings: !BBH + 4*n
                hdr = await c_reader.readexactly(3)
                n_enc = struct.unpack(">H", hdr[1:3])[0]
                raw_encs = await c_reader.readexactly(4 * n_enc) if n_enc else b""
                encs = list(struct.unpack(">%di" % n_enc, raw_encs)) if n_enc else []
                filtered = filter_encodings(encs)
                out = (
                    struct.pack(">BBH", 2, hdr[0], len(filtered))
                    + struct.pack(">%di" % len(filtered), *filtered)
                )
                s_writer.write(out)
                await s_writer.drain()
            elif mtype == 6:
                # ClientCutText: !BxxxI + len
                hdr = await c_reader.readexactly(7)
                tlen = struct.unpack(">I", hdr[3:7])[0]
                payload = await c_reader.readexactly(tlen) if tlen else b""
                s_writer.write(bytes([6]) + hdr + payload)
                await s_writer.drain()
            elif mtype == 248:
                # Fence: !BxxxIB + len
                hdr = await c_reader.readexactly(8)
                flen = hdr[7]
                payload = await c_reader.readexactly(flen) if flen else b""
                s_writer.write(bytes([248]) + hdr + payload)
                await s_writer.drain()
            elif mtype == 251:
                # SetDesktopSize: !BxHHBB + 16*n
                hdr = await c_reader.readexactly(7)
                n_screens = hdr[5]
                payload = await c_reader.readexactly(16 * n_screens) if n_screens else b""
                s_writer.write(bytes([251]) + hdr + payload)
                await s_writer.drain()
            else:
                raise RuntimeError("收到未知 RFB 客户端消息类型: %d" % mtype)


class WebDesktopServer:
    """Zero-dependency asyncio HTTP + RFC 6455 WebSocket desktop server."""

    def __init__(self, host, port, upstream_port, touch, gear_label=""):
        self.host = host
        self.port = int(port)
        self.upstream_port = int(upstream_port)
        self.touch = touch
        self.gear_label = gear_label

        self._server = None
        self._clients = set()
        self._rfb = None
        self._rfb_lock = asyncio.Lock()
        self._fb_w = touch.fb_width
        self._fb_h = touch.fb_height
        self._tasks = set()

    async def start(self):
        self._server = await asyncio.start_server(self._handle_conn, self.host, self.port)

    async def stop(self):
        srv = self._server
        self._server = None
        if srv is not None:
            srv.close()
        try:
            await asyncio.wait_for(self._stop_rfb(), timeout=2.0)
        except Exception:
            pass
        close_frame = ws_build_frame(0x8, b"")
        for w in list(self._clients):
            try:
                w.write(close_frame)
            except Exception:
                pass
            try:
                w.close()
            except Exception:
                pass
        self._clients.clear()
        tasks = list(self._tasks)
        for t in tasks:
            t.cancel()
        if tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*tasks, return_exceptions=True), timeout=2.0
                )
            except asyncio.TimeoutError:
                pass
        if srv is not None:
            try:
                await asyncio.wait_for(srv.wait_closed(), timeout=1.5)
            except asyncio.TimeoutError:
                if hasattr(srv, "abort_clients"):
                    try:
                        srv.abort_clients()
                    except Exception:
                        pass

    def _build_init_frame(self):
        return struct.pack(
            ">BHHB",
            0x00,
            self._fb_w,
            self._fb_h,
            1 if self.touch.is_locked() else 0,
        )

    def _build_status_json(self):
        return json.dumps({
            "type": "status",
            "view_only": self.touch.is_locked(),
            "hard_locked": self.touch.hard_locked,
            "gear": self.gear_label,
        })

    async def _send_ws(self, writer, opcode, payload):
        frame = ws_build_frame(opcode, payload)
        writer.write(frame)
        await writer.drain()

    async def _broadcast(self, opcode, payload):
        if not self._clients:
            return
        frame = ws_build_frame(opcode, payload)
        dead = []
        for w in list(self._clients):
            try:
                w.write(frame)
                await w.drain()
            except Exception:
                dead.append(w)
        for w in dead:
            self._clients.discard(w)

    async def _ensure_rfb(self):
        async with self._rfb_lock:
            if self._rfb is not None and not self._rfb._closed:
                self._rfb.request_full_refresh()
                return False
            client = RfbClient(
                "127.0.0.1",
                self.upstream_port,
                on_rect=self._on_rfb_rect,
                on_init=self._on_rfb_init,
                on_close=self._on_rfb_close,
            )
            await client.connect()
            self._rfb = client
            client.start()
            return True

    async def _stop_rfb(self):
        async with self._rfb_lock:
            rfb = self._rfb
            self._rfb = None
        if rfb is not None:
            await rfb.close()

    async def _on_rfb_init(self, w, h):
        self._fb_w = w
        self._fb_h = h
        self.touch.set_fb_size(w, h)
        await self._broadcast(0x02, self._build_init_frame())
        await self._broadcast(0x01, self._build_status_json().encode("utf-8"))

    async def _on_rfb_rect(self, rect):
        if not self._clients:
            return
        if rect[0] == "raw":
            _, rx, ry, rw, rh, raw = rect
            if len(raw) > 2048:
                comp = zlib.compress(raw, 1)
                payload = struct.pack(">BHHHH", 0x02, rx, ry, rw, rh) + comp
            else:
                payload = struct.pack(">BHHHH", 0x01, rx, ry, rw, rh) + raw
            await self._broadcast(0x02, payload)
        elif rect[0] == "copy":
            _, dx, dy, rw, rh, sx, sy = rect
            payload = struct.pack(">BHHHHHH", 0x03, dx, dy, rw, rh, sx, sy)
            await self._broadcast(0x02, payload)

    async def _on_rfb_close(self):
        async with self._rfb_lock:
            self._rfb = None

    async def _handle_conn(self, reader, writer):
        task = asyncio.current_task()
        self._tasks.add(task)
        is_ws = False
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10.0)
            lines = head.decode("latin-1", "replace").split("\r\n")
            if not lines:
                return
            req_parts = lines[0].split()
            if len(req_parts) < 2:
                return
            method, target = req_parts[0], urlparse(req_parts[1]).path
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            if target == "/ws" and headers.get("upgrade", "").lower() == "websocket":
                ws_key = headers.get("sec-websocket-key", "")
                if not ws_key:
                    await self._http_reply(writer, "400 Bad Request", "text/plain", b"Missing key")
                    return
                accept = ws_accept_key(ws_key)
                resp = (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    "Sec-WebSocket-Accept: %s\r\n"
                    "\r\n" % accept
                ).encode("ascii")
                writer.write(resp)
                await writer.drain()
                is_ws = True
                await self._handle_ws(reader, writer)
                return

            if method != "GET":
                await self._http_reply(writer, "405 Method Not Allowed", "text/plain", b"Method Not Allowed")
                return

            if target in ("/", "/index.html", "/car_vnc_web.html"):
                with open(WEB_HTML_PATH, "rb") as f:
                    body = f.read()
                await self._http_reply(writer, "200 OK", "text/html; charset=utf-8", body)
            elif target == "/api/status":
                body = json.dumps({
                    "fb_width": self._fb_w,
                    "fb_height": self._fb_h,
                    "view_only": self.touch.is_locked(),
                    "hard_locked": self.touch.hard_locked,
                    "gear": self.gear_label,
                    "clients": len(self._clients),
                }).encode("utf-8")
                await self._http_reply(writer, "200 OK", "application/json; charset=utf-8", body)
            else:
                await self._http_reply(writer, "404 Not Found", "text/plain", b"Not Found")
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        except asyncio.CancelledError:
            pass
        except (ConnectionError, OSError):
            pass
        finally:
            if is_ws:
                self._clients.discard(writer)
                await self.touch.ensure_up()
                if not self._clients:
                    await self._stop_rfb()
                _log("[web] 浏览器断开 (剩余 %d)" % len(self._clients))
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
            except Exception:
                pass
            self._tasks.discard(task)

    async def _http_reply(self, writer, status, ctype, body):
        hdr = (
            "HTTP/1.1 %s\r\n"
            "Content-Type: %s\r\n"
            "Content-Length: %d\r\n"
            "Cache-Control: no-store\r\n"
            "Connection: close\r\n"
            "\r\n" % (status, ctype, len(body))
        ).encode("ascii")
        writer.write(hdr + body)
        await writer.drain()

    async def _handle_ws(self, reader, writer):
        self._clients.add(writer)
        _log("[web] 浏览器连接 (当前 %d)" % len(self._clients))
        try:
            created = await self._ensure_rfb()
        except Exception as exc:
            _log("[web] 连接上游 RFB 失败: %s" % exc)
            await self._send_ws(
                writer,
                0x01,
                json.dumps({"type": "error", "message": "连接车机画面失败: %s" % exc}).encode("utf-8"),
            )
            return

        if not created:
            await self._send_ws(writer, 0x02, self._build_init_frame())
            await self._send_ws(writer, 0x01, self._build_status_json().encode("utf-8"))

        while True:
            frame = await ws_read_frame(reader)
            if frame is None:
                return
            opcode, payload = frame
            if opcode == 0x8:
                # Close
                try:
                    await self._send_ws(writer, 0x8, b"")
                except Exception:
                    pass
                return
            elif opcode == 0x9:
                # Ping -> Pong
                await self._send_ws(writer, 0xA, payload)
            elif opcode == 0x1:
                await self._handle_client_json(payload.decode("utf-8", "replace"))

    async def _handle_client_json(self, text):
        try:
            msg = json.loads(text)
        except ValueError:
            return
        mtype = msg.get("type")
        if mtype == "touch_down":
            if not self.touch.is_locked():
                await self.touch.down(float(msg.get("x", 0)), float(msg.get("y", 0)))
        elif mtype == "touch_move":
            if not self.touch.is_locked():
                await self.touch.move(float(msg.get("x", 0)), float(msg.get("y", 0)))
        elif mtype == "touch_up":
            await self.touch.up()
        elif mtype == "scroll":
            if not self.touch.is_locked():
                asyncio.create_task(
                    self.touch.scroll(
                        float(msg.get("x", 0)),
                        float(msg.get("y", 0)),
                        float(msg.get("dy", 0)),
                    )
                )
        elif mtype == "key":
            if not self.touch.is_locked() and self._rfb is not None:
                await self._rfb.send_key(int(msg.get("keysym", 0)), bool(msg.get("down", False)))
        elif mtype == "set_view_only":
            if not self.touch.hard_locked:
                want = bool(msg.get("value", False))
                self.touch.view_only = want
                if want:
                    await self.touch.ensure_up()
            await self._broadcast(0x01, self._build_status_json().encode("utf-8"))
        elif mtype == "refresh":
            if self._rfb is not None:
                self._rfb.request_full_refresh()


def _print_status(mgr):
    host, port, user, _ = car_ssh.ssh_paths()
    ok, err = mgr.check_ssh()
    if not ok:
        _log("SSH: 不可达 (%s@%s:%s) - %s" % (user, host, port, err))
        return 1
    is_park, gear = mgr.check_park()
    w, h = mgr.get_resolution()
    st = mgr.remote_status()
    _log("SSH: 已连接 (%s@%s:%s)" % (user, host, port))
    _log("档位: %s%s" % (gear, "" if is_park else " [非 P 档，默认会降级为只读]"))
    _log("分辨率: %dx%d" % (w, h))
    if st["running"]:
        _log("x11vnc: 运行中 (pid=%s) %s" % (st["pid"], st["cmdline"]))
    else:
        _log("x11vnc: 未运行")
    if st["stray"]:
        _log("其他 x11vnc 进程: %s" % st["stray"])
    return 0


async def _run_screenshot(args, mgr):
    ok, err = await asyncio.to_thread(mgr.check_ssh)
    if not ok:
        _log("SSH 不可达: %s" % err)
        return 1
    _log("启动车机 x11vnc（只读抓图模式）...")
    pid = await asyncio.to_thread(mgr.start_remote, True)
    _log("x11vnc 已启动 (pid=%s)" % pid)
    try:
        upstream = await mgr.start_tunnel()
        w, h, nbytes = await capture_screenshot(upstream, args.screenshot, timeout=15.0)
        _log("截图已保存: %s (%dx%d, %d 字节)" % (args.screenshot, w, h, nbytes))
        return 0
    finally:
        await mgr.stop_all()
        _log("已清理车机 x11vnc")


async def _run_servers(args, mgr):
    if args.vnc_port > 0:
        ok, err = _check_port_available(args.vnc_host, args.vnc_port)
        if not ok:
            _log("错误：本地 VNC 端口 %s:%d 已被占用 (%s)。" % (args.vnc_host, args.vnc_port, err))
            _log("可能是已有 car_vnc.py 在运行，或 macOS「屏幕共享」占用了 5900。")
            _log("请先关闭占用进程，或改用其他端口，例如：--vnc-port %d" % (args.vnc_port + 1))
            return 1
    if args.web_port > 0:
        ok, err = _check_port_available(args.web_host, args.web_port)
        if not ok:
            _log("错误：本地 Web 端口 %s:%d 已被占用 (%s)。" % (args.web_host, args.web_port, err))
            _log("可能是已有 car_vnc.py 在运行，请先退出旧实例，或改用其他端口，例如：--web-port %d" % (args.web_port + 1))
            return 1

    host, port, user, _ = car_ssh.ssh_paths()
    ok, err = await asyncio.to_thread(mgr.check_ssh)
    if not ok:
        _log("SSH 不可达 (%s@%s:%s): %s" % (user, host, port, err))
        return 1

    is_park, gear_label = await asyncio.to_thread(mgr.check_park)
    fb_w, fb_h = await asyncio.to_thread(mgr.get_resolution)

    hard_locked = bool(args.view_only)
    if not is_park and not args.allow_in_drive:
        _log("=" * 64)
        _log("警告：检测到当前并非 P 档 (%s)，已自动降级为只读模式！" % gear_label)
        _log("如需强制允许交互控制，请显式添加 --allow-in-drive。")
        _log("=" * 64)
        hard_locked = True

    touch = TouchInjector(
        fb_width=fb_w,
        fb_height=fb_h,
        touch_max_x=fb_w,
        touch_max_y=fb_h,
        view_only=hard_locked,
        hard_locked=hard_locked,
    )

    _log("车机: %s@%s:%s | 档位: %s | 分辨率: %dx%d | 模式: %s" % (
        user, host, port, gear_label, fb_w, fb_h,
        "只读（安全锁定）" if hard_locked else "交互控制",
    ))

    pid = await asyncio.to_thread(mgr.start_remote, hard_locked)
    _log("车机 x11vnc 已启动 (pid=%s, 仅监听 127.0.0.1:%d)" % (pid, args.remote_port))

    stop_event = asyncio.Event()
    sig_count = [0]
    loop = asyncio.get_running_loop()

    def _on_signal(sig_name):
        sig_count[0] += 1
        if sig_count[0] == 1:
            _log("\n收到 %s，正在停止...（再按一次 Ctrl+C 强制退出）" % sig_name)
            stop_event.set()
        else:
            _log("\n收到第二次中断信号，立即强制退出...")
            for proc in (mgr._tunnel_proc, touch._proc):
                if proc is not None and proc.returncode is None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            os._exit(130)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _on_signal, sig.name)
        except NotImplementedError:
            pass

    vnc_server = None
    web_server = None
    try:
        upstream = await mgr.start_tunnel()
        _log("SSH 隧道就绪: 127.0.0.1:%d -> 车机 127.0.0.1:%d" % (upstream, args.remote_port))

        if args.vnc_port > 0:
            vnc_server = RfbProxyServer(args.vnc_host, args.vnc_port, upstream, touch)
            await vnc_server.start()
            _log("原生 VNC 代理: vnc://%s:%d  (macOS: open vnc://%s:%d)" % (
                args.vnc_host, args.vnc_port, args.vnc_host, args.vnc_port,
            ))

        if args.web_port > 0:
            web_server = WebDesktopServer(
                args.web_host, args.web_port, upstream, touch, gear_label=gear_label
            )
            await web_server.start()
            _log("HTML5 网页远控: http://%s:%d" % (args.web_host, args.web_port))

        if args.open and args.web_port > 0:
            webbrowser.open("http://%s:%d" % (args.web_host, args.web_port))
        if args.open_vnc and args.vnc_port > 0 and shutil.which("open"):
            subprocess.Popen(["open", "vnc://%s:%d" % (args.vnc_host, args.vnc_port)])

        _log("按 Ctrl+C 退出并自动清理车机 x11vnc...")
        await stop_event.wait()
        return 0
    finally:
        _log("\n正在停止本地服务并清理车机资源...")
        for label, coro, tout in (
            ("Web 服务", web_server.stop() if web_server is not None else None, 4.0),
            ("VNC 代理", vnc_server.stop() if vnc_server is not None else None, 4.0),
            ("触控管道", touch.close(), 4.0),
            ("车机 x11vnc 与隧道", mgr.stop_all(), 10.0),
        ):
            if coro is None:
                continue
            try:
                await asyncio.wait_for(coro, timeout=tout)
            except asyncio.TimeoutError:
                _log("[warn] 停止 %s 超时（已跳过）" % label)
            except Exception as exc:
                _log("[warn] 停止 %s 异常: %s" % (label, exc))
        _log("已完成清理。")


def build_parser():
    p = argparse.ArgumentParser(
        description="Tesla INFOZ 车机远程桌面控制工具（x11vnc + evdev 触控事件模拟）"
    )
    p.add_argument("--open", action="store_true", help="启动后自动用默认浏览器打开 Web 远控")
    p.add_argument("--open-vnc", action="store_true", help="启动后自动打开 macOS 屏幕共享")
    p.add_argument("--view-only", action="store_true", help="只读模式（禁用触控与键盘模拟）")
    p.add_argument("--allow-in-drive", action="store_true", help="跳过非 P 档自动降级只读")
    p.add_argument("--web-host", default="127.0.0.1", help="Web 服务监听地址（默认 127.0.0.1）")
    p.add_argument("--web-port", type=int, default=6080, help="Web 服务端口（0 禁用，默认 6080）")
    p.add_argument("--vnc-host", default="127.0.0.1", help="VNC 代理监听地址（默认 127.0.0.1）")
    p.add_argument("--vnc-port", type=int, default=5900, help="VNC 代理端口（0 禁用，默认 5900）")
    p.add_argument("--remote-port", type=int, default=5900, help="车机端 x11vnc 回环端口（默认 5900）")
    p.add_argument("--wait", type=int, default=25, help="x11vnc 轮询/延迟 ms（默认 25）")
    p.add_argument("--status", action="store_true", help="只读检查 SSH、P 档、分辨率与 x11vnc 状态")
    p.add_argument("--screenshot", metavar="PATH", help="抓取当前车机实屏保存为 PNG 并退出")
    p.add_argument("--stop", action="store_true", help="停止车机上由本工具启动的 x11vnc")
    return p


def main():
    args = build_parser().parse_args()
    mgr = CarVncManager(remote_port=args.remote_port, wait_ms=args.wait)

    if args.status:
        sys.exit(_print_status(mgr))
    if args.stop:
        ok, err = mgr.stop_remote(force_pattern=True)
        if ok:
            _log("已停止车机 x11vnc 并清理 PID 文件。")
            sys.exit(0)
        _log("停止失败: %s" % err)
        sys.exit(1)
    if args.screenshot:
        sys.exit(asyncio.run(_run_screenshot(args, mgr)))
    if args.web_port <= 0 and args.vnc_port <= 0:
        _log("错误：--web-port 与 --vnc-port 不能同时为 0。")
        sys.exit(2)
    sys.exit(asyncio.run(_run_servers(args, mgr)))


if __name__ == "__main__":
    main()
