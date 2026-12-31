# tesla-infoz-usb-lvm-root

English | [简体中文](README.md)

> **For security research and technical learning on vehicles you own or are explicitly authorized to work on.** Root access and system modifications may cause vehicle malfunction, data loss, or loss of warranty coverage. Read [DISCLAIMER.md](DISCLAIMER.md) before use. This project is not affiliated with or endorsed by Tesla, Inc. or the author of PlaidBox.

Research materials and tools for an LVM2 physical-volume privilege escalation on **Tesla 2026.26.300.12 (INFOZ / AMD Ryzen, x86_64)**, with an **experimental Intel Atom MCU2 profile** (not yet validated on a vehicle). The project packages a direct USB-drive workflow: build and flash an image, install PlaidBox offline, then read the installation status and logs back on a Mac. No ESP32 or vehicle network connection is required for this workflow.

## Vehicle test

On December 30, 2026, the workflow was tested on one Tesla INFOZ system running 2026.26.300.12 with a 32.8 GB USB drive. The recorded results include:

- `PLAIDBOX_USB_RESULT rc=0` and `uid=0(root) gid=0(root)`.
- Kernel: `Linux infoz 5.4.302-INFOZ #1 SMP PREEMPT Tue Jan 1 00:00:00 UTC 1980 x86_64`.
- PlaidBox v2.9.9 signature verification and installation succeeded; the log records a Park safety interlock check and QtCar UI restart.

See the [status record](docs/vehicle-install-status-2026-12-30.txt) and [installation log](docs/vehicle-install-log-2026-12-30.txt). Compatibility with other versions or vehicles has not been verified.

## How it works

The image uses an existing LVM2 physical-volume research artifact. When the vehicle scans the USB drive, the loader starts an agent that extracts the offline payload, verifies the official PlaidBox bundle signature, and runs its installer. The agent writes status and logs back to the drive for inspection on a Mac. The [Chinese README](README.md) documents the image layout and trigger chain in more detail.

## Repository contents

| Path | Description |
| --- | --- |
| `usb-lvm-tool/` | USB image building, flashing, inspection, and offline assets. |
| `usb-lvm-tool/usb_lvm_tool.py` | Python CLI with `build`, `flash`, and `inspect` commands. |
| `images/` | Prebuilt gzip-compressed images for direct download and flashing (see `images/README.md` and `SHA256SUMS.txt`). |
| `docs/` | Vehicle test records, SSH / Tailscale notes, and the [experimental Atom profile notes](docs/atom-profile.md). |
| `licenses/` | Third-party licenses, including AGPL-3.0. |

## Quick start

The build uses Python 3; flashing and inspection use macOS disk tools. **Flashing overwrites the target USB drive.** Identify the correct external disk and back up its contents first. Replace `/dev/diskN` below with the verified disk identifier; do not copy it literally.

```bash
cd usb-lvm-tool
python3 usb_lvm_tool.py build
python3 usb_lvm_tool.py flash --disk /dev/diskN --image out/plaidbox_install.img
```

With the vehicle stationary in Park, insert the drive and wait for the installer. Remove it, reconnect it to the Mac, verify its disk identifier again, and inspect the results:

```bash
python3 usb_lvm_tool.py inspect --disk /dev/diskN
```

The build also produces `out/root_verify.img` for staged root verification, plus experimental Atom images (`out/root_verify_atom.img` and `out/plaidbox_install_atom.img`). Prebuilt gzip-compressed images are committed under `images/` so users can download and flash directly; `flash --image` accepts both `.img` and `.img.gz`. See the [tool documentation](usb-lvm-tool/README.md), [Atom profile notes](docs/atom-profile.md), and [main Chinese README](README.md) for details.

## Credits

This work builds on published research and tools. Thanks to the authors of [Tesla-CMD](https://github.com/Kaiser-DMr/Tesla-CMD), [Tesla-USB-Root](https://github.com/Kaiser-DMr/Tesla-USB-Root), [esp32-lvm-gadget](https://github.com/rapRabbit/esp32-lvm-gadget), and [PlaidBox](https://github.com/jiahao2333/PlaidBox). Their approaches, supported firmware versions, and verification results differ; consult each project for its own scope. The bundled PlaidBox v2.9.9 assets retain the official signature verification; this project adapts the installer to use local offline files.

## Authorization and safety

Use only on vehicles you own or have explicit written authorization to modify, and comply with local laws and PlaidBox's authorization requirements. System modifications may render a vehicle system unusable or have other unexpected effects. Prepare a backup and recovery plan. Do not perform these operations while driving or while the vehicle is moving. Read the complete [disclaimer](DISCLAIMER.md).

## License

Original project code and documentation are licensed under the [MIT License](LICENSE). PlaidBox-derived files in `usb-lvm-tool/assets/` and their derivatives are subject to AGPL-3.0; see [third-party notices](THIRD_PARTY_NOTICES.md) and [licenses](licenses/). Third-party names and trademarks belong to their respective owners.
