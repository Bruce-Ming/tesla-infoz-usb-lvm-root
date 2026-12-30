# Third-Party Notices

## PlaidBox

- Project: <https://github.com/jiahao2333/PlaidBox>
- License: GNU Affero General Public License v3.0 (AGPL-3.0)
- License text: [`licenses/AGPL-3.0.txt`](licenses/AGPL-3.0.txt)
- Files in this repository:
  - `usb-lvm-tool/assets/install.sh` — copy of the official installer from
    `https://plaidbox.lolis.in/install.sh` (v2.9.9), with the two network
    download lines patched at build time to copy local offline files; all other
    logic and the ECDSA P-256 signature verification are unchanged.
  - `usb-lvm-tool/assets/pb_bundle.tar.gz` — official signed installer bundle
    `official-v2/installer/plaidbox-infoz-cn-v2.9.9.tar.gz` (SHA-256
    `66e47a271cdc3cd89a0e05b8eabd53aac8c754300b660f19580a4e7584f295dd`).
  - `usb-lvm-tool/assets/pb_bundle.tar.gz.sig` — official detached signature
    of the above bundle.

Source code for PlaidBox is available at the upstream project link above.
These third-party files remain under AGPL-3.0; the MIT license in `LICENSE`
applies only to the original code and documentation of this repository.


## Research and acknowledgements

- Tesla-CMD: <https://github.com/Kaiser-DMr/Tesla-CMD>; related graphical tool: <https://github.com/Kaiser-DMr/Tesla-USB-Root>. Thanks to their authors for publishing their work.
- esp32-lvm-gadget: <https://github.com/rapRabbit/esp32-lvm-gadget>. Thanks to its author for the ESP32-S3 research, firmware, telemetry, candidate data and on-car evidence. The base image in `usb-lvm-tool/assets/B_66030_v3.img.gz` originates from that repository. Refer to upstream for its original files and licensing.

These acknowledgements describe research context; the Tesla-CMD and LVM paths are distinct and do not imply a direct code lineage.
