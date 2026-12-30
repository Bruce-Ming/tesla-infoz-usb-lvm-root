# Tesla-USB-Root 项目与版本概览

[Kaiser-DMr/Tesla-USB-Root](https://github.com/Kaiser-DMr/Tesla-USB-Root) 是基于 Tesla-CMD 的跨平台 U 盘工具，提供本地 Web 界面，覆盖镜像写入、SSH 与 Tailscale 相关配置。本项目采用不同的 U 盘直插工具；上游的版本号不能当作车机固件版本或本项目版本。

以下依据其 [Releases 页面](https://github.com/Kaiser-DMr/Tesla-USB-Root/releases)整理，具体支持范围以作者的说明为准。

| 版本 | 主要变化 |
| --- | --- |
| v1.0.0 | 首发：本地跨平台界面、U 盘写入、Tailscale 与 root SSH。 |
| v1.0.1 | 本地 API、令牌及失败恢复等安全加固；存在本地服务连接问题。 |
| v1.0.2 | 修复 v1.0.1 本地服务无法连接的问题。 |
| v1.0.3 | 修复 macOS 磁盘检测、车机配置 CSV 和 Tailscale 安装问题，整合离线包。 |
| v1.0.4 | 修复 SSH 公钥配对、旧脚本执行及相关诊断问题。 |
| v1.0.5 | 修复 Windows 换行符导致车机 shell 脚本无法执行的问题。 |

作者说明 2026.38.5.13 已修复相关路径；隔离虚拟机上的测试不能证明所有旧固件或车型可用。作者亦在 [issue #11](https://github.com/Kaiser-DMr/Tesla-USB-Root/issues/11) 中指出 2026.38.300 不受支持。当前项目的实车验证不代表该上游工具已在同一车辆和固件上验证。使用和再分发前请查阅上游 [许可条款](https://github.com/Kaiser-DMr/Tesla-USB-Root/blob/main/LICENSE)。
