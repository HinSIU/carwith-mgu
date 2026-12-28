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
  instrument-cluster/HUD layout, `cluster-render` layer usage, navigation
  rendering, and the right-wing TPMS/BC widget concept. The vehicle signal
  catalog (`payload/cluster/vehicle_manifest.json`) and signal decoding logic
  in `payload/cluster/vehicle_bridge.js` are adapted from that project's
  SOME/IP `signals.js` (TPMS, CDS/CDS2, Vehicle2, FES, KombiIF, BasicDataSet,
  EnvironmentalInformation). The read-only UDS over TASU diagnostic helper
  `payload/cluster/tasu_diag.js` (InternalTasu `sendTasuRequest` /
  `sendTasuResponse`, DID/OBD recipes for 12V voltage, DME fuel rate and EGS
  transmission oil temperature) is adapted from that project's
  `kit/runtime/diag.js`, `readonly-diag.js` and `dids.js` under GPL-3.0-only.
  The top-down vehicle sprite `payload/cluster/car_schematic.js` is reused
  unmodified from that project's `apps/id7_cockpit_plus/car_schematic.js`
  (GPL-3.0-only). The head-unit unit decoding/conversion logic in
  `payload/cluster/units.js` and the BC three-card layout follow that project's
  `units.js` and right-wing TPMS/trip widget under GPL-3.0-only.
- **cauliflowermossgrape/idrive7-apps** (MIT License, Copyright (c) 2026
  cauliflowermossgrape; Copyright (c) 2026 小白151 / GitHub: JackieZ123430):
  `payload/cluster/someip_gen.js` is adapted from `kit/tools/oapgen/gen.js` for
  generating SOME/IP proxy configs with the head unit's own generator bundle.
  The MIT permission notice is reproduced below.
- **Open-Meteo** (<https://open-meteo.com/>): weather data used by
  `payload/cluster/weather_fetch.py`; Open-Meteo data is provided under
  CC BY 4.0. No API key or bundled data is included.
- **NetEase Cloud Music public lyric endpoints** (<https://music.163.com/>):
  `payload/cluster/lyrics_fetch.py` queries the public search and lyric JSON
  endpoints at runtime for the next-line lyric preview; no account, API key,
  song audio or lyric data is bundled in this repository.
- **Project Nayuki qrcodegen** (MIT License, Copyright (c) Project Nayuki,
  <https://www.nayuki.io/page/qr-code-generator-library>):
  `packages/projection-app/src/qrcodegen.js` is the JavaScript QR Code
  generator library (v1.5.0 with the CommonJS export line), included to render
  the debug-page QR code on the MGU app; the MIT notice is retained in the
  file header.

### MIT License (cauliflowermossgrape/idrive7-apps)

Copyright (c) 2026 cauliflowermossgrape
Copyright (c) 2026 小白151 (GitHub: JackieZ123430), Chinese translation

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Runtime dependencies

- MGU Python 3 environment (provided by `mgu-python` on the head unit)
- Node.js 8.16.2 / ES2017 compatibility is required for future MGU app code
- **robertnisipeanu/idrive-apps — `cluster-render@0.11.4.tgz`** (GPL-3.0-or-later
  for the cluster-render service; MPL-2.0 for the client JS inside it): the exact
  upstream release asset from
  `https://github.com/robertnisipeanu/idrive-apps/releases/download/cluster-render%400.11.4/cluster-render%400.11.4.tgz`
  (SHA-256 `8be89a9ee68ce7ec112682dab0ce2c19f244dc8beb68ccb28bfebfe185880269`) is
  vendored unmodified at `vendor/idrive-apps/cluster-render@0.11.4.tgz` only as a
  build fallback for the U盘 offline package when GitHub's asset CDN is
  unavailable; it is not modified or repackaged by this project.
- Existing optional MGU components (`mgu-uplink`, `cluster-render`) are runtime
  dependencies of specific modes/features and are not bundled here.
