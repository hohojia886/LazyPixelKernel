# Changelog

This file records the architectural baseline, non-obvious design constraints, and chronological change history of `LazyPixelKernel`. It is structured so future AI coding agents and human maintainers can quickly reconstruct intent, invariants, and trade-offs before modifying code.

---

## Format & Maintenance Guide (For AI Agents and Maintainers)

When making non-trivial changes to this repository, prepend a new dated section (`## [YYYY-MM-DD] <Short Title>`) right below **Repository Invariants & Non-Obvious Design Decisions**, using these subsections:

- **Summary**: 1–3 sentences stating what changed and why.
- **Changes**: Bullet list grouped by component (`patches/`, `scripts/`, `packaging/`, `.github/workflows/`, docs) with exact file paths, symbol/config names, and pinned versions/SHAs/checksums where applicable.
- **Rationale & Rejected Suggestions**: Any design trade-offs or external recommendations intentionally declined (and why).
- **Verification**: Exact commands/checks executed and observed outcomes.

Keep this file strictly factual, concise, and in English so any agent session can parse it unambiguously alongside [`README.md`](README.md) and [`BBRv3.md`](BBRv3.md).

---

## Repository Invariants & Non-Obvious Design Decisions

Before altering patches, Kconfig flags, packaging scripts, or workflows, preserve or consciously re-evaluate these invariants:

1. **Pure GKI `boot`-only boundary (no rootkit/vendor-invasive hooks)**
   - Repacks only kernel `Image` into `boot` via AnyKernel3 (`BLOCK=boot`), leaving `init_boot`, `vendor_boot`, `vendor_kernel_boot`, `vendor_dlkm`, `system_dlkm`, and `dtbo` untouched.
   - Banned config patterns enforced by [`scripts/verify-kernel.py`](scripts/verify-kernel.py): `KERNELSU`, `SUSFS`, `SCHED_BORE`, `*_KSU*`.
   - Module signing and ABI protections preserved: `CONFIG_MODVERSIONS=y`, `CONFIG_MODULE_SIG=y`, `CONFIG_MODULE_SIG_PROTECT=y`, and `CONFIG_KPROBES=y` (`SCHEDSTATS` remains untouched/stock).
   - Zero KMI CRC drift required across both `common/android/abi_gki_aarch64.stg` and `common/android/abi_gki_aarch64_pixel` (via `#ifndef __GENKSYMS__` and `ANDROID_KABI_USE` guards in `patches/0001-*`).

2. **Why `patches/0003-*` deletes `CONFIG_CRYPTO_CCM/CMAC/MD5` from `gki_defconfig`**
   - In AOSP `android14-6.1` (`fs/smb/client/Kconfig`), `config CIFS` executes `select CRYPTO_MD5`, `select CRYPTO_CMAC`, and `select CRYPTO_CCM`.
   - Keeping those three lines explicitly in `arch/arm64/configs/gki_defconfig` alongside `CONFIG_CIFS=y` violates normalized `savedefconfig` and causes Kleaf's `check_defconfig` step to fail.
   - Do **not** restore them in `patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch`. Their compiled `=y` presence is asserted in generated `.config` by `REQUIRED_CONFIG_LINES` in [`scripts/verify-kernel.py`](scripts/verify-kernel.py).

3. **Why `patches/0004-*` disables `gki_protected_exports_symbols`**
   - In AOSP `kernel/module/main.c`, `if (!mod->sig_ok && gki_is_module_protected_export(...)) return -EACCES;` blocks modules whose signatures fail verification against the kernel's ephemeral build key from exporting GKI protected symbols.
   - Because this Pure GKI `boot`-only kernel does not hold Google's release signing key and intentionally leaves stock `system_dlkm` intact, stock `system_dlkm` modules load with `mod->sig_ok == false` and fail with `-EACCES` unless protected exports enforcement is disabled.
   - `gki_module_unprotected.h` (`gki_is_module_unprotected_symbol`) and `CONFIG_MODULE_SIG=y` / `CONFIG_MODULE_SIG_PROTECT=y` remain active. Emptying `ABI_PROTECTED_EXPORTS_FILE` produces a zero-sized `gki_protected_exports_symbols` symbol (`size=0`) in `vmlinux`.

4. **Network & CAKE defaults (`patches/0002-*`, `patches/0005-*`)**
   - `net.ipv4.tcp_ecn` is intentionally left at AOSP stock (`2` in Linux/Android GKI) — forcing `1` caused media playback stalls on real-world servers/middleboxes during hardware testing.
   - `patches/0002-net-sched-auto-attach-CAKE-qdisc-on-tethering.patch` hooks `ap_br_*`, `ncm[0-9]*`, and `rndis[0-9]*` using `diffserv3`, `triple-isolate`, and `nat` in unshaped mode (`rate_bps = 0`, intentionally without a `module_param` limiter).

5. **Pre-flash kernel version guard (`packaging/anykernel.sh.in`)**
   - Unpacks target `$SPLITIMG/kernel` first (falls back to `uname -r` only if absent) and **aborts** on `major.minor != @KMAJOR@` (`6.1`).
   - Within `6.1.x`, KMI stability permits cross-patchlevel flashing, so an exact `@KVER@` mismatch prints a **warning** rather than aborting, preserving user flexibility while nudging users toward matching their stock `6.1.x`.

6. **CI, Script & Documentation Invariants**
   - Workflow triggers: scheduled cron (`build-6.1.yml`) + `workflow_dispatch` only; **never** add a `push` trigger.
   - Build flags: keep `--config=stamp --config=fast --lto=thin` and cache **only** `/tmp/pkg_cache` (never Bazel/Kleaf outputs).
   - Window policy: track latest `4` certified `android14-6.1-YYYY-MM` branches (`scripts/check-upstream.sh`), rebuilding missing releases sequentially in ascending month order (`max-parallel: 1`).
   - File permissions: keep mode `100755` on `packaging/make-zip.sh`, `scripts/apply-patches.sh`, `scripts/check-upstream.sh`, and `scripts/verify-kernel.py`.
   - Do not rename `patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch`.
   - Keep `README.md` (100% English except line-3 switcher) and `README_ZHT.md` (Traditional Chinese) synchronized.

---

## [2026-12-16] Verification Hardening, Supply-Chain Pinning, Patchlevel Warning, and AI Changelog

### Summary
Audited an external static code review against actual AOSP `android14-6.1` kernel sources and CI build logs (`actions/runs/49227410486`). Implemented high-value verification hardening, external dependency pinning with SHA256 verification, a non-blocking `6.1.x` patchlevel mismatch warning in AnyKernel3, and created this structured `CHANGELOG.md`. Kernel patches (`patches/0001`–`0005`) were verified sound and left untouched.

### Changes

- **`scripts/verify-kernel.py`**
  - Added `CONFIG_CRYPTO_CCM=y`, `CONFIG_CRYPTO_CMAC=y`, and `CONFIG_CRYPTO_MD5=y` to `REQUIRED_CONFIG_LINES` to assert in `.config` that `CONFIG_CIFS=y` continues to pull in all three algorithms.
  - Added strict `parse_sha256_file()` helper requiring single-line 64-char hex digest format and exact target filename match.
  - Hardened `verify_vmlinux_symbols()` (review §2.1): fail immediately if zero symbol table matches for `gki_protected_exports_symbols` (or `.llvm.*` variants) exist or if any matched line is malformed; log matched symbol names cleanly while enforcing `size == 0`.
  - Hardened `verify_kmi()` (review §2.2, §9.2):
    - Added `pix_stg_missing = [s for s in pixel_syms if s not in stg_crcs]` check and made it a failure condition (verified `0` missing across `2026-03_r26`, `2026-06_r22`, `2026-09_r11`, `2026-12_r1`).
    - Rejected empty `symvers` / `stg_crcs` / `pixel_syms`, malformed `Module.symvers` lines, nested or unclosed `elf_symbol {` blocks, malformed key-value lines inside `elf_symbol` blocks, and defined STG entries missing `name`/`crc`.
  - Hardened `verify_zip()` (review §2.3, §9.1, §2.4):
    - Made `.zip.sha256` sidecar mandatory and format-validated via `parse_sha256_file()`.
    - Validated internal `Image.sha256` format and filename (`Image`) via `parse_sha256_file()`.
    - Added `safe_extract_zip()`: runs `zf.testzip()`, rejects duplicate entries, absolute paths, Windows drive/backslash paths, `..` traversal, symlinks, and `realpath` escapes before extraction.
    - Verified `anykernel.sh` contains both the `@KMAJOR@` abort check and `@KVER@` patchlevel warning check.

- **`packaging/anykernel.sh.in`** (review §2.4 Option A)
  - Retained hard `abort` when target `cur_kmajor != "@KMAJOR@"` (`6.1`).
  - Added `ui_print` warning when `cur_kver != "@KVER@"` within `6.1.x`, while allowing installation to proceed.

- **`packaging/make-zip.sh`** (review §3.1, §3.2)
  - Replaced mutable `AnyKernel3` `refs/heads/master.tar.gz` URL with immutable commit tarball `41f04bdb4ee30a44e429c2c1131d5e8bb32b15f1` (`AK3_SHA256=792b37fec7d1221570a4f1deb777a2d2cb8261596b1465a70bd7abfb30e268a2`).
  - Pinned Magisk `v31.0` APK checksum (`MAGISK_SHA256=2c8a488b9a5293e578e95ae4f07e3c57aba4feec4a52ca4dd852a2692d6dd4e8`), retaining cache filename `Magisk-v31.0.apk` for `_build-gki.yml` compatibility.
  - Added `verify_sha256()` verifying both fresh downloads (written via `.tmp` atomic move) and cached files, removing corrupt artifacts on mismatch.
  - Note: `.github/workflows/_build-gki.yml` hashes `lazy-src/packaging/make-zip.sh` in the `/tmp/pkg_cache` key, so cache invalidation happens automatically.

- **`.github/workflows/_build-gki.yml`** (review §3.3, §3.4)
  - Pinned GitHub Actions steps to full commit SHAs:
    - `actions/checkout@11d5960a326750d5838078e36cf38b85af677262` (`v4.4.0`)
    - `actions/cache@0057852bfaa89a56745cba8c7296529d2fc39830` (`v4.3.0`)
    - `actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02` (`v4.6.2`)
  - Replaced unpinned `storage.googleapis.com/git-repo-downloads/repo` launcher download with immutable AOSP `git-repo` tag `v2.71` (`REPO_SHA256=05f571deafd6ed6da0d20fa707dde29aa5624dbf35553d697a40dbdd4c8d178a`) and `sha256sum -c` verification.
  - Updated Release notes feature line to describe the `major.minor` abort + patchlevel warning behavior.

- **Documentation**
  - Created [`CHANGELOG.md`](CHANGELOG.md) and linked it in [`README.md`](README.md) and [`README_ZHT.md`](README_ZHT.md).
  - Updated pre-flash safety guard descriptions in [`README.md`](README.md) and [`README_ZHT.md`](README_ZHT.md).

### Rationale & Rejected Suggestions
- **Review §7 (restore `CONFIG_CRYPTO_CCM/CMAC/MD5` in `patches/0003-*`)**: Rejected. Confirmed in AOSP `fs/smb/client/Kconfig` that `config CIFS` selects all three options; re-adding them to `gki_defconfig` breaks Kleaf `check_defconfig`. Added `.config` assertions in `verify-kernel.py` instead.
- **Review §4 (narrow scope of `patches/0004-*`)**: Rejected. Confirmed in AOSP `kernel/module/main.c` (`!mod->sig_ok && gki_is_module_protected_export(...)`) that disabling protected exports enforcement is structurally required for Pure GKI `boot`-only builds pairing an unsigned-by-Google `Image` with stock `system_dlkm`.
- **Review P2 SBOM / JSON manifests**: Skipped as unnecessary complexity for this single-maintainer GKI patchset; upstream branch, tag, `common` SHA, KREL, and ZIP SHA256 are already recorded per release.
- **AnyKernel3 sublevel lock (§2.4)**: Chose warn-and-continue (`Option A`) over strict sublevel `abort` to preserve GKI KMI cross-sublevel testing flexibility while alerting users who flash a mismatched `6.1.x`.

### Verification
- `bash -n` on `packaging/make-zip.sh`, `scripts/apply-patches.sh`, `scripts/check-upstream.sh`.
- `python3 -m py_compile` on `scripts/verify-kernel.py` + workflow YAML parsing check.
- `git diff patches/` verified empty (`0001`–`0005` untouched).
- End-to-end test of `packaging/make-zip.sh` (cold download + SHA256 verify, warm cache hit + SHA256 verify, negative corrupted-tarball rejection) and Option A shell guard behavior (`6.1.182`, `6.1.172`, `6.6.50`).
- Positive and negative unit tests of `scripts/verify-kernel.py` (`verify_config`, `verify_vmlinux_symbols`, `verify_kmi`, `verify_zip` including Zip Slip / duplicate entry / symlink / missing sidecar / invalid hex / malformed STG checks).
- Verified pinned `git-repo` `v2.71` download, SHA256 check, and `py_compile`.

---

## [2026-12-14] Initial Release (`dae34a3`)

### Summary
Established the clean Pure GKI (`android14-6.1`) baseline repository and published initial certified builds across the 4-branch sliding window.

### Baseline Components
- **Kernel Patches (`patches/`)**
  - `0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`: TCP BBRv3 with `bbr3_sock_priv` lifecycle guard (see [`BBRv3.md`](BBRv3.md) / [`BBRv3_ZHT.md`](BBRv3_ZHT.md)) and `#ifndef __GENKSYMS__` / `ANDROID_KABI_USE` KMI preservation.
  - `0002-net-sched-auto-attach-CAKE-qdisc-on-tethering.patch`: Auto-attaches `cake` (`diffserv3`, `triple-isolate`, `nat`, unshaped) on `ap_br_*`, `ncm[0-9]*`, and `rndis[0-9]*` tethering interfaces.
  - `0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch`: Enables `bbr3` default (`bbr`/`westwood`/`cubic` built-in), `fq` default qdisc, `NET_SCH_CAKE`, TTL/HL netfilter targets & matches, `NTFS3_FS` + `NTFS3_LZX_XPRESS`, `CIFS`, `WQ_POWER_EFFICIENT_DEFAULT`, and `KFENCE_DEFERRABLE`.
  - `0004-gki-disable-protected-exports-enforcement.patch`: Empties `gki_protected_exports_symbols` for stock `system_dlkm` compatibility in `boot`-only mode.
  - `0005-kernel-optimize-power-and-network-defaults.patch`: Sets `sysctl_tcp_slow_start_after_idle = 0` and `sysctl_stat_interval = 5 * HZ` while keeping `net.ipv4.tcp_ecn` at stock (`2`).
- **Automation, Packaging & Verification**
  - `scripts/check-upstream.sh`, `scripts/apply-patches.sh`, `scripts/verify-kernel.py`.
  - `packaging/make-zip.sh`, `packaging/anykernel.sh.in` (Pixel 7 `gs201`, Pixel 8 `zuma`, Pixel 9 `zumapro` — 14 device codenames).
  - `.github/workflows/build-6.1.yml` & `.github/workflows/_build-gki.yml` tracking the latest 4 certified branches sequentially.
- **Initial CI Run (`actions/runs/49227410486`) & Releases**
  - Published `v6.1.162-2026-03-r26`, `v6.1.172-2026-06-r22`, `v6.1.176-2026-09-r11`, and `v6.1.182-2026-12-r1` (`Latest`) with 0 KMI missing/mismatches.
