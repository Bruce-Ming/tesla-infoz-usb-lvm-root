# tesla-infoz-usb-lvm-root

[English](README.en.md) | 简体中文

> [!WARNING]
> **仅供自有或已获明确授权的车辆进行安全研究/技术学习。** 本项目涉及车机最高权限与系统修改，可能导致车辆异常、数据丢失或保修失效。使用前请务必阅读并同意 [`DISCLAIMER.md`](DISCLAIMER.md)。本项目与 Tesla, Inc. 及 PlaidBox 作者无任何隶属或背书关系。

面向 **Tesla 2026.26.300.12 (INFOZ / AMD Ryzen, x86_64)** 车机的 LVM2 PV 权限获取研究资料与工具集，并附带 **Intel Atom MCU2 实验性 profile**（PE 覆写值适配，尚未实车验证）。

本项目提供普通 U 盘直插方案，使用 `usb-lvm-tool/` 构建镜像并读取安装结果。

## 其他特斯拉车机项目

### 我的项目

- [Awesome Tesla Apps](https://github.com/Bruce-Ming/awesome-tesla-apps)：特斯拉车机应用与开发资源目录，可按运行环境和用途查找项目。
- [特斯拉远程桌面](https://github.com/Bruce-Ming/tesla-remote-desktop)：用手机或电脑通过浏览器或 VNC 查看车机画面，在驻车时进行远程触控。适合远程调试和排查界面问题。
- [Tesla FlClash](https://github.com/Bruce-Ming/tesla-flclash)：面向特斯拉车机的网络分流应用，支持按域名和 IP 配置规则，可让局域网和常用国内站点保持直连。

### 社区项目

- [TCarLink](https://github.com/sisyphusyi/TCarLink)（作者 [sisyphusyi](https://github.com/sisyphusyi)）：面向支持 ICCOA CarLink 的安卓手机，通过 PlaidBox 在特斯拉中控上使用有线或无线车联，支持触控回传。

## 实车验证结果

**用户反馈：** 有用户报告本项目在 **2026.38.6 / AMD / HW4** 上可用；该反馈尚未由项目方独立验证。

2026-12-30 在一台 Tesla 2026.26.300.12 INFOZ 车机上完成验证（使用 32.8 GB 普通 USB 盘）：

- `PLAIDBOX_USB_RESULT rc=0`
- `uid=0 gid=0（最高权限）`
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
│               LBA 0 = 512B loader 脚本，LVM pvscan 解析 PV 时以最高权限执行
├─ LBA 131072   管理员 agent 脚本（16 扇区，≤8 KiB）
├─ LBA 131328   安装结果状态扇区（agent 回写）
├─ LBA 131584   安装日志（最多 64 KiB，agent 回写）
└─ LBA 262144   离线 payload.tar.gz（128 MiB 偏移）
                包含 patched install.sh + 官方签名 bundle(v2.9.9) + .sig
```

1. 插入车机后，udev 规则 `69-dm-lvm.rules` 触发 `lvm pvscan` 解析 U 盘上的 PV；
2. 触发程序以最高权限执行 LBA 0 的 loader；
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
| `docs/` | 本次实车安装状态、完整日志、取得最高权限后的 SSH / Tailscale 组网记录，以及 [Intel Atom 实验性适配说明](docs/atom-profile.md) |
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
| `images/root_verify.img.gz` | AMD 已验证最高权限验证镜像 |
| `images/plaidbox_install_atom.img.gz` | Atom 实验性安装镜像 |
| `images/root_verify_atom.img.gz` | Atom 实验性最高权限验证镜像 |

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
- 另会生成 `out/root_verify.img`（即已验证的 `B_66030_v3.img`），仅用于分阶段验证最高权限（在 LBA 131072 写入 `MARKER-7f3a9 / uid=0（最高权限）`）。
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


## 取得最高权限后的工具与经验（300.12）

取得车机最高权限并安装 PlaidBox / tesla.toolbox 后，可以在车机上继续做参数配置、辅助驾驶与摄像头功能研究。相关脚本与适配说明放在 [`postroot-tools/`](postroot-tools/README.md)，这里记录可复现的经验。

### 1. 连接、参数保持与持久化

- 通过 tesla.toolbox 自带 SSH（端口 2222）连接车机；在 [`postroot-tools/car_ssh.json`](postroot-tools/car_ssh.json) 填入自己的车机 IP 和私钥路径（仓库只保留示例值，请勿提交实际车机地址、密钥或 VIN）。
- 关键 DataValue 由 5 秒 keepalive 维持：`VAPI_autopilot=SelfDriving`、`VAPI_autopilotBase=SelfDriving`，以及 EAP/自动换挡/摄像头相关 `FEATURE_*`、`GUI_*` 开关。车机重启或参数回落后会自动写回，连续失败按退避策略暂停，避免反复重启界面。
- 已配置变化触发的界面重启问题通过 `libQtCarUtils` 的 `restartProcess` 补丁规避；补丁与配置读写工具均用 `--status / --apply / --revert` 管理，执行前自动备份。
- 开机自启：使用 tesla.toolbox 自定义卡片 `postroot_toolkit`，每轮工具箱 tick（开机、唤醒、换挡、QtCar 重载等）执行 `/home/tesla/tesla-postroot-boot.sh`，幂等地重新挂载已启用的库补丁并拉起 keepalive。脚本会检查文件指纹和 `exec` 挂载权限，异常时不会盲目套用旧副本。

### 2. 已适配功能模块（按 ELF 符号动态定位，适配 2026.26.300.12）

| 模块 | 作用 |
|---|---|
| `autoshift` | 自动换挡能力函数（GUI + VAPI） |
| `tlscc` | 红绿灯/停止标志相关能力函数 |
| `traction` | 牵引力控制项显示 |
| `vent` / `theater` | 副驾出风/欢迎动画、剧场视频与挡内全屏等 |
| `webcam_full` / `live` / `dashcam` / `noflash` | 摄像头能力放开、实时画面、远程哨兵查看、开摄像头不闪灯 |
| `summon` | 智能召唤 Travel/Proximity 限值改为 1000m（只改 `readDasSmartSummonMessage` 中 `+0x18` 与 `+0x1C` 两处；新版本额外的 `+0x20` 是 `TimeUntilReady`，不要改） |
| `autopark` / `autopark_ui` | 自动泊车能力/界面门控（可选；若使用外部 CAN 模块提供 DAS 配置可不启用） |
| `noelon` | 禁用部分后台日志/上传/远程执行面（可选） |

经验与边界：

- 自动泊车依赖 **DAS 侧 `DAS_autopilotConfig`**。在车机 Linux 用户态没有可写物理 CAN 接口，因此单靠 DataValue 调整无法完整替代 CAN 侧配置；实际测试中，使用外部 CAN 配置模块（例如 P4-CAN 类设备）在 CAN B 上提供 `0x331` 的 `SELF_DRIVING` 配置后，DAS 才会给出 `GUI_autoparkSpaceCount > 0`、`DAS_autoparkReady=true` 并完成自动泊车。该硬件属于可选的外部实验组件，不依赖本仓库的 U 盘流程。
- `fsd` 模块会切换到更激进的 FSD 展示，可能与 EAP 界面互相影响；日常 EAP 模式建议保持关闭，按需单独启用。
- 智能召唤除了距离限值外，还受手机 GPS、蓝牙/范围状态（`VAPI_deviceInSummonRange`、`PhoneIsTooFar/PhoneGPSUnavailable` 等原因字段）影响；室内/地下车库可能因手机定位不可用而无法使用。参考项目只修改距离字段，原因字段保持原样。
- 所有库补丁都通过 bind-mount 覆盖 `/usr` 下原文件，不修改原厂原件；重启后由启动脚本恢复，研究结束可用 `patches_mod.py --revert-all` 清理。

### 3. 远程桌面

- 独立的远程桌面项目推荐：[**Bruce-Ming/tesla-remote-desktop**](https://github.com/Bruce-Ming/tesla-remote-desktop)，提供更完整的车机远程桌面/控制体验。
- 本仓库的 [`postroot-tools/car_vnc.py`](postroot-tools/car_vnc.py) 与 [`car_vnc_web.html`](postroot-tools/car_vnc_web.html) 也提供了零第三方依赖的轻量远程桌面方案：车机原生 x11vnc 回环 + SSH 隧道 + 浏览器 Web UI / 原生 VNC 代理，支持触控事件模拟与只读模式。

## AI 辅助制作 U 盘提示词

下面这段提示词可以直接交给 AI 助手，让它按当前项目安全、快速地准备 U 盘：

```text
请根据当前工作目录里的 tesla-infoz-usb-lvm-root 项目，帮我制作一张 Tesla 车机研究用 U 盘。

要求：
1. 先阅读 README.md、usb-lvm-tool/README.md、DISCLAIMER.md，严格按照项目文档操作；不要读取或输出 postroot-tools/car_ssh.json、backups 等私有配置。
2. 目标车辆：Tesla 2026.26.300.12 INFOZ / AMD Ryzen x86_64（如果我说 Atom，则使用 --platform atom 对应镜像）。
3. 目标 U 盘会被整盘写入并清空数据，必须先列出当前系统所有磁盘（macOS 用 diskutil list），让我确认准确的 /dev/diskN；不要自动猜测或选择系统盘/内置盘。
4. 优先使用项目已构建的 images/ 镜像；如果没有可用镜像，再执行：
   cd usb-lvm-tool
   python3 usb_lvm_tool.py build
5. 写入前核对镜像文件存在，并按 images/SHA256SUMS.txt 校验（如可用）。
6. 将镜像写入我确认的 U 盘：
   python3 usb_lvm_tool.py flash --disk <确认的磁盘> --image <镜像路径>
   例如 out/plaidbox_install.img 或 ../images/plaidbox_install.img.gz。
7. 写入完成后执行：
   python3 usb_lvm_tool.py inspect --disk <确认的磁盘>
   确认 LBA 0/20、LBA 131072 等检查结果正常。
8. 提醒我：插到车机 USB 口前确认车辆已驻车 P 档；成功后拔下 U 盘妥善保存；不要把任何个人 IP、SSH 密钥、VIN 或账户信息写入仓库。
9. 每一步执行前先说明将做什么；涉及写盘、sudo、格式化等破坏性操作必须先让我确认。
```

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
- PlaidBox 项目 README 要求使用者确认已通过 **Tesla 官方授权访问计划** 获得相应车辆的授权证书，并明确不讨论越狱技术研究、未获许可的权限获取或影响驾驶/制动/转向/动力控制域的操作；使用本项目前请遵守其合规要求与当地法律法规。
- 请勿在驾驶或车辆行驶过程中执行任何操作；安装/激活流程依赖 P 档安全联锁。
- 完整免责条款请见 [`DISCLAIMER.md`](DISCLAIMER.md)。本项目按“现状”提供，不附带任何明示或暗示担保；在适用法律允许的最大范围内，作者及贡献者不对因使用或依赖本项目造成的任何直接或间接损失承担责任。
- 项目方的实车验证针对 `2026.26.300.12` / `infoz 5.4.302` / B_66030 匹配的 LVM 构建。另有用户反馈 `2026.38.6` / AMD / HW4 可用，尚未独立验证；其他版本或车型的兼容性尚未验证。

## 许可

- 本项目原创代码与文档采用 **MIT License**（见 `LICENSE`）。
- `usb-lvm-tool/assets/` 中来自 PlaidBox 的文件及其衍生产物遵循 **AGPL-3.0**（见 `licenses/AGPL-3.0.txt` 与 `THIRD_PARTY_NOTICES.md`）。
- 其它第三方名称、商标归各自权利人所有。
