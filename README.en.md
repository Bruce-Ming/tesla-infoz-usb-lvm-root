# tesla-infoz-usb-lvm-root

English | [简体中文](README.md)

> **For security research and technical learning on vehicles you own or are explicitly authorized to work on.** Root access and system modifications may cause vehicle malfunction, data loss, or loss of warranty coverage. Read [DISCLAIMER.md](DISCLAIMER.md) before use. This project is not affiliated with or endorsed by Tesla, Inc. or the author of PlaidBox.

Research materials and tools for an LVM2 physical-volume access research on **Tesla 2026.26.300.12 (INFOZ / AMD Ryzen, x86_64)**, with an **experimental Intel Atom MCU2 profile** (not yet validated on a vehicle). The project packages a direct USB-drive workflow: build and flash an image, install PlaidBox offline, then read the installation status and logs back on a Mac. No ESP32 or vehicle network connection is required for this workflow.

Explore more infotainment apps and developer resources in [Awesome Tesla Apps](https://github.com/Bruce-Ming/awesome-tesla-apps).

## Vehicle test

**User report:** A user reports that the project works on **2026.38.6 / AMD / HW4**. This report has not been independently verified by the project maintainers.

On December 30, 2026, the workflow was tested on one Tesla INFOZ system running 2026.26.300.12 with a 32.8 GB USB drive. The recorded results include:

- `PLAIDBOX_USB_RESULT rc=0` and `uid=0 gid=0（最高权限）`.
- Kernel: `Linux infoz 5.4.302-INFOZ #1 SMP PREEMPT Tue Jan 1 00:00:00 UTC 1980 x86_64`.
- PlaidBox v2.9.9 signature verification and installation succeeded; the log records a Park safety interlock check and QtCar UI restart.

See the [status record](docs/vehicle-install-status-2026-12-30.txt) and [installation log](docs/vehicle-install-log-2026-12-30.txt). Apart from the user report above, compatibility with other versions or vehicles has not been verified.

## How it works

The image uses an existing LVM2 physical-volume research artifact. When the vehicle scans the USB drive, the loader starts an agent that extracts the offline payload, verifies the official PlaidBox bundle signature, and runs its installer. The agent writes status and logs back to the drive for inspection on a Mac. The [Chinese README](README.md) documents the image layout and 触发程序 chain in more detail.

## Repository contents

| Path | Description |
| --- | --- |
| `usb-lvm-tool/` | USB image building, flashing, inspection, and offline assets. |
| `usb-lvm-tool/usb_lvm_tool.py` | Python CLI with `build`, `flash`, and `inspect` commands. |
| `images/` | Prebuilt gzip-compressed images for direct download and flashing; also attached to [GitHub Releases v1.0.0](https://github.com/Bruce-Ming/tesla-infoz-usb-lvm-root/releases/tag/v1.0.0) (see `images/README.md` and `SHA256SUMS.txt`). |
| `docs/` | Vehicle test records, SSH / Tailscale notes, and the [experimental Atom profile notes](docs/atom-profile.md). |
| `licenses/` | Third-party licenses, including AGPL-3.0. |

## Quick start

The build uses Python 3; flashing and inspection use macOS disk tools. **Flashing overwrites the target USB drive.** Identify the correct external disk and back up its contents first. Replace `/dev/diskN` below with the verified disk identifier; do not copy it literally.

```bash
cd usb-lvm-tool
python3 usb_lvm_tool.py build                      # AMD + experimental Atom profiles
# python3 usb_lvm_tool.py build --platform amd
# python3 usb_lvm_tool.py build --platform atom
python3 usb_lvm_tool.py flash --disk /dev/diskN --image out/plaidbox_install.img
```

With the vehicle stationary in Park, insert the drive and wait for the installer. Remove it, reconnect it to the Mac, verify its disk identifier again, and inspect the results:

```bash
python3 usb_lvm_tool.py inspect --disk /dev/diskN
```

### Prebuilt images (GitHub Releases v1.0.0)

No local build is required. The ready-to-flash images are attached to the [v1.0.0 release](https://github.com/Bruce-Ming/tesla-infoz-usb-lvm-root/releases/tag/v1.0.0) and also committed under `images/` (about 1.5 MB compressed in total):

| File | Platform | Status | Purpose |
| --- | --- | --- | --- |
| `plaidbox_install.img.gz` | AMD Ryzen INFOZ (2026.26.300.12) | ✅ Verified on vehicle | Root + offline PlaidBox v2.9.9 installation |
| `root_verify.img.gz` | AMD Ryzen INFOZ | ✅ Verified on vehicle | Elevated-access verification only (writes marker to LBA 131072) |
| `plaidbox_install_atom.img.gz` | Intel Atom MCU2 | ⚠️ Experimental, not validated on vehicle | Atom PE-override profile + offline PlaidBox installation |
| `root_verify_atom.img.gz` | Intel Atom MCU2 | ⚠️ Experimental, not validated on vehicle | Atom PE-override profile, elevated-access verification only |

`SHA256SUMS.txt` contains the SHA-256 checksums of the four `.img.gz` files.

```bash
# Download an image and checksums
curl -fL -O https://github.com/Bruce-Ming/tesla-infoz-usb-lvm-root/releases/download/v1.0.0/plaidbox_install.img.gz
curl -fL -O https://github.com/Bruce-Ming/tesla-infoz-usb-lvm-root/releases/download/v1.0.0/SHA256SUMS.txt
shasum -a 256 -c SHA256SUMS.txt --ignore-missing

# Flash directly (.img.gz is decompressed automatically, written, read back and verified)
cd usb-lvm-tool
python3 usb_lvm_tool.py flash --disk /dev/diskN --image ../images/plaidbox_install.img.gz
```

For the experimental Atom profile, validate elevated access first with `root_verify_atom.img.gz` and check the marker via `inspect` before trying the install image.

### Intel Atom (MCU2) experimental profile

The Atom profile patches the `B_66030` metadata `stripes` PE values to the community Atom values (`pe49=0x69e17`, `pe55=0xffee4f4`, `pe59=0xffb6204`, `pe61=0xfe3cb29`) and recomputes the LVM2 metadata and MDA header CRC32 checksums using `calc_crc` (poly `0xEDB88320`, initial `0xF597A6CF`). The derived filter offset is `0x6a040` (`pe49 + 0x229`). This profile has **not** been validated on a real Intel Atom vehicle; firmware/LVM builds may differ. See [Atom profile notes](docs/atom-profile.md) (Chinese) for details and risks.

The build also produces `out/root_verify.img` for staged elevated-access verification, plus experimental Atom images (`out/root_verify_atom.img` and `out/plaidbox_install_atom.img`). `flash --image` accepts both raw `.img` and compressed `.img.gz`. See the [tool documentation](usb-lvm-tool/README.md), [Atom profile notes](docs/atom-profile.md), and [main Chinese README](README.md) for details.

## Credits

This work builds on published research and tools. Thanks to the authors of [Tesla-CMD](https://github.com/Kaiser-DMr/Tesla-CMD), [Tesla-USB-Root](https://github.com/Kaiser-DMr/Tesla-USB-Root), [esp32-lvm-gadget](https://github.com/rapRabbit/esp32-lvm-gadget), and [PlaidBox](https://github.com/jiahao2333/PlaidBox). Their approaches, supported firmware versions, and verification results differ; consult each project for its own scope. The bundled PlaidBox v2.9.9 assets retain the official signature verification; this project adapts the installer to use local offline files.

## Authorization and safety

Use only on vehicles you own or have explicit written authorization to modify, and comply with local laws and PlaidBox's authorization requirements. System modifications may render a vehicle system unusable or have other unexpected effects. Prepare a backup and recovery plan. Do not perform these operations while driving or while the vehicle is moving. Read the complete [disclaimer](DISCLAIMER.md).

## License

Original project code and documentation are licensed under the [MIT License](LICENSE). PlaidBox-derived files in `usb-lvm-tool/assets/` and their derivatives are subject to AGPL-3.0; see [third-party notices](THIRD_PARTY_NOTICES.md) and [licenses](licenses/). Third-party names and trademarks belong to their respective owners.
