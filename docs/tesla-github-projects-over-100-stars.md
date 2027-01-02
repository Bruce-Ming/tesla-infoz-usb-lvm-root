# GitHub 上超过 100 星的 Tesla 开源项目整理

> 调研时间为 2027-01-01。星标数量来自 GitHub 公开仓库搜索结果，数字会持续变化。本文只做项目分类和技术研究，不代表兼容性、功能安全性或使用建议。

## 筛选口径

本次重点搜索以下方向：

- Tesla 车机最高权限、SSH 和 INFOZ 运行时
- QtCar、CarPlay 和车机界面扩展
- EAP、FSD、CAN 和驾驶辅助相关研究
- 车机优化、摄像头、哨兵和车辆状态接口

没有找到一个明确以 EAP 为主题、同时超过 100 星且能证明适配当前 INFOZ 版本的独立仓库。超过 100 星的相关项目主要集中在 最高权限基础设施、CarPlay、FSD/CAN 修改和远程 API。

## 快速结论

1. **和当前项目最接近的 最高权限项目**是 `tesla-rootssh`、`Tesla-USB-Root`、`Lunars/tesla`、`PlaidBox` 和本项目自身。
2. **和 INFOZ / QtCar 扩展最接近的项目**是 `allplay-tesla`。它是车机端无线 CarPlay 接收器，不是完整 Tesla OS。
3. **Intel MCU2 方向**可以参考 `MCU2-CarPlay`，但它不能直接套到 AMD INFOZ。
4. **FSD/CAN 项目风险最高**。`flipper-tesla-fsd` 和 `tesla-fsd-can-mod` 涉及车辆总线或功能门控，不应当作为日常车辆的第一研究目标。
5. **外部 API 项目**主要控制车主账户和车辆云端接口，与车机最高权限、QtCar 私有 ABI 和 FSD 算法属于不同层次。

## A 组：Root、SSH 和 INFOZ 基础设施

### 1. [SZK01010101010101/tesla-rootssh](https://github.com/SZK01010101010101/tesla-rootssh)

- **星标**：约 546
- **定位**：Windows / macOS Tesla Root + SSH 图形化工具
- **主要内容**：为不同固件提供 U 盘触发路径、反向 SSH 通道、配置读取和写回、文件管理、车机补丁入口
- **值得研究的部分**：跨固件触发链选择、反向 SSH 设计、配置回读校验、车机运行时恢复
- **和当前项目的关系**：它同时描述旧固件的 udev 路径和 300.12 的 LVM 路径。当前项目已经独立实现了 300.12 INFOZ 的 LVM 方案，两者不能因为界面相似就直接互换镜像或脚本。
- **风险判断**：涉及 最高权限触发和远程 shell，必须确认车辆授权、固件和镜像来源。

### 2. [Kaiser-DMr/Tesla-USB-Root](https://github.com/Kaiser-DMr/Tesla-USB-Root)

- **星标**：约 480
- **定位**：基于 Tesla-CMD 思路的跨平台 U 盘 Root 工具
- **主要内容**：macOS、Windows、Linux 界面，U 盘预检、扇区备份、写入回读校验、Tailscale 入口和 Root SSH 管理台
- **值得研究的部分**：把底层 U 盘写入流程包装成可审计的桌面工具，并加入备份、回滚和演示模式
- **版本边界**：README 明确区分老版本的 `REMOVE_CMD` 路径和新固件限制。仓库中的虚拟机验证不能等同于全部实车验证。
- **和当前项目的关系**：适合作为用户界面和设备安全检查的参考，不应替代当前项目针对 2026.26.300.12 的实车证据。

### 3. [Lunars/tesla](https://github.com/Lunars/tesla)

- **星标**：约 315
- **定位**：Tesla Jailbreak / 取得最高权限后脚本集合
- **主要内容**：取得最高权限后安装脚本、启动任务、配置文件、系统信息和旧车型工具
- **版本边界**：README 说明主要面向 MCU1 Tegra，不保证 Intel MCU2，更不能直接视为 AMD INFOZ 方案。
- **研究价值**：适合了解较早期 Tesla 车机研究社区如何组织脚本、启动项和系统信息收集。
- **不适合的用途**：不能直接作为当前 2026.26.300.12 的补丁库。

### 4. PlaidBox（官方仓库链接见当前项目 README）

- **星标**：约 209
- **定位**：Tesla INFOZ / MCU2 的零补丁应用商店和自托管控制平面
- **主要内容**：应用安装、服务管理、车机工具箱、自定义卡片和 取得最高权限后的运行时桥接
- **研究价值**：它位于 取得最高权限之后、具体功能之前，是连接车机服务、应用和配置的基础层。
- **和当前项目的关系**：当前项目的离线安装资产使用 PlaidBox v2.9.9。PlaidBox 本身不是 LVM 权限研究工具，也不等于 Tesla 原厂系统。
- **许可证提醒**：使用和再分发时要单独阅读其许可证和安装包声明。

### 5. [Bruce-Ming/tesla-infoz-usb-lvm-root](https://github.com/Bruce-Ming/tesla-infoz-usb-lvm-root)

- **星标**：约 162
- **定位**：Tesla 2026.26.300.12 INFOZ / AMD 的 LVM 权限研究和离线 PlaidBox 安装工具
- **主要内容**：普通 U 盘 LVM 镜像构建、安装结果回读、签名校验、INFOZ 版本证据和 取得最高权限后工具
- **研究价值**：当前项目面向的就是 300.12 INFOZ，重点是把镜像构建、离线安装和结果验证拆成可复核步骤。
- **后续扩展**：取得最高权限后可继续研究 QtCar 插件、车机状态观察、车机应用和安全的 UI 扩展。
- **限制**：最高权限只覆盖信息娱乐主机。FSD 计算机、转向、制动和动力控制域不属于本项目的直接范围。

## B 组：车机界面和 CarPlay 扩展

### 6. [XiaoMiku01/allplay-tesla](https://github.com/XiaoMiku01/allplay-tesla)

- **星标**：约 281
- **定位**：直接运行在 Tesla 车机上的无线 CarPlay 接收器
- **主要内容**：Bluetooth 配对、Wi‑Fi SoftAP、iAP2、AirPlay、视频解码、音频、触摸、麦克风、方向盘按键和驻车视频
- **QtCar 实现**：通过 `AllPlayView` 动态插件创建 `ExternalInteractiveView`，使用 QtCar 的外部图层和合成器。插件会校验 QtCar Build ID，并依赖固件对应的私有 C++ ABI。
- **适配范围**：仓库提供 AMD 版本配置，也提供 CN 版 2026.26.300.12 profile。ATOM 暂未适配。
- **和当前项目的关系**：这是当前最高权限方向最值得研究的后置应用案例。它假设已经取得最高权限，不负责取得最高权限。
- **限制**：它不把 Tesla QtCar 运行到平板，也没有实现 EAP 或 FSD 算法。

### 7. [DooperJ/MCU2-CarPlay](https://github.com/DooperJ/MCU2-CarPlay)

- **星标**：约 133
- **定位**：Intel MCU2 上的原生有线和实验性无线 CarPlay 接收端
- **主要内容**：H.264 / H.265 解码、触摸、音乐、通话、Siri 麦克风、方向盘按键、倒车后恢复和车速/定位信息
- **版本边界**：README 主要验证 Model 3、Intel MCU2、中国区 2026.26.200.11。
- **研究价值**：可以和 `allplay-tesla` 做架构对比，观察 Intel MCU2 和 AMD INFOZ 在 QtCar、音频、窗口和启动方式上的差异。
- **限制**：不能直接用于 AMD INFOZ，必须重新做固件 profile 和 ABI 适配。

### 8. [marcraft2/tesla-carplay](https://github.com/marcraft2/tesla-carplay)

- **星标**：约 159
- **定位**：Raspberry Pi + CarPlay 转接器 + Tesla 浏览器的早期方案
- **实现方式**：树莓派建立 Wi‑Fi 网络和 WebSocket 视频流，Tesla 浏览器用 Canvas 显示画面，再把触摸事件通过 WebSocket 发回。声音依靠蓝牙。
- **研究价值**：适合对比“外接盒子和浏览器投屏”与“车机原生接收器”的差异。
- **功能限制**：README 明确列出 Siri、通话麦克风和方向盘控制不可用或受限。
- **和当前项目的关系**：它不需要车机最高权限，但也无法达到 `allplay-tesla` 的原生 QtCar 集成程度。

### 9. [Omardigio/VoltaOS](https://github.com/Omardigio/VoltaOS)

- **星标**：约 247
- **定位**：Linux、Qt 6、QML 和 Wayland 的独立车载信息娱乐界面
- **主要内容**：导航、音频、电话、CarPlay、Android Auto、娱乐、游戏和可定制车模界面
- **研究价值**：它不是 Tesla 最高权限项目，但可以参考车机 UI、Wayland 合成器、应用容器和大屏交互设计。
- **限制**：没有证据表明它能运行 Tesla QtCar，也不能替代 Tesla 原厂 VAPI 或车辆服务。

## C 组：EAP、FSD 和 CAN 相关项目

### 10. [hypery11/flipper-tesla-fsd](https://github.com/hypery11/flipper-tesla-fsd)

- **星标**：约 2,063
- **定位**：Flipper Zero / ESP32 的 Tesla CAN 工具集
- **README 宣称的范围**：FSD 区域门控、TLSSC、方向盘提醒、BMS 仪表、盲区提示、CAN 捕获和多代硬件处理。
- **重要边界**：它不是车机 最高权限项目，也不是 EAP 算法实现。它通过外部硬件和车辆总线工作，风险等级明显高于 QtCar UI 扩展。
- **研究价值**：可以用于理解 CAN 报文、配置门控和外部诊断工具的架构。
- **使用建议**：只作为静态代码和协议研究资料，不建议直接在日常车辆上启用会改变驾驶辅助或执行相关状态的功能。

### 11. [jvanakker/tesla-fsd-can-mod](https://github.com/jvanakker/tesla-fsd-can-mod)

- **星标**：约 162
- **定位**：Tesla FSD CAN 修改项目的镜像
- **实现方向**：外部 CAN 控制器监听 Autopilot 相关报文，并修改或重发特定配置位。
- **README 警告**：项目明确提醒会影响安全关键系统，可能被远程检测，也可能已经不兼容较新的固件。
- **研究结论**：这是 CAN 挂接和功能门控研究，不是 EAP 内部实现，也不是适合当前 INFOZ 最高权限项目的直接组件。

### 12. [sunnypilot/sunnypilot](https://github.com/sunnypilot/sunnypilot)

- **星标**：约 2,255
- **定位**：多品牌开源驾驶辅助系统
- **研究价值**：适合研究驾驶辅助软件的模块化、车辆适配和安全策略。
- **和 Tesla 的关系**：它不是 Tesla FSD 源码，也不是 Tesla 车机 最高权限项目。不能用它证明 Tesla EAP 或 FSD 的内部实现。
- **适合的研究环境**：离线仿真、录制数据回放和专用测试平台。

## D 组：远程 API 和车外工具

这些项目满足星标条件，但与车机最高权限 或 QtCar 私有实现的关系较弱。它们适合做车辆状态采集和外部控制面板。

| 项目 | 星标 | 主要用途 | 和当前研究的关系 |
|---|---:|---|---|
| [timdorr/tesla-api](https://github.com/timdorr/tesla-api) | 约 2,077 | Tesla JSON API 文档和 Ruby 封装 | 研究云端 API，不接触车机最高权限 |
| [adriankumpf/tesla_auth](https://github.com/adriankumpf/tesla_auth) | 约 676 | 生成第三方 Tesla API 访问令牌 | 适合研究认证流程，不是车机权限桥 |
| [ehendrix23/tesla_dashcam](https://github.com/ehendrix23/tesla_dashcam) | 约 741 | 合并和处理 TeslaCam 视频 | 属于车外媒体工具，不修改车机 |
| [teslamotors/dashcam](https://github.com/teslamotors/dashcam) | 约 398 | TeslaCam 工具和网页界面 | 可参考视频管理和前端展示 |

## 对当前 INFOZ 项目的优先级建议

### 第一优先级

1. `allplay-tesla`
2. `PlaidBox`
3. 当前项目的 LVM 权限与 取得最高权限后工具
4. `tesla-rootssh` 与 `Tesla-USB-Root` 的跨平台管理界面

这些项目都能帮助你建立一条比较清晰的研究链：

```text
授权获取最高权限
  ↓
稳定 SSH 和应用管理
  ↓
QtCar / INFOZ 状态观察
  ↓
CarPlay、摄像头、哨兵和 UI 扩展
```

### 第二优先级

- 研究 `MCU2-CarPlay` 和 `allplay-tesla` 的架构差异
- 研究 `VoltaOS` 的独立车机 UI 和 Wayland 合成器
- 研究 `tesla-api` 和 `tesla_auth` 的车外状态面板
- 研究 `tesla_dashcam` 的视频整理流程

### 暂不建议作为当前主线

- 直接移植 FSD/CAN 报文修改项目
- 在日常车辆上启用会影响转向、制动、动力或驾驶辅助状态的功能
- 把旧 MCU1 脚本直接搬到 AMD INFOZ
- 把 CarPlay 接收器误认为 FSD、EAP 或完整 Tesla OS

## 兼容性和安全检查清单

研究任何仓库前，至少记录以下信息：

- 车机世代是 MCU1、Intel MCU2 还是 AMD INFOZ
- 固件完整版本和地区构建
- Linux 内核、Qt 版本和 QtCar Build ID
- 项目是否依赖私有 C++ ABI 或固定偏移
- 项目是否修改 `/home`、系统服务、QtCar 库或启动项
- 是否接触 CAN、驾驶辅助、转向、制动或动力控制链
- 是否提供回滚、哈希校验和原始文件备份
- 许可证是否允许修改和再分发

## 研究结论

目前 GitHub 上超过 100 星的 Tesla 开源项目，主要分成四条路线：

1. 最高权限与 SSH 基础设施
2. QtCar 和 CarPlay 车机扩展
3. 外部 CAN 和驾驶辅助功能门控
4. 云端 API、视频和车外管理工具

对于你的 INFOZ 研究，最有价值的组合是：

```text
当前 LVM 最高权限项目
        +
PlaidBox 运行时
        +
allplay-tesla QtCar 扩展
        +
只读状态观察和可回滚的 UI 功能
```

这条路线能逐步增加车机功能，同时保持与 FSD 执行链隔离。EAP 和 FSD 研究应优先放在状态观察、配置模型、离线仿真和日志分析，避免把高风险 CAN 修改项目直接接入日常车辆。

