# Intel Atom MCU2 实验性适配说明

> 仅限自有或已获明确授权的车辆用于安全研究。Atom 配置目前为**实验性、未实车验证**，请先在 P 档用 `root_verify_atom.img` 确认，再考虑安装镜像。

## 基准

- AMD 基线：`usb-lvm-tool/assets/B_66030_v3.img.gz`，Tesla `2026.26.300.12` INFOZ（AMD Ryzen，x86_64），已实车验证。
- Atom 指的是 Tesla **Intel Atom MCU2（`ice`）**车机平台，与 AMD Ryzen INFOZ 同为 x86_64，但固件、用户空间、LVM 构建和堆布局不同，AMD 候选不能直接复用。

## PE 覆写值

`B_66030` 的恶意 LVM metadata 中有一组 `stripes = [ "pvX", PE, ... ]` 列表。`pe49 / pe55 / pe59 / pe61` 是其中 **0-based** 索引对应的 Physical Extent 值（即第 50 / 56 / 60 / 62 个 pair 的第二个数字）。

| 索引 | AMD B_66030 | Atom 实验值 |
|---|---|---|
| pe49 | `0x65e07` (417287) | `0x69c77 + 0x1a0 = 0x69e17` (433687) |
| pe55 | `0xffee4f4` (268362996) | `0xffee4f4`（不变） |
| pe59 | `0xffb6204` (268132868) | `0xffb6204`（不变） |
| pe61 | `0xfe36c71` (266562673) | `0xfe3cb29` (266586921) |

在 44 个 AMD 候选 blob 中，filter 偏移与 pe49 存在固定关系：

```text
filter_offset = pe49 + 0x229
```

因此 Atom 实验值对应的推导值：

```text
filter_offset = 0x69e17 + 0x229 = 0x6a040
```

这是根据 AMD 候选规律推导的，**不是 Atom 实车验证结论**。

## 工具实现

`usb-lvm-tool/usb_lvm_tool.py` 新增了 Atom profile：

- 定位 `B_66030_v3.img.gz` 内的 LVM2 MDA header（`MDA_HEADER_SIZE = 512`）；
- 在活动 metadata 的 `stripes = [...]` 中替换 pe49 / pe55 / pe59 / pe61 数值；
- 按 LVM2 `calc_crc` 算法（反射 CRC-32，poly `0xEDB88320`，初始值 `0xF597A6CF`，无最终异或）重算：
  - MDA header 的 checksum（偏移 0）；
  - active raw_locn 的 checksum（MDA 偏移 56）；
- 保持 metadata 长度不变（替换值位数相同），不改变 LBA 布局；
- 继续复用同一套 LBA 0 loader、LBA 131072 root agent 和 LBA 262144 离线 PlaidBox payload。

构建命令：

```bash
cd usb-lvm-tool
python3 usb_lvm_tool.py build --platform all      # 同时生成 AMD 和 Atom 镜像
python3 usb_lvm_tool.py build --platform atom     # 只生成 Atom 实验镜像
```

输出：

| 文件 | 说明 |
|---|---|
| `out/root_verify.img` | AMD 已验证 root 验证镜像 |
| `out/plaidbox_install.img` | AMD 已验证安装镜像 |
| `out/root_verify_atom.img` | Atom 实验性 root 验证镜像（已重算 LVM checksum） |
| `out/plaidbox_install_atom.img` | Atom 实验性安装镜像 |

Atom 测试流程：

```bash
python3 usb_lvm_tool.py flash --disk /dev/diskN --image out/root_verify_atom.img
# P 档插车机 -> 拔下 -> 插回 Mac
python3 usb_lvm_tool.py inspect --disk /dev/diskN
```

如果 `inspect` 在 LBA 131072 看到 `MARKER-... / uid=0(root)`，才说明 Atom 上 LVM 路径命中；否则改用 `Kaiser-DMr/Tesla-USB-Root` 的 udev `REMOVE_CMD` 路线（仅适用于未修复该路径的旧固件，如 Intel MCU2 `2026.26.200.11`，`2026.38.5.13` 起已修复）。

## 未验证与风险

- 这些 Atom PE 数值来自社区分享，**未在本项目、真车或公开仓库中完成端到端验证**。
- Atom 固件的 LVM 版本、udev 环境变量数量、glibc 堆布局可能与数值来源不同；如果固件版本不匹配，仍可能失败。
- 不要仅凭这四个数字就认为 Atom 已 root；必须完整验证 metadata checksum、filter 偏移和实际 `uid=0(root)` 证据。
- 操作时保持 P 档，使用独立 U 盘并备份原始内容；不要在行驶中操作。
