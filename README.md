# tesla-infoz-usb-lvm-root

> [!WARNING]
> **仅供自有或已获明确授权的车辆进行安全研究/技术学习。** 本项目涉及车机 root 与系统修改，可能导致车辆异常、数据丢失或保修失效。使用前请务必阅读并同意 [`DISCLAIMER.md`](DISCLAIMER.md)。本项目与 Tesla, Inc. 及 PlaidBox 作者无任何隶属或背书关系。

面向 **Tesla 2026.26.300.12 (INFOZ / AMD Ryzen, x86_64)** 车机的 LVM2 恶意 PV 提权研究资料与工具集。

本项目整理了两种投递方式：

1. **ESP32-S3 USB Mass Storage gadget**（`esp32-lvm-gadget/`）
   - 用 ESP32-S3 模拟 128 MiB U 盘，喂给车机 `usblvm2` 的 B_66030 恶意 PV 镜像；
   - 记录车机所有 SCSI READ/WRITE 事件，通过 Wi-Fi SoftAP + HTTP 提供遥测与 root 命令通道；
   - 用于确认车机卡在 udev 触发、LVM 版本还是 heap 布局，并做 44 个候选的 A/B 测试。
2. **普通 U 盘直插方案**（`usb-lvm-tool/`）
   - 将完整镜像直接整盘写入普通 U 盘（无需 ESP32 / Wi-Fi）；
   - 插入车机后 `udev` → `lvm pvscan` 解析恶意 PV，以 `uid=0(root)` 执行 U 盘上的 root agent；
   - agent 从 U 盘提取离线 PlaidBox 安装包（官方 ECDSA P-256 签名校验通过）并完成安装/激活；
   - 安装结果与日志回写到 U 盘，插回 Mac 可用 `inspect` 查看。

## 实车验证结果

2026-12-30 在一台 Tesla 2026.26.300.12 INFOZ 车机上完成验证（使用 32.8 GB 普通 USB 盘）：

- `PLAIDBOX_USB_RESULT rc=0`
- `uid=0(root) gid=0(root)`
- 内核：`Linux infoz 5.4.302-INFOZ #1 SMP PREEMPT Tue Jan 1 00:00:00 UTC 1980 x86_64`
- 车机端识别 U 盘为 `/dev/sdb`
- PlaidBox v2.9.9：ECDSA P-256 签名校验通过 → 安装至 `/opt/games/usr/appstore` → `PlaidBox v2.9.9 enabled` → P 档安全联锁检查通过 → `QtCar UI restarted`

原始证据见：

- [`docs/vehicle-install-status-2026-12-30.txt`](docs/vehicle-install-status-2026-12-30.txt)
- [`docs/vehicle-install-log-2026-12-30.txt`](docs/vehicle-install-log-2026-12-30.txt)
- [`esp32-lvm-gadget/CAR_ROOT_EVIDENCE.md`](esp32-lvm-gadget/CAR_ROOT_EVIDENCE.md)（ESP32 gadget 阶段的实车 root 证据）
- [`docs/car-network-access.md`](docs/car-network-access.md)：root 后 SSH（`tesla.toolbox`，端口 2222）、车机 IP 查看方式与 Tailscale 组网实测记录（`REDACTED_CAR_IP`）

## 工作原理（U 盘直插）

```
普通 U 盘整盘写入 plaidbox_install.img（无分区表，整盘作为 LVM2 PV）
├─ LBA 0..20    已验证的 B_66030 恶意 PV blob（filter 偏移 0x66030）
│               LBA 0 = 512B loader 脚本，LVM pvscan 解析 PV 时以 root 执行
├─ LBA 131072   root agent 脚本（16 扇区，≤8 KiB）
├─ LBA 131328   安装结果状态扇区（agent 回写）
├─ LBA 131584   安装日志（最多 64 KiB，agent 回写）
└─ LBA 262144   离线 payload.tar.gz（128 MiB 偏移）
                包含 patched install.sh + 官方签名 bundle(v2.9.9) + .sig
```

1. 插入车机后，udev 规则 `69-dm-lvm.rules` 触发 `lvm pvscan` 解析 U 盘上的恶意 PV；
2. exploit 以 root 执行 LBA 0 的 loader；
3. loader 把 LBA 131072 的 agent 读到 `/tmp` 并 `setsid /bin/sh` 后台执行；
4. agent 从 LBA 262144 提取离线 payload，本地用安装脚本内置公钥验证 ECDSA P-256 签名，运行 PlaidBox 安装器（`--popup`，P 档自动刷新桌面）；
5. agent 把结果状态和日志写回 U 盘，拔下插到 Mac 上即可用 `inspect` 读取。

`esp32-lvm-gadget/` 下是同一套 B_66030 候选的 ESP32-S3 调试/遥测实现：虚拟磁盘前 21 扇区为恶意 PV blob，其余按需填 0；LBA 131072 起为 agent 脚本；通过 Wi-Fi AP `lvm-gadget` 的 HTTP 接口查看 READ/WRITE 事件并下发命令。详细设计见 [`esp32-lvm-gadget/README.md`](esp32-lvm-gadget/README.md)。

## 仓库结构

| 路径 | 说明 |
|---|---|
| `usb-lvm-tool/` | U 盘直插方案：构建 / 刷写 / 读取日志的 CLI 工具与离线资产 |
| `usb-lvm-tool/usb_lvm_tool.py` | `build` / `flash` / `inspect` 子命令 |
| `usb-lvm-tool/assets/` | 离线安装资产（来自 PlaidBox v2.9.9，见下方引用） |
| `esp32-lvm-gadget/` | 引用自 <https://github.com/rapRabbit/esp32-lvm-gadget> 的 ESP32-S3 USB MSC gadget 固件、候选 blob 与实车证据 |
| `docs/` | 本次实车安装状态、完整日志，以及 root 后 SSH / Tailscale 组网实测记录 |
| `licenses/` | 第三方许可证（AGPL-3.0） |

## 快速开始（U 盘直插）

```bash
cd usb-lvm-tool

# 1) 构建镜像（本地验签 + 生成镜像；输出到 out/）
python3 usb_lvm_tool.py build

# 2) 将镜像整盘写入 U 盘（仅允许 external 磁盘；自动 unmount / 回读校验 / eject）
#    ⚠️ 会清空目标 U 盘开头并覆盖整盘 PV 布局
python3 usb_lvm_tool.py flash --disk /dev/disk12 --image out/plaidbox_install.img

# 3) 车机处于 P 档，插入 U 盘等待 1–2 分钟（安装器会在车机屏幕弹窗显示进度）
#    拔下 U 盘插回 Mac 后读取结果：
python3 usb_lvm_tool.py inspect --disk /dev/disk12
```

说明：

- `build` 默认使用 `B_66030_v3.img.gz` 作为 128 MiB 基底，保留已验证的 PV 元数据，仅替换 LBA 0 loader 并追加 agent 与离线 payload。
- 另会生成 `out/root_verify.img`（即已验证的 `B_66030_v3.img`），仅用于分阶段验证 root（在 LBA 131072 写入 `MARKER-7f3a9 / uid=0(root)`）。
- 工具面向 macOS 的 `diskutil` / raw disk 操作；核心构建逻辑为 Python 3。
- 离线 PlaidBox bundle 的官方文件与签名随仓库放在 `usb-lvm-tool/assets/`，`build` 时会用 `install.sh` 内置公钥重新验签。

## 引用与参考

### 主要开源项目

- **PlaidBox** — Tesla INFOZ / MCU2 零补丁应用商店与权限桥接运行时
  - 项目：<https://github.com/jiahao2333/PlaidBox>
  - 版本：v2.9.9（`official-v2/installer/plaidbox-infoz-cn-v2.9.9.tar.gz`）
  - 安装脚本：<https://plaidbox.lolis.in/install.sh>
  - 许可：**AGPL-3.0**（许可证全文见 `licenses/AGPL-3.0.txt`；`usb-lvm-tool/assets/` 中的 `install.sh`、`pb_bundle.tar.gz`、`pb_bundle.tar.gz.sig` 来自该项目官方发布渠道，版权归原作者所有）
  - 本项目的 `usb-lvm-tool` 仅在官方 `install.sh` 基础上把下载来源改为本地离线文件，保留其全部安装逻辑与 ECDSA P-256 验签；未修改 PlaidBox 源码。

### 流程参考

- **esp32-lvm-gadget**：<https://github.com/rapRabbit/esp32-lvm-gadget>
  - 本项目 `esp32-lvm-gadget/` 目录下的 ESP32-S3 USB MSC gadget 固件、README、CAR_ROOT_EVIDENCE.md、candidates.txt 及 usblvm2 / B_66030 候选资料引用自该仓库。

### 技术背景

- 目标内核：`Linux infoz 5.4.302-INFOZ #1 SMP PREEMPT Tue Jan 1 00:00:00 UTC 1980 x86_64 GNU/Linux`
- 车机软件版本：Tesla `2026.26.300.12`（INFOZ / AMD Ryzen）
- 触发链：`/usr/lib/udev/rules.d/69-dm-lvm.rules` → `/usr/sbin/lvm pvscan --cache --listvg --checkcomplete --vgonline --autoactivation event --udevoutput --journal=output <device>`
- 离线签名校验：ECDSA P-256，公钥硬编码于 PlaidBox `install.sh`

## 合规与免责声明

- 本项目仅用于**自有车辆或已获得明确书面授权的车辆**的安全研究、教学与设备调试。
- 修改车机系统可能导致保修失效、系统异常、无法启动或其它不可预期后果；请自行评估风险并做好备份/恢复方案。
- PlaidBox 项目 README 要求使用者确认已通过 **Tesla Root Access Program** 获得相应车辆的授权证书，并明确不讨论越狱漏洞利用、未授权提权或影响驾驶/制动/转向/动力控制域的操作；使用本项目前请遵守其合规要求与当地法律法规。
- 请勿在驾驶或车辆行驶过程中执行任何操作；安装/激活流程依赖 P 档安全联锁。
- 完整免责条款请见 [`DISCLAIMER.md`](DISCLAIMER.md)。本项目按“现状”提供，不附带任何明示或暗示担保；在适用法律允许的最大范围内，作者及贡献者不对因使用或依赖本项目造成的任何直接或间接损失承担责任。
- 本方案针对特定版本（`2026.26.300.12` / `infoz 5.4.302` / B_66030 匹配的 LVM 构建）。其他版本或车型请先通过 `esp32-lvm-gadget` 的遥测与候选机制重新验证。

## 许可

- 本项目原创代码与文档采用 **MIT License**（见 `LICENSE`）。
- `usb-lvm-tool/assets/` 中来自 PlaidBox 的文件及其衍生产物遵循 **AGPL-3.0**（见 `licenses/AGPL-3.0.txt` 与 `THIRD_PARTY_NOTICES.md`）。
- 其它第三方名称、商标归各自权利人所有。
