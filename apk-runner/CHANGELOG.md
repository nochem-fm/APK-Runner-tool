# Changelog

The version is in `VERSION`; `apkrun --version` prints it, and every `report.json` carries it as `tool_version`
together with `schema_version` (the report format). `schema_version` goes up only when a field of `report.json`
changes meaning or is removed; new fields keep the number.

## 1.0.0 (2026-12-11)

First numbered version. What it holds:

- **Robolectric backend** (`apkrun smoke`, `run`, `selftest`, `inspect`): runs an APK, XAPK/APKM/APKS on the host
  JVM with the real Android framework (API 28 to 36); explore, screenshots, scenarios, simulated root shell.
- **Emulator backend** (`apkrun android setup|boot|status|run|stop`): real Android 11 (API 30, x86_64). Uses KVM
  when `/dev/kvm` is usable (boot in about 40 s) and software CPU emulation otherwise.
- **CI** (`.github/workflows/ci.yml`): selftest on API 28, 34 and 36, the sample apps with their expected counts,
  and a real emulator run of `good.apk` and `gestures.apk` with KVM.
- Downloads from the `deps-v1` release are checked against their sha256 before use.
- `report.json` has `tool`, `tool_version` and `schema_version` (1).
