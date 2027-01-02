# 预构建镜像（可直接下载刷写）

本目录包含已构建好的 U 盘整盘镜像（gzip 压缩），由 `usb-lvm-tool/usb_lvm_tool.py build` 生成；它们也发布在 [Releases v1.0.0](https://github.com/Bruce-Ming/tesla-infoz-usb-lvm-root/releases/tag/v1.0.0) 页面。

| 文件 | 平台 | 状态 | 用途 |
|---|---|---|---|
| `plaidbox_install.img.gz` | AMD Ryzen INFOZ (2026.26.300.12) | ✅ 实车已验证 | 权限获取 + 离线安装 PlaidBox v2.9.9 |
| `root_verify.img.gz` | AMD Ryzen INFOZ (2026.26.300.12) | ✅ 实车已验证 | 仅验证最高权限（写 marker 到 LBA 131072） |
| `plaidbox_install_atom.img.gz` | Intel Atom MCU2 | ⚠️ 实验性，未实车验证 | Atom PE 覆写 profile 权限获取 + 离线安装 PlaidBox |
| `root_verify_atom.img.gz` | Intel Atom MCU2 | ⚠️ 实验性，未实车验证 | Atom PE 覆写 profile 仅验证最高权限 |

`SHA256SUMS.txt` 为以上 `.img.gz` 文件的校验值。

## 下载与校验

```bash
# 例如下载 AMD 安装镜像
curl -fL -O https://raw.githubusercontent.com/Bruce-Ming/tesla-infoz-usb-lvm-root/main/images/plaidbox_install.img.gz
curl -fL -O https://raw.githubusercontent.com/Bruce-Ming/tesla-infoz-usb-lvm-root/main/images/SHA256SUMS.txt
shasum -a 256 -c SHA256SUMS.txt --ignore-missing
```

## 刷入 U 盘

先确认目标外置磁盘标识（例如 `/dev/disk12`），以下操作会清空 U 盘开头并覆盖整盘 PV 布局：

```bash
# 方式 A（推荐）：工具会自动解压 .img.gz、刷写、回读校验并弹出
cd usb-lvm-tool
python3 usb_lvm_tool.py flash --disk /dev/disk12 --image ../images/plaidbox_install.img.gz

# 方式 B：手动刷写（macOS raw disk）
gzip -dc images/plaidbox_install.img.gz | sudo dd of=/dev/rdisk12 bs=4m
```

刷写后拔下 U 盘，P 档插入车机等待 1–2 分钟，拔下插回 Mac 后读取状态：

```bash
cd usb-lvm-tool
python3 usb_lvm_tool.py inspect --disk /dev/disk12
```

⚠️ 仅限自有或已明确授权的车辆；Atom 镜像为实验性适配，建议先用 `root_verify_atom.img.gz` 验证。详见仓库根目录 `DISCLAIMER.md` 与 `docs/atom-profile.md`。
