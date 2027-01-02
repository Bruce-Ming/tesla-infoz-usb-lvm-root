#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mcu_mod 兼容层（仅保留 SSH 执行层）。

原版 tesla-rootssh 的 mac/mcu_mod.py 包含 A 区哨兵回放 / 摄像头能力放开 /
不闪灯等二进制补丁，偏移表针对 2026.26.200.11，不适用于本车
（2026.26.300.12 / INFOZ AMD），因此未收录那些补丁。

eap_mod.py 与 trs_state.py 只调用这里的：
  mcu_mod.ssh_ok(cmd, timeout) -> (ok, out, err)
  mcu_mod.tunnel_up() -> bool
连接参数（host / port / user / key）见同目录 car_ssh.py / car_ssh.json。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from car_ssh import ssh, ssh_ok, ssh_run, tunnel_up  # noqa: E402,F401
