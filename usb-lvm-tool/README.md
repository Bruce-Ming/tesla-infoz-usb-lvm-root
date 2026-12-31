# usb-lvm-tool

> 仅限自有或已获明确授权的车辆用于安全研究。高风险操作，可能导致车辆异常或保修失效；使用前请阅读仓库根目录 [`DISCLAIMER.md`](../DISCLAIMER.md)。

面向 Tesla 2026.26.300.12 (INFOZ / AMD Ryzen, x86_64) 的 **U 盘直插 LVM Root + PlaidBox 离线安装** 工具，并附带 **Intel Atom MCU2 实验性 profile**（未实车验证），不需要 ESP32 / Wi-Fi / 车机联网。

## 原理

```
U 盘整盘写入镜像（无分区表，整盘作为 LVM2 PV）
  ├─ LBA 0..20     已验证的 B_66030 PV blob（filter 偏移 0x66030）
  │                LBA 0 = 512B loader 脚本，LVM pvscan 解析 PV 时以 root 执行
  ├─ LBA 131072    root agent 脚本（16 扇区，≤8KB）
  ├─ LBA 131328    安装结果状态扇区（agent 回写，供 inspect 读取）
  ├─ LBA 131584    安装日志（最多 64KB，agent 回写）
  └─ LBA 262144    离线 payload.tar.gz（128MiB 偏移处）
                   包含：patched install.sh + 官方签名 bundle(v2.9.9) + .sig
```

插入车机后：
1. udev 的 `69-dm-lvm.rules` 触发 `lvm pvscan` 解析 U 盘上的 PV；
2. exploit 以 root 执行 LBA 0 的 loader；
3. loader 把 LBA 131072 的 agent 读到 `/tmp` 并 `setsid /bin/sh` 后台运行；
4. agent 从 LBA 262144 提取离线 payload，本地校验官方 ECDSA P-256 签名后运行 PlaidBox 安装器
   （等效于 `curl https://plaidbox.lolis.in/install.sh | bash`，但无需网络）；
5. agent 把结果状态和日志写回 U 盘，拔下插到 Mac 上可用 `inspect` 查看。

## 用法

```bash
# 1) 构建镜像（使用已缓存的离线 PlaidBox 资产，会本地验签；默认同时生成 AMD 与 Atom profile）
python3 usb_lvm_tool.py build
# 仅构建指定平台：
# python3 usb_lvm_tool.py build --platform amd
# python3 usb_lvm_tool.py build --platform atom

# 2) 刷入 U 盘（仅允许 external 磁盘，自动 unmount / 回读校验 / eject）
python3 usb_lvm_tool.py flash --disk /dev/disk12 --image out/plaidbox_install.img
# 也可以直接刷写仓库预构建的压缩镜像（会自动解压）：
# python3 usb_lvm_tool.py flash --disk /dev/disk12 --image ../images/plaidbox_install.img.gz
# Atom 实验镜像（未验证）：
# python3 usb_lvm_tool.py flash --disk /dev/disk12 --image out/plaidbox_install_atom.img
# python3 usb_lvm_tool.py flash --disk /dev/disk12 --image ../images/plaidbox_install_atom.img.gz

# 3) 车机上插一次 U 盘，等待 1-2 分钟（安装器会弹窗显示进度），拔下插回 Mac 后读取结果
python3 usb_lvm_tool.py inspect --disk /dev/disk12
```

## 输出

| 文件 | 说明 |
|---|---|
| `out/plaidbox_install.img` | **默认刷写镜像**：提权 + 离线安装 PlaidBox（约 128.5 MiB） |
| `out/root_verify.img` | AMD 仅验证 root 阶段镜像（即已验证的 `B_66030_v3.img`），插车机后会在 LBA 131072 写入 `MARKER-7f3a9 / uid=0(root)`，用于排障 |
| `out/plaidbox_install_atom.img` | Atom MCU2 实验性安装镜像（已覆写 PE49/55/59/61 并重算 LVM2 metadata CRC，**未实车验证**） |
| `out/root_verify_atom.img` | Atom MCU2 实验性 root 验证镜像（建议先刷它确认 marker） |
| `out/manifest.json` | 镜像大小、sha256、各扇区布局、profile / PE 覆写、CRC 与 agent/payload 长度 |
| `../images/*.img.gz` | 预构建压缩镜像（每次 `build` 自动更新），可直接下载刷写；同时生成 `../images/SHA256SUMS.txt` |
| `assets/` | 离线资产：官方 `install.sh`、`pb_bundle.tar.gz`、`pb_bundle.tar.gz.sig`（v2.9.9） |

## 说明与注意事项

- 车机当前需处于 **P 档**，PlaidBox 才能自动刷新桌面显示图标；非 P 档只会完成后台安装，驻车后可手动 `reload-ui`。
- 该流程与参考实测一致：整盘裸写 128MiB PV 镜像到大于 128MiB 的普通 U 盘（8GB 已实测通过；当前 32.8GB 同构）。
- 若需重新刷写阶段 1 验证 root：`python3 usb_lvm_tool.py flash --disk /dev/disk12 --image out/root_verify.img`，
  插车机后再插回 Mac 用 `inspect` 查看 LBA 131072 的 `MARKER-... / uid=0(root)`。
- `pb_bundle` 为官方源 `https://plaidbox.lolis.in/official-v2/installer/plaidbox-infoz-cn-v2.9.9.tar.gz`，
  build 时会校验 `install.sh` 内置公钥的 ECDSA P-256 签名。
- 如需后续无需重刷直接恢复 PlaidBox：重新执行上面的 `flash`（同一镜像），再插一次车机即可
  （install.sh 检测到同版本已安装会走免下载快速激活）。
- **Intel Atom（MCU2）实验适配**：使用社区分享的 Atom PE 覆写值（`pe49=0x69e17`、`pe55=0xffee4f4`、`pe59=0xffb6204`、`pe61=0xfe3cb29`），并按 LVM2 `calc_crc`（poly `0xEDB88320`，初始 `0xF597A6CF`）重算 metadata / MDA header CRC，推导 filter 偏移 `0x6a040`。目前**未在 Atom 实车验证**，详见 [`../docs/atom-profile.md`](../docs/atom-profile.md)。
