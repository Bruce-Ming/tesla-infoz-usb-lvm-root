#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""车机 SSH 连接配置（适配 PlaidBox / tesla.toolbox 的管理员 SSH :2222）。

原版 tesla-rootssh 的脚本把连接写死为 `root@127.0.0.1:2200` + id_tesla，
依赖它自己的反向 SSH 隧道。本目录的脚本改为：

  1. 读取同目录 car_ssh.json（host / port / user / key / autostart_file）
  2. 环境变量可覆盖：
       TESLA_CAR_HOST / TESLA_CAR_PORT / TESLA_CAR_USER / TESLA_CAR_KEY
       TESLA_AUTOSTART_FILE
  3. key 为空或不存在时，依次尝试 ~/.ssh/id_ed25519、~/.ssh/id_rsa

只依赖系统自带的 ssh 命令，不需要 asyncssh / capstone。
"""
import os
import json
import subprocess

ROOT = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(ROOT, "car_ssh.json")

DEFAULT_CONFIG = {
    # 车机局域网 IP 或 Tailscale IP；按实际环境修改，或设置 TESLA_CAR_HOST
    "host": "192.168.1.100",
    # tesla.toolbox 的「车主 SSH」端口（不是 tesla-rootssh 的 2200 反向隧道）
    "port": 2222,
    "user": "root",
    # 与 /opt/games/var/WebApp.tesla.toolbox/authorized_keys 里公钥配对的私钥
    "key": "~/.ssh/id_ed25519",
    # 可选：车机开机自启文件（默认自动判断 fixip.sh / tesla-postroot-boot.sh）
    "autostart_file": "",
}

_KEY_CANDIDATES = ("~/.ssh/id_ed25519", "~/.ssh/id_rsa")


def _expand(p):
    return os.path.expanduser(str(p or ""))


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if v is not None})
    except FileNotFoundError:
        pass
    except Exception as e:
        raise RuntimeError("读取 %s 失败：%s" % (CONFIG_PATH, e))

    env = os.environ.get
    if env("TESLA_CAR_HOST"):
        cfg["host"] = env("TESLA_CAR_HOST")
    if env("TESLA_CAR_PORT"):
        cfg["port"] = env("TESLA_CAR_PORT")
    if env("TESLA_CAR_USER"):
        cfg["user"] = env("TESLA_CAR_USER")
    if env("TESLA_CAR_KEY"):
        cfg["key"] = env("TESLA_CAR_KEY")
    if env("TESLA_AUTOSTART_FILE"):
        cfg["autostart_file"] = env("TESLA_AUTOSTART_FILE")
    return cfg


def _resolve_key(cfg):
    want = _expand(cfg.get("key", "")).strip()
    if want and os.path.exists(want):
        return want
    for cand in _KEY_CANDIDATES:
        p = _expand(cand)
        if os.path.exists(p):
            return p
    return want or _expand(_KEY_CANDIDATES[0])


def ssh_paths():
    """返回 (host, port, user, key_path)。"""
    cfg = load_config()
    host = str(cfg.get("host", "")).strip()
    if not host:
        raise RuntimeError("未配置车机地址：请在 car_ssh.json 填写 host，或设置 TESLA_CAR_HOST")
    port = str(cfg.get("port", 2222)).strip() or "2222"
    user = str(cfg.get("user", "root")).strip() or "root"
    return host, port, user, _resolve_key(cfg)


def _ssh_exe():
    if os.name == "nt":
        p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                         "System32", "OpenSSH", "ssh.exe")
        if os.path.exists(p):
            return p
    return "ssh"


def _scp_exe():
    if os.name == "nt":
        p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                         "System32", "OpenSSH", "scp.exe")
        if os.path.exists(p):
            return p
    return "scp"


# 非交互 SSH 的 PATH 不含 /usr/local/bin，直接 sdv / ldvs 会 command not found
_PATH_PREFIX = "export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH; "


def ssh(cmd, timeout=90):
    """在车机管理员 shell 执行命令，返回 (rc, stdout, stderr)。"""
    try:
        host, port, user, key = ssh_paths()
    except Exception as e:
        return 1, "", str(e)
    if not os.path.exists(key):
        return 1, "", "找不到 SSH 私钥：%s（请在 car_ssh.json 配置 key）" % key
    known_hosts = "NUL" if os.name == "nt" else "/dev/null"
    args = [
        _ssh_exe(), "-i", key, "-p", port,
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=" + known_hosts,
        "-o", "IdentitiesOnly=yes",
        "-o", "ConnectTimeout=8",
        "-o", "BatchMode=yes",
        "-o", "LogLevel=ERROR",
        # Tailscale 首次握手/走中继可能超过 10s；复用连接避免每条命令都重新握手
        "-o", "ControlMaster=auto",
        "-o", "ControlPersist=120",
        "-o", "ControlPath=/tmp/tesla-postroot-ssh-%C",
        "%s@%s" % (user, host), _PATH_PREFIX + cmd,
    ]
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout %ss" % timeout
    except Exception as e:
        return 1, "", str(e)


def ssh_run(cmd, timeout=25):
    rc, o, e = ssh(cmd, timeout)
    return rc, o, (e or "").strip()


def ssh_ok(cmd, timeout=90):
    """执行并要求返回码 0，返回 (ok, out, err)。"""
    rc, o, e = ssh(cmd, timeout)
    return rc == 0, o, (e.strip() or "rc=%d" % rc)


def tunnel_up():
    """检查车机 SSH 是否可达（保留原函数名，兼容 eap_mod / trs_state）。"""
    ok, o, _ = ssh_ok("echo __TRS_OK__", timeout=25)
    return ok and "__TRS_OK__" in o
