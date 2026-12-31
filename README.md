# tesla-infoz-usb-lvm-root

[English](README.en.md) | 简体中文

> [!WARNING]
> **仅供自有或已获明确授权的车辆进行安全研究/技术学习。** 本项目涉及车机 root 与系统修改，可能导致车辆异常、数据丢失或保修失效。使用前请务必阅读并同意 [`DISCLAIMER.md`](DISCLAIMER.md)。本项目与 Tesla, Inc. 及 PlaidBox 作者无任何隶属或背书关系。

面向 **Tesla 2026.26.300.12 (INFOZ / AMD Ryzen, x86_64)** 车机的 LVM2 PV 提权研究资料与工具集，并附带 **Intel Atom MCU2 实验性 profile**（PE 覆写值适配，尚未实车验证）。

本项目提供普通 U 盘直插方案，使用 `usb-lvm-tool/` 构建镜像并读取安装结果。

## 实车验证结果

**用户反馈：** 有用户报告本项目在 **2026.38.6 / AMD / HW4** 上可用；该反馈尚未由项目方独立验证。

2026-12-30 在一台 Tesla 2026.26.300.12 INFOZ 车机上完成验证（使用 32.8 GB 普通 USB 盘）：

- `PLAIDBOX_USB_RESULT rc=0`
- `uid=0(root) gid=0(root)`
- 内核：`Linux infoz 5.4.302-INFOZ #1 SMP PREEMPT Tue Jan 1 00:00:00 UTC 1980 x86_64`
- 车机端识别 U 盘为 `/dev/sdb`
- PlaidBox v2.9.9：ECDSA P-256 签名校验通过 → 安装至 `/opt/games/usr/appstore` → `PlaidBox v2.9.9 enabled` → P 档安全联锁检查通过 → `QtCar UI restarted`

原始证据见：

- [`docs/vehicle-install-status-2026-12-30.txt`](docs/vehicle-install-status-2026-12-30.txt)
- [`docs/vehicle-install-log-2026-12-30.txt`](docs/vehicle-install-log-2026-12-30.txt)

## 工作原理（U 盘直插）

```
普通 U 盘整盘写入 plaidbox_install.img（无分区表，整盘作为 LVM2 PV）
├─ LBA 0..20    已验证的 B_66030 PV blob（filter 偏移 0x66030）
│               LBA 0 = 512B loader 脚本，LVM pvscan 解析 PV 时以 root 执行
├─ LBA 131072   root agent 脚本（16 扇区，≤8 KiB）
├─ LBA 131328   安装结果状态扇区（agent 回写）
├─ LBA 131584   安装日志（最多 64 KiB，agent 回写）
└─ LBA 262144   离线 payload.tar.gz（128 MiB 偏移）
                包含 patched install.sh + 官方签名 bundle(v2.9.9) + .sig
```

1. 插入车机后，udev 规则 `69-dm-lvm.rules` 触发 `lvm pvscan` 解析 U 盘上的 PV；
2. exploit 以 root 执行 LBA 0 的 loader；
3. loader 把 LBA 131072 的 agent 读到 `/tmp` 并 `setsid /bin/sh` 后台执行；
4. agent 从 LBA 262144 提取离线 payload，本地用安装脚本内置公钥验证 ECDSA P-256 签名，运行 PlaidBox 安装器（`--popup`，P 档自动刷新桌面）；
5. agent 把结果状态和日志写回 U 盘，拔下插到 Mac 上即可用 `inspect` 读取。


## 仓库结构

| 路径 | 说明 |
|---|---|
| `usb-lvm-tool/` | U 盘直插方案：构建 / 刷写 / 读取日志的 CLI 工具与离线资产 |
| `usb-lvm-tool/usb_lvm_tool.py` | `build` / `flash` / `inspect` 子命令（支持直接刷写 `.img.gz`） |
| `images/` | **预构建镜像（gzip 压缩）**：可直接下载刷写，见 [`images/README.md`](images/README.md) 与 `images/SHA256SUMS.txt` |
| `usb-lvm-tool/assets/` | 离线安装资产（来自 PlaidBox v2.9.9，见下方引用） |
| `docs/` | 本次实车安装状态、完整日志、root 后 SSH / Tailscale 组网记录，以及 [Intel Atom 实验性适配说明](docs/atom-profile.md) |
| `licenses/` | 第三方许可证（AGPL-3.0） |

## 快速开始（U 盘直插）

```bash
cd usb-lvm-tool

# 1) 构建镜像（本地验签 + 生成镜像；默认同时生成 AMD 与 Atom 实验 profile）
python3 usb_lvm_tool.py build
# 也可以只构建某一平台：
# python3 usb_lvm_tool.py build --platform amd
# python3 usb_lvm_tool.py build --platform atom

# 2) 将镜像整盘写入 U 盘（仅允许 external 磁盘；自动 unmount / 回读校验 / eject）
#    ⚠️ 会清空目标 U 盘开头并覆盖整盘 PV 布局
python3 usb_lvm_tool.py flash --disk /dev/disk12 --image out/plaidbox_install.img
# Atom 实验镜像（未实车验证，建议先用 root_verify_atom.img 确认）：
# python3 usb_lvm_tool.py flash --disk /dev/disk12 --image out/plaidbox_install_atom.img

# 3) 车机处于 P 档，插入 U 盘等待 1–2 分钟（安装器会在车机屏幕弹窗显示进度）
#    拔下 U 盘插回 Mac 后读取结果：
python3 usb_lvm_tool.py inspect --disk /dev/disk12
```

### 直接使用预构建镜像

仓库 `images/` 目录已提交压缩后的成品镜像（约 1.5 MB），同时发布在 [GitHub Releases v1.0.0](https://github.com/Bruce-Ming/tesla-infoz-usb-lvm-root/releases/tag/v1.0.0)，可直接下载刷写：

| 文件 | 说明 |
|---|---|
| `images/plaidbox_install.img.gz` | AMD 已验证安装镜像 |
| `images/root_verify.img.gz` | AMD 已验证 root 验证镜像 |
| `images/plaidbox_install_atom.img.gz` | Atom 实验性安装镜像 |
| `images/root_verify_atom.img.gz` | Atom 实验性 root 验证镜像 |

```bash
curl -fL -O https://raw.githubusercontent.com/Bruce-Ming/tesla-infoz-usb-lvm-root/main/images/plaidbox_install.img.gz
curl -fL -O https://raw.githubusercontent.com/Bruce-Ming/tesla-infoz-usb-lvm-root/main/images/SHA256SUMS.txt
shasum -a 256 -c SHA256SUMS.txt --ignore-missing
cd usb-lvm-tool
python3 usb_lvm_tool.py flash --disk /dev/diskN --image ../images/plaidbox_install.img.gz
```

`flash` 会自动解压 `.img.gz`、写入、回读校验并弹出 U 盘。详细说明与校验值见 [`images/README.md`](images/README.md)。

说明：

- `build` 默认使用 `B_66030_v3.img.gz` 作为 128 MiB 基底，保留已验证的 PV 元数据，仅替换 LBA 0 loader 并追加 agent 与离线 payload。
- 另会生成 `out/root_verify.img`（即已验证的 `B_66030_v3.img`），仅用于分阶段验证 root（在 LBA 131072 写入 `MARKER-7f3a9 / uid=0(root)`）。
- 工具面向 macOS 的 `diskutil` / raw disk 操作；核心构建逻辑为 Python 3。
- `build` 同时会生成 `images/*.img.gz` 与 `images/SHA256SUMS.txt`；`flash --image` 同时接受原始 `.img` 和压缩的 `.img.gz`。
- 离线 PlaidBox bundle 的官方文件与签名随仓库放在 `usb-lvm-tool/assets/`，`build` 时会用 `install.sh` 内置公钥重新验签。

## Intel Atom（MCU2）实验性适配

`build` 额外生成 `out/root_verify_atom.img` 与 `out/plaidbox_install_atom.img`：在 `B_66030` metadata 的 `stripes` 列表中覆写 Atom 社区数值（`pe49=0x69e17`、`pe55=0xffee4f4`、`pe59=0xffb6204`、`pe61=0xfe3cb29`），并按 LVM2 `calc_crc` 重新计算 MDA header / metadata CRC；推导 filter 偏移为 `0x6a040`。详细的 AMD/Atom 差异、原理、验证步骤与风险见 [`docs/atom-profile.md`](docs/atom-profile.md)。

> **注意**：Atom profile 目前是实验性适配，未在 Intel MCU2 实车验证；不同固件版本/LVM 构建可能需要重新定位。若 Atom 上该 LVM 路径不生效，可参考 [Kaiser-DMr/Tesla-USB-Root](https://github.com/Kaiser-DMr/Tesla-USB-Root) 的 udev `REMOVE_CMD` 路线（仅适用于未修复的旧固件）。

## 项目背景与发展历程

本项目的整理过程先后参考了以下工作，感谢各项目作者和研究者公开分享代码、实验记录与经验：

1. **Tesla-CMD 研究与工具**：感谢 [Kaiser-DMr/Tesla-CMD](https://github.com/Kaiser-DMr/Tesla-CMD) 的固件审计与 USB 命令路径研究，以及 [Tesla-USB-Root](https://github.com/Kaiser-DMr/Tesla-USB-Root) 对该思路的跨平台界面封装。Tesla-CMD 的公开验证范围与固件限制请以其项目说明为准。
2. **ESP32 LVM gadget 研究**：感谢 [rapRabbit/esp32-lvm-gadget](https://github.com/rapRabbit/esp32-lvm-gadget) 的 ESP32-S3 USB 模拟、候选镜像、遥测实现及实车验证资料。本项目的基础镜像来自该项目；原项目的固件、候选数据和研究证据请在其仓库查阅。
3. **本项目的普通 U 盘方案**：在上述公开研究启发下，整理普通 U 盘镜像构建、离线安装与日志读取工具，并记录本项目的实车验证结果。PlaidBox 由其原作者开发，感谢 [jiahao2333/PlaidBox](https://github.com/jiahao2333/PlaidBox) 提供应用商店与安装程序。

以上按本项目参考和整理过程排列；Tesla-CMD 的 USB 命令路径与本项目使用的 LVM 路径不同，不应理解为各项目之间均有直接代码继承关系。各项目的适用固件和验证范围也不能互相推定。

## 上游项目版本

另见 [Tesla-USB-Root 项目与版本概览](docs/tesla-usb-root-versions.md)。

## 引用与参考

### 主要开源项目

- **PlaidBox** — Tesla INFOZ / MCU2 零补丁应用商店与权限桥接运行时
  - 项目：<https://github.com/jiahao2333/PlaidBox>
  - 版本：v2.9.9（`official-v2/installer/plaidbox-infoz-cn-v2.9.9.tar.gz`）
  - 安装脚本：<https://plaidbox.lolis.in/install.sh>
  - 许可：**AGPL-3.0**（许可证全文见 `licenses/AGPL-3.0.txt`；`usb-lvm-tool/assets/` 中的 `install.sh`、`pb_bundle.tar.gz`、`pb_bundle.tar.gz.sig` 来自该项目官方发布渠道，版权归原作者所有）
  - 本项目的 `usb-lvm-tool` 仅在官方 `install.sh` 基础上把下载来源改为本地离线文件，保留其全部安装逻辑与 ECDSA P-256 验签；未修改 PlaidBox 源码。

### 流程参考

- **Tesla-CMD**：<https://github.com/Kaiser-DMr/Tesla-CMD>；相关图形化工具：<https://github.com/Kaiser-DMr/Tesla-USB-Root>。
- **esp32-lvm-gadget**：<https://github.com/rapRabbit/esp32-lvm-gadget>；感谢其作者提供基础镜像、候选资料、遥测固件和实车研究记录。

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
- 项目方的实车验证针对 `2026.26.300.12` / `infoz 5.4.302` / B_66030 匹配的 LVM 构建。另有用户反馈 `2026.38.6` / AMD / HW4 可用，尚未独立验证；其他版本或车型的兼容性尚未验证。

## 许可

- 本项目原创代码与文档采用 **MIT License**（见 `LICENSE`）。
- `usb-lvm-tool/assets/` 中来自 PlaidBox 的文件及其衍生产物遵循 **AGPL-3.0**（见 `licenses/AGPL-3.0.txt` 与 `THIRD_PARTY_NOTICES.md`）。
- 其它第三方名称、商标归各自权利人所有。
