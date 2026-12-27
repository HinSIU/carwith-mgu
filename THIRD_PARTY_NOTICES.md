# Third-Party Notices

CarWith MGU Bridge is licensed under GPL-3.0-only. See `LICENSE`.

This project is an independent implementation and does not include or modify
the source tree of `mgu-carlife-plus`, `idrive-apps` or `idrive7-cockpit-plus`.

## Protocol and design references

- **JackieZ123430/mgu-carlife-plus** (GPL-3.0-only): prior protocol
  observations and deployment context for the P18 MGU baseline. The display
  adapter source `packages/receiver-tool/display/factory-bridge.c` and prebuilt
  `payload/display/factory-bridge.so` are reused under GPL-3.0-only from that
  project; see `packages/receiver-tool/display/NOTICE.md`. The Bluetooth media
  source selector `payload/mediasource/carlife_media_source.js` and SOME/IP
  interface config `payload/mediasource/native-menu-config.json` are adapted
  from that GPL-3.0-only project. The P18 Bluetooth/wpa_supplicant Wi-Fi Direct
  helpers `payload/direct/p18_bluetooth.py`, `payload/direct/carlife_wpa_dbus.py`
  and `payload/direct/carlife_direct.py` are adapted from the same project;
  see `packages/receiver-tool/direct_source_notice.md`.
- **robertnisipeanu/idrive-apps** (MPL-2.0 for `cluster_render_client.js`;
  GPL-3.0-or-later for the cluster-render service): `payload/cluster/cluster_render_client.js`
  is copied unmodified from the idrive-apps cluster-render JS client; see
  `payload/cluster/LICENSE-MPL-2.0.txt`.
- **notmasteryet/jpeg-js** (Apache-2.0): `payload/cluster/jpeg_decoder.js` is the
  pure-JavaScript JPEG decoder from jpeg-js (with the thumbnail option used by
  the head-unit ecosystem); see `payload/cluster/LICENSE-Apache-2.0.txt`.
- **Noto Sans CJK / Source Han Sans** (SIL Open Font License 1.1): the R8 glyph
  atlas `payload/cluster/font-atlas.bin.gz` and `font-meta.json` are generated
  from the OFL font; see `payload/cluster/LICENSE-NotoSansCJK.txt`.
- **robertnisipeanu/idrive-apps** (MPL-2.0 for `cluster_render_client.js` and
  related protocol documentation): reference for the `cluster-render` service
  protocol and MGU packaging patterns. The MPL-2.0 client file is not included
  yet; if reused later, keep its MPL-2.0 notice and source availability. OAP
  platform interface metadata (`packages/projection-app/platform/manifest.json`
  and `permissions.json`) is derived from the idrive7-apps kit/platform data
  used by the MGU app packages.
- **Hyperionism/idrive7-cockpit-plus** (GPL-3.0-only): design reference for
  instrument-cluster/HUD layout, `cluster-render` layer usage and navigation
  rendering. No source files are copied in WP0/WP1.

## Runtime dependencies

- MGU Python 3 environment (provided by `mgu-python` on the head unit)
- Node.js 8.16.2 / ES2017 compatibility is required for future MGU app code
- Existing optional MGU components (`mgu-uplink`, `cluster-render`) are runtime
  dependencies of specific modes/features and are not bundled here.
