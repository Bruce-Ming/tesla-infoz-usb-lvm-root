# Offline PlaidBox assets

The files in this directory come from the official PlaidBox v2.9.9 release:

- Project: https://github.com/jiahao2333/PlaidBox (AGPL-3.0)
- Installer: https://plaidbox.lolis.in/install.sh
- Bundle: https://plaidbox.lolis.in/official-v2/installer/plaidbox-infoz-cn-v2.9.9.tar.gz
- Signature: https://plaidbox.lolis.in/official-v2/installer/plaidbox-infoz-cn-v2.9.9.tar.gz.sig

`build` patches `install.sh` at build time so the two download calls copy the
local `pb_bundle.tar.gz` and `.sig` instead of using curl; the official
ECDSA P-256 signature is still verified against the public key embedded in the
installer. See the repository root `THIRD_PARTY_NOTICES.md` and
`licenses/AGPL-3.0.txt`.
