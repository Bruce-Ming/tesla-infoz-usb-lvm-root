# postroot-tools — 取得最高权限后的车机配置 / EAP 工具（适配 2026.26.300.12 INFOZ AMD）

从 [SZK01010101010101/tesla-rootssh](https://github.com/SZK01010101010101/tesla-rootssh) 选取 **取得最高权限后** 适用于本车（Tesla 2026.26.300.12 / INFOZ AMD Ryzen / PlaidBox + tesla.toolbox SSH）的脚本，并适配本车连接方式。

> 仅限自有或获授权车辆的安全研究。写入配置前会自动备份初读值；`--revert` 可还原 EAP 改动。操作保持 P 档。

## 文件

| 文件 | 来源 / 说明 |
|---|---|
| `car_ssh.py` | 新增：统一的 SSH 连接层，读取 `car_ssh.json`，替代原版写死的 `root@127.0.0.1:2200` + `id_tesla` |
| `car_ssh.json` | 连接配置：车机 IP、端口、用户名、私钥路径 |
| `mcu_mod.py` | 兼容层：只保留 `ssh / ssh_ok / tunnel_up`，供 `eap_mod.py`、`trs_state.py` 调用。原版 A 区二进制补丁偏移仅针对 200.11，未收录 |
| `eap_mod.py` | 来自 `mac/eap_mod.py`。无 EAP 模块时用 `sdv` 开关法启用 EAP；含 AMD 300.12 的 `restartProcess` 精确哈希补丁（`libQtCarUtils.so.1.0.0`，SHA-256 `0f23fb29…`，偏移 `0x47caa0` 首字节 `41→c3`）、keepalive（每 5 秒）、退避保护、开机自启钩子 |
| `car_config.py` | 来自 `mac/car_config.py`。`sdv`/`ldvs` 配置读写、回读校验、备份导出；SSH 改走 `car_ssh.py`，备份放 `postroot-tools/backups/` |
| `trs_state.py` | 来自 `mac/trs_state.py`。记录已启用模块到车机 `/home/tesla/.trs_state.json` |
| `catalog.tsv` | 来自 `mac/catalog.tsv`（320 项配置候选表） |
| `car_elf.py` | 新增：通过 SSH（dd/gzip/base64/strings）读取车机 ELF 的 `.dynsym`/`.dynstr`，按符号名动态解析函数文件偏移，缓存到 `cache/` |
| `patches_mod.py` | 新增：把参考项目里 300.12 可按符号定位的库补丁全部移植，并生成车机持久启动脚本 + toolbox 自定义卡片 |
| `car_vnc.py` | 新增：零第三方依赖的车机远程桌面控制器（车机原生 `x11vnc` 回环 + SSH 隧道 + `evdev` 多点触摸事件写入，同时提供 Web UI 与原生 VNC 代理） |
| `car_vnc_web.html` | 新增：单文件暗色 HTML5 Web 远程桌面前端（支持鼠标/触屏操作、缩放、只读切换、截图、全屏与帧率/带宽统计） |

## 适配内容

1. **连接方式**：原版依赖 tesla-rootssh 的 `fixip.sh` + 反向 SSH 隧道（本机 2200 → 车机 2222，密钥 `id_tesla`）。本车走 `tesla.toolbox` 自带 sshd（端口 **2222**，root，公钥在 `/opt/games/var/WebApp.tesla.toolbox/authorized_keys`）。`car_ssh.py` 改为直接 `ssh root@<车机IP> -p 2222 -i <私钥>`。
2. **开机自启**：原版把 keepalive 钩子写进 `/home/tesla/fixip.sh`（本车方案没有这个文件）。现在：
   - 若车机存在 `/home/tesla/fixip.sh` → 仍写到它的最后一个 `exit 0` 之前；
   - 否则写到 `/home/tesla/tesla-postroot-boot.sh`，并在 `--apply` 输出里提示需要由车机启动项执行；
   - 也可在 `car_ssh.json` 的 `autostart_file` 指定你车机实际会执行的启动脚本。
   注意：bind-mount 补丁（含 `libQtCarUtils` 的 `restartProcess`）在重启后会丢失，重启后需重新 `eap_mod.py --apply`（或在启动脚本里调用 `eap-keepalive.sh` 之外重跑补丁；`eap_mod.py` 自带 `--once` 不带补丁）。
3. **`car_config.py`**：备份目录从 macOS 的 `~/Library/Application Support/TeslaRootSSH/backups` 改为 `postroot-tools/backups/`，SSH 走 `car_ssh.py`。

## 配置 `car_ssh.json`

```json
{
  "host": "192.168.1.100",
  "port": 2222,
  "user": "root",
  "key": "~/.ssh/id_ed25519",
  "autostart_file": ""
}
```

- `host`：填车机的局域网 IP 或 Tailscale IP（示例 `192.168.1.100`）；车机与电脑需能通过该地址互访。换网络/节点后修改这里，或用环境变量覆盖：
  `TESLA_CAR_HOST`、`TESLA_CAR_PORT`、`TESLA_CAR_USER`、`TESLA_CAR_KEY`、`TESLA_AUTOSTART_FILE`。
  可用 `ping <车机IP>`、`nc -z <车机IP> 2222` 验证连通。
- `key`：与 toolbox 已授权公钥配对的**本机私钥**；若填的路径不存在，会依次回退 `~/.ssh/id_ed25519`、`~/.ssh/id_rsa`。
- 只需要系统 `ssh` 命令和 Python 3 标准库，无需安装 asyncssh / capstone。

## 用法（在 `postroot-tools/` 目录下）

```bash
# 1. 先确认 SSH 通（只读）
python3 eap_mod.py --status
python3 car_config.py --status
python3 car_config.py --probe        # 看车机 sdv/ldvs 用法

# 2. EAP 无模块（sdv 开关法）
python3 eap_mod.py --apply           # 启用：写开关 + AMD30012 补丁(哈希门控) + keepalive + 自启钩子
python3 eap_mod.py --revert          # 停用并还原 original.properties、卸补丁、删钩子

# 3. 车机配置开关
python3 car_config.py --dump > /tmp/config_dump.json   # 读车机真实值并备份初读值
python3 car_config.py --write KEY VALUE                # 写入并回读校验（备份见 backups/）
python3 car_config.py --restore KEY                    # 按初读值还原单项
python3 car_config.py --export config.csv              # 导出 CSV

# 4. 车机远程桌面（原生 x11vnc + evdev 触控事件模拟，零第三方依赖）
python3 car_vnc.py --open                              # 同时启动 Web 远控 (:6080) 与原生 VNC (:5900)，并打开浏览器
python3 car_vnc.py --open-vnc                          # 启动并打开 macOS「屏幕共享」
python3 car_vnc.py --view-only                         # 只读看屏（禁用触控与键盘模拟）
python3 car_vnc.py --status                            # 只读检查 SSH、P 档、分辨率与 x11vnc 状态
python3 car_vnc.py --screenshot /tmp/car.png           # 抓取车机当前实屏保存为 PNG 并退出
python3 car_vnc.py --stop                              # 停止车机上残留的 x11vnc
```

> `car_vnc.py` 默认仅监听本机 `127.0.0.1`（车机侧 `x11vnc` 也仅监听回环并通过 SSH 隧道转发），不会把 VNC 直接暴露到局域网或公网。启动时会自动通过 `appstore-ctl.sh check-park` 检查档位；若非 P 档且未显式加 `--allow-in-drive`，会自动降级为只读模式。

## 未收录的脚本（不适用于本车 300.12）

- `car_patch.py` + `tesla_groups.py`：200.11 固定偏移；可按符号定位的部分已在 `patches_mod.py` 重新实现。
- `sr_enhance.py` + `lane_smooth_data.py`：只识别 200.11 构建的 SHA-256，未适配 300.12。
- `restore.py`：用 `patches_mod.py` 的启动脚本 + toolbox 持久卡片替代。
- `make_usb.py` / `usbdisk.py`：200.x 的 `REMOVE_CMD` 末扇区触发链，本车走 LVM 链（见上层 `usb-lvm-tool/`）。

## patches_mod.py：库补丁 / 后台补丁（300.12 符号定位）

已移植（全部按 `.dynsym` 符号动态定位，不再使用 200.11 固定偏移）：

| 模块 | 内容 | 参考项目已有？ |
|---|---|---|
| `autoshift` | 自动换挡：GUI+VAPI 的 `isSmartShiftEnabled` / `isSmartShiftAllowed` 恒 true；附带 `sdv FEATURE_autoshiftDREnabled/GUI_autoshiftDR` | 库补丁否（工具箱只写 sdv 参数） |
| `webcam_full` | 摄像头全能力放开：三库 10 个 `VehicleUtils` 摄像头能力函数 + GUI `WebCamSettings::isAvailable` + VAPI `webcamInteriorOnlyMode` 恒 false；标志文件 + `CamViewerServiceEnabled` 开关 | 库补丁否 |
| `live` | 实时画面：`hermes-livestream/run` 去 `is-factory-gated` 门控 + QtCarServer `hasWebcamFeature` + GUI `WebcamSwitch::updateSwitch` 去 premium je + `GUI_mobileCameraAccessEnabled` | 否 |
| `dashcam` | 哨兵远程录像回放：QtCarServer/GUI 的 `hasMobileDashcamViewer` / `mobileDashcamViewerEnabled` / `hasWebcamFeature` + WebcamSwitch + 标志文件 + 开关 | 否 |
| `noflash` | 不闪灯：`WebcamCommandHandler::headlightTimerTick` 入口 `31 c0 c3` | 否 |
| `vent` | `supportsVentShutoff`（GUI+VAPI）+ `supportsVehicleIntro` | 否 |
| `theater` | `theaterAllowed` / `allowVideoPlaybackInAllGears` / `fullscreenAppsInGearAllowed`（Boombox 9 处内部偏移未移植） | 部分 |
| `tlscc` | TLSSC：GUI+VAPI 的 `hasFSDStopsControl` / `hasFSDFollowCipvOnGreen` / `isFSDStopsControlAllowed` / `hasFSDStopsMaps` / `isStopsApprovedCountryCode` / `isStopsLocationApproved` | 否 |
| `traction` | `hasTractionControlSlider` 恒显示（GUI+VAPI，符号存在才打） | 否 |
| `fsd` | FSD 控制权/全能力放开：`VehicleUtils` 9 + `DasUtils` 3，GUI+VAPI 共 24 个符号恒 true | 否 |
| `summon` | 智能召唤距离限值 1000m：在 `libQtCarGUI` 按字节模板动态定位两处 float 赋值（+0x18 / +0x1c，300.12 偏移 0x2D40361 / 0x2D40381），写成 1000.0f；不碰多出来的 +0x20 第三处 | 否 |
| `noelon` | 17 个后台服务 sleep 桩 + odin 三个网络脚本改名（纯 shell，自动跳过不存在的服务/文件） | 否 |

未移植（工具箱已有或无法安全符号定位）：

- OTA：工具箱 `ota_block_enabled` 已自带防火墙/停 updater 的 runtime 拦截；`otahide` 二进制补丁未重复移植。
- EAP / 自动换挡 / 摄像头 DataValue 开关：工具箱 `Runtime EAP · 参数与备份` 卡片已能写；`patches_mod.py` 只补它没有的库补丁。
- `drivemodes` 的加速模式/AP 限速/USS 内部指令、`theater` 的 Boombox 9 处：需在 300.12 库上重新反汇编定位，未硬搬 200.11 偏移（`summon` 1000m 已适配加入）。
- SR 显示增强 / 路口鸟瞰：参考项目只支持 200.11 的两种构建。

### 用法

```bash
python3 patches_mod.py --list
python3 patches_mod.py --status
python3 patches_mod.py --apply autoshift
python3 patches_mod.py --apply webcam_full,live,dashcam,noflash
python3 patches_mod.py --apply vent,theater,tlscc,traction,fsd
python3 patches_mod.py --revert dashcam
python3 patches_mod.py --revert-all
python3 patches_mod.py --autostart      # 仅按当前启用模块重写启动脚本/卡片
```

### 工具箱自动执行挂载/启动脚本 + 5 秒参数 keepalive（已接通）

`tesla.toolbox` 的 helper 每 15 秒 tick 一次，其中 `reconcile_custom_cards()` 会在**开机、S3 唤醒、换挡、QtCar 重启以及每约 60 秒**重跑所有 `show_persist=true` 且 `persist_enabled=true` 自定义卡片的 `persist_cmd`。

**DataValue 参数保留并合并到同一自启流程**：工具箱 Runtime EAP 卡片里的那组参数（`VAPI_autopilot=Enhanced`、EAP `FEATURE_*`、`FEATURE_autoshiftDREnabled`、`GUI_autoshiftDR`、`FEATURE_CamViewerServiceEnabled`、`GUI_CamViewerServiceEnabled`、`FEATURE_webcamEnabled`、`FEATURE_cameraEnabled`、`GUI_mobileAccessEnabled`、`GUI_mobileCameraAccessEnabled`）没有被去掉：

- EAP 参数仍由 `eap-keepalive.sh` 每 5 秒核对并写回（`VAPI_autopilot` 带退避保护，避免重启循环）；
- 自动换挡 / 摄像头参数写入 `/home/thirdparty/eap-patch/keepalive-extra.conf`，由同一个 `eap-keepalive.sh` 的 `apply_extras()` 每 5 秒核对并写回；
- 工具箱卡片 `postroot_toolkit` 的 `persist_cmd` 负责开机/重启/QtCar 重载时执行 `tesla-postroot-boot.sh`，后者重挂补丁并确保这个 5 秒 keepalive 进程在跑（PID `/tmp/eap-keepalive.pid`）；
- 即使 EAP 被 `eap_mod.py --revert` 禁用，只要 `keepalive-extra.conf` 非空，keepalive 仍会继续维护自动换挡/摄像头参数，只是跳过 EAP 部分。

`patches_mod.py` 每次 `--apply` / `--revert` 会自动：

1. 生成车机幂等脚本 `/home/tesla/tesla-postroot-boot.sh`：已挂载就跳过；未挂载则校验原厂文件 `size:mtime` 指纹 → 从原版重建副本 + dd 打补丁 → bind-mount → 仅在确实有变化时重启 `qtcar-carserver/qtcar-vehicle/qtcar`（以及 `hermes-livestream`）。脚本同时会重挂 EAP 的 `libUtils.eap.patch` 并拉起 `eap-keepalive`。
2. 写入最新版 `/home/thirdparty/eap-patch/eap-keepalive.sh`（支持扩展参数）与 `keepalive-extra.conf`（自动换挡/摄像头 DataValue）。
3. 在 `/opt/games/var/WebApp.tesla.toolbox/custom_cards.json` 里写入/更新卡片 `postroot_toolkit`（备份为 `custom_cards.json.bak-postroot-*`），`persist_cmd = /bin/sh /home/tesla/tesla-postroot-boot.sh >> /home/tesla/.postroot-boot.log 2>&1`；只要启用了任一模块或 EAP 处于启用状态，卡片的 `persist_enabled` 就为 true。

这样车机重启后不需要电脑手动重跑：工具箱启动后会自动把补丁重新挂载，日志在 `/home/tesla/.postroot-boot.log`。
