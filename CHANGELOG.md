# Changelog

English | [繁體中文](CHANGELOG_ZHT.md)

This file records `LazyPixelKernel`'s technical architecture, non-obvious design invariants, built-in kernel options, patch inventory, local build and verification commands, and chronological release history. It is structured so future AI coding agents and human maintainers can quickly reconstruct intent, invariants, and trade-offs before modifying code. Everyday installation instructions live in [README.md](README.md); BBRv3 architecture details live in [BBRv3.md](BBRv3.md).

---

## Maintenance Convention

For every non-trivial change, prepend a new dated section (`## [YYYY-MM-DD] <Short Title>`) below **Technical Reference**, documenting:

- **Summary** — 1–3 sentences stating what changed and why.
- **Changes** — Bullet list grouped by component (`patches/`, `scripts/`, `packaging/`, `.github/workflows/`, docs) with exact file paths, symbol/config names, and pinned versions/SHAs/checksums where applicable.
- **Rationale & Rejected Suggestions** — Key trade-offs or external recommendations intentionally declined (and why).
- **Verification** — Exact commands/checks executed, CI run IDs/URLs, and observed outcomes.

Keep this file strictly factual, concise, and in English (except the line-3 language switcher), and keep [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md) synchronized.

---

## Repository Invariants & Non-Obvious Design Decisions

Before altering patches, Kconfig flags, packaging scripts, or workflows, preserve or consciously re-evaluate these invariants:

1. **Pure GKI `boot`-only boundary (no rootkit/vendor-invasive hooks)**
   - Repacks only kernel `Image` into `boot` via AnyKernel3 (`BLOCK=boot`), leaving `init_boot`, `vendor_boot`, `vendor_kernel_boot`, `vendor_dlkm`, `system_dlkm`, and `dtbo` untouched.
   - Banned config patterns enforced by [`scripts/verify-kernel.py`](scripts/verify-kernel.py): `KERNELSU`, `SUSFS`, `SCHED_BORE`, `*_KSU*`.
   - Module signing and ABI protections preserved: `CONFIG_MODVERSIONS=y`, `CONFIG_MODULE_SIG=y`, `CONFIG_MODULE_SIG_PROTECT=y`, and `CONFIG_KPROBES=y` (`SCHEDSTATS` remains untouched/stock).
   - Zero KMI CRC drift required across both `common/android/abi_gki_aarch64.stg` and `common/android/abi_gki_aarch64_pixel` (via `#ifndef __GENKSYMS__` and `ANDROID_KABI_USE` guards in `patches/0001-*`).

2. **BBRv3 KMI-safe lifecycle & loss-hook design (`patches/0001-*`)**
   - `struct bbr3` (~152 B) is heap-allocated behind the 104-byte `icsk_ca_priv` via `struct bbr3_sock_priv` (`state`, `owner == sk`, `magic`) to prevent `sk_clone_lock()` aliasing and double-free.
   - All 10 registered `tcp_bbr_cong_ops` callbacks and loss hooks guard `if (!bbr || !bbr->initialized)` as defense-in-depth. On extreme OOM (`kzalloc` failure in `bbr3_init()`), built-in builds (`#ifndef MODULE`) additionally fall back to `inet_csk(sk)->icsk_ca_ops = &tcp_reno;` so the socket retains working congestion control instead of freezing its cwnd. `tcp_reno` is used (not `cubic`) because `cubictcp` in `net/ipv4/tcp_cubic.c` is `static` and stateful, whereas `tcp_reno` is Linux's standard stateless, zero-dependency built-in fallback (`net/ipv4/tcp_cong.c`, declared in `include/net/tcp.h`).
   - Loss-event dispatch in `tcp_notify_skb_loss_event()` checks the dedicated opt-in flag `TCP_CONG_WANTS_SKB_LOST` (`0x8`, added to `TCP_CONG_MASK` and `tcp_bbr_cong_ops.flags`) rather than `strncmp(ca_ops->name, "bbr3", 4)`, keeping `struct tcp_congestion_ops` frozen at 192 B with 0 KMI impact.

3. **Why `patches/0003-*` deletes `CONFIG_CRYPTO_CCM/CMAC/MD5` from `gki_defconfig`**
   - In AOSP `android14-6.1` (`fs/smb/client/Kconfig`), `config CIFS` executes `select CRYPTO_MD5`, `select CRYPTO_CMAC`, and `select CRYPTO_CCM`.
   - Keeping those three lines explicitly in `arch/arm64/configs/gki_defconfig` alongside `CONFIG_CIFS=y` violates normalized `savedefconfig` and causes Kleaf's `check_defconfig` step to fail.
   - Do **not** restore them in `patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch`. Their compiled `=y` presence is asserted in generated `.config` by `REQUIRED_CONFIG_LINES` in [`scripts/verify-kernel.py`](scripts/verify-kernel.py).
   - `CONFIG_NTFS3_FS=y` and `CONFIG_CIFS=y` are intentionally built-in (not modules) because Pure GKI `boot`-only cannot ship extra `.ko` modules into `system_dlkm`/`vendor_dlkm`.

4. **Why `patches/0004-*` disables `gki_protected_exports_symbols`**
   - In AOSP `kernel/module/main.c`, `if (!mod->sig_ok && gki_is_module_protected_export(...)) return -EACCES;` blocks modules whose signatures fail verification against the kernel's ephemeral build key from exporting GKI protected symbols.
   - Because this Pure GKI `boot`-only kernel does not hold Google's release signing key and intentionally leaves stock `system_dlkm` intact, stock `system_dlkm` modules load with `mod->sig_ok == false` and fail with `-EACCES` unless protected exports enforcement is disabled.
   - `gki_module_unprotected.h` (`gki_is_module_unprotected_symbol`) and `CONFIG_MODULE_SIG=y` / `CONFIG_MODULE_SIG_PROTECT=y` remain active. Emptying `ABI_PROTECTED_EXPORTS_FILE` produces a zero-sized `gki_protected_exports_symbols` symbol (`size=0`) in `vmlinux`.

5. **Network defaults (`patches/0005-*`)**
   - `net.ipv4.tcp_ecn` is intentionally left at AOSP stock (`2` in Linux/Android GKI) — forcing `1` caused media playback stalls on real-world servers/middleboxes during hardware testing.
   - CAKE auto-attachment (`patches/0002-*`) and `CONFIG_NET_SCH_CAKE=y` were intentionally removed after real-device telemetry (`tc -s qdisc show dev ap_br_wlan2`: `356,471 pkt`, `dropped 2`, `requeues 0`) confirmed negligible benefit under fluctuating cellular throughput and `IFF_NO_QUEUE` bridge forwarding; Wi-Fi hotspot (`ap_br_*`) stays on stock `noqueue` and USB/other interfaces use global default `fq`. Note: [`patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch`](patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch) retains its historical filename so existing references remain valid, even though `CONFIG_NET_SCH_CAKE=y` was removed from it.

6. **Pre-flash kernel version guard (`packaging/anykernel.sh.in`)**
   - Unpacks target `$SPLITIMG/kernel` first (falls back to `uname -r` only if absent) and **aborts** on `major.minor != @KMAJOR@` (`6.1`).
   - Within `6.1.x`, KMI stability permits cross-patchlevel flashing, so an exact `@KVER@` mismatch prints a **warning** rather than aborting, preserving user flexibility while nudging users toward matching their stock `6.1.x`.

7. **CI, Script, License & Documentation Invariants**
   - Workflow triggers: scheduled cron (`build-6.1.yml`) + `workflow_dispatch` only; **never** add a `push` trigger.
   - Build flags: keep `--config=stamp --config=fast --lto=thin` and cache **only** `/tmp/pkg_cache` (never Bazel/Kleaf outputs).
   - Window policy: track latest `4` certified `android14-6.1-YYYY-MM` branches (`scripts/check-upstream.sh`), rebuilding missing releases sequentially in ascending month order (`max-parallel: 1`).
   - Release retention policy: [`scripts/cleanup-old-releases.py`](scripts/cleanup-old-releases.py) retains only the newest published release per `<kver>`, deleting older `rN`/`-bN` releases and tag refs while skipping drafts and non-standard tags.
   - File permissions: keep mode `100755` on all 5 scripts (`packaging/make-zip.sh`, `scripts/apply-patches.sh`, `scripts/check-upstream.sh`, `scripts/cleanup-old-releases.py`, and `scripts/verify-kernel.py`).
   - Do not rename `patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch`.
   - License: GNU General Public License v2.0 in [`LICENSE`](LICENSE).
   - Keep English docs (`README.md`, `BBRv3.md`, `CHANGELOG.md` — 100% English except line-3 switcher) and Traditional Chinese docs (`README_ZHT.md`, `BBRv3_ZHT.md`, `CHANGELOG_ZHT.md`) synchronized.

---

## Technical Reference

### Patch Inventory (4 Active Patches)

1. `patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch` — KMI-safe TCP BBRv3 with `bbr3_sock_priv` lifecycle guard, `#ifndef MODULE` `&tcp_reno` OOM fallback, and `TCP_CONG_WANTS_SKB_LOST` (`0x8`) flag (see [`BBRv3.md`](BBRv3.md) / [`BBRv3_ZHT.md`](BBRv3_ZHT.md)).
2. `patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch` — Enables `bbr3` default (`bbr`/`westwood`/`cubic`/`reno`), default `fq` qdisc, TTL/HL netfilter targets & matches, built-in `NTFS3` (LZX/XPRESS) and `CIFS`, `WQ_POWER_EFFICIENT_DEFAULT=y`, and `KFENCE_DEFERRABLE=y` (`CONFIG_NET_SCH_CAKE=y` removed on `2026-12-16`; filename preserved for link stability; `CRYPTO_CCM`/`CMAC`/`MD5` omitted due to `CIFS` `select` + Kleaf `check_defconfig`).
3. `patches/0004-gki-disable-protected-exports-enforcement.patch` — Empties `gki_protected_exports_symbols` (`size=0`) so stock Google-signed `system_dlkm` modules load without `-EACCES` in `boot`-only mode.
4. `patches/0005-kernel-optimize-power-and-network-defaults.patch` — Sets `sysctl_tcp_slow_start_after_idle = 0` and `sysctl_stat_interval = 5 * HZ` while keeping `net.ipv4.tcp_ecn` at AOSP stock (`2`).

*(Note: `0002-net-sched-auto-attach-CAKE-qdisc-on-tethering.patch` was removed on `2026-12-16`.)*

### Built-in Kernel Options

#### TCP Congestion Control (`net.ipv4.tcp_congestion_control`)

| Algorithm | Status | Kernel Config | Notes |
|---|---|---|---|
| `bbr3` | **Default** | `CONFIG_TCP_CONG_BBR3=y`, `CONFIG_DEFAULT_BBR3=y` | BBRv3 with `bbr3_sock_priv` lifecycle guard |
| `bbr` | Built-in | `CONFIG_TCP_CONG_BBR=y` | Original BBRv1 |
| `westwood` | Built-in | `CONFIG_TCP_CONG_WESTWOOD=y` | TCP Westwood+ for wireless and cellular loss resilience |
| `cubic` | Built-in | `CONFIG_TCP_CONG_CUBIC=y` | Standard Linux CUBIC |
| `reno` | Built-in | Always built in | Baseline TCP Reno |

#### Packet Schedulers / Qdiscs (`net.core.default_qdisc` & `tc qdisc`)

| Qdisc | Status | Kernel Config | Notes |
|---|---|---|---|
| `fq` | **Global Default** | `CONFIG_NET_SCH_FQ=y`, `CONFIG_NET_SCH_DEFAULT=y`, `CONFIG_DEFAULT_FQ=y` | Fair Queue pacing for BBRv3 / BBR |
| `fq_codel` | Built-in | `CONFIG_NET_SCH_FQ_CODEL=y` | Fair Queuing Controlled Delay (GKI `gki_defconfig`) |
| `codel` | Built-in | `CONFIG_NET_SCH_CODEL=y` | Controlled Delay AQM (GKI `gki_defconfig`) |
| `htb` | Built-in | `CONFIG_NET_SCH_HTB=y` | Hierarchy Token Bucket traffic shaper |
| `prio` | Built-in | `CONFIG_NET_SCH_PRIO=y` | Priority band scheduler |
| `multiq` | Built-in | `CONFIG_NET_SCH_MULTIQ=y` | Hardware multi-queue scheduler |
| `sfq` | Built-in | `CONFIG_NET_SCH_SFQ=y` | Stochastic Fairness Queueing |
| `tbf` | Built-in | `CONFIG_NET_SCH_TBF=y` | Token Bucket Filter rate limiter |
| `netem` | Built-in | `CONFIG_NET_SCH_NETEM=y` | Network emulator |
| `ingress` / `clsact` | Built-in | `CONFIG_NET_SCH_INGRESS=y` | Ingress qdisc and ingress/egress BPF/filter hook (`clsact`) |

#### Netfilter & Filesystem Extras

- **`iptables` / `ip6tables` TTL & HL Mangle**: `CONFIG_IP_NF_TARGET_TTL=y`, `CONFIG_IP6_NF_MATCH_HL=y`, `CONFIG_IP6_NF_TARGET_HL=y`, `CONFIG_NETFILTER_XT_TARGET_HL=y`, `CONFIG_NETFILTER_XT_MATCH_HL=y`
- **Native NTFS3 R/W**: `CONFIG_NTFS3_FS=y`, `CONFIG_NTFS3_LZX_XPRESS=y`
- **Native SMB2/SMB3 (CIFS) Client**: `CONFIG_CIFS=y`

> [!NOTE]
> Because Pure GKI `boot`-only leaves stock `system_dlkm` and `vendor_dlkm` untouched, `NTFS3` and `CIFS` are compiled built-in (`=y`) rather than as loadable modules, trading a modest increase in kernel `Image` size and resident attack surface for out-of-the-box filesystem support.

#### Power & Runtime Defaults

| Parameter | Default | Override Method | Notes |
|---|---|---|---|
| `kfence.deferrable` | `Y` | Kernel cmdline (`kfence.deferrable=0`) | Enabled via `CONFIG_KFENCE_DEFERRABLE=y`; prevents KFENCE from waking idle CPUs every 500ms |
| `workqueue.power_efficient` | `Y` | Kernel cmdline (`workqueue.power_efficient=0`) | Enabled via `CONFIG_WQ_POWER_EFFICIENT_DEFAULT=y`; runs `WQ_POWER_EFFICIENT` queues unbound on already-awake CPUs |
| `net.ipv4.tcp_slow_start_after_idle` | `0` | `sysctl -w net.ipv4.tcp_slow_start_after_idle=1` | Prevents cwnd reset after idle on `cubic`/`westwood`/`reno` (`bbr3`/`bbr` handle idle restart natively) |
| `vm.stat_interval` | `5` | `sysctl -w vm.stat_interval=1` | 5-second vmstat update interval (up from 1s `HZ`) |

### Automation, Tooling & Pins

- **`.github/workflows/build-6.1.yml` & [`.github/workflows/_build-gki.yml`](.github/workflows/_build-gki.yml):** Scheduled every **Tuesday at `03:23 UTC` and Friday at `05:20 UTC`** (`23 3 * * 2`, `20 5 * * 5`), resolving the latest `window: 4` certified `common-android14-6.1-YYYY-MM` branches via [`scripts/check-upstream.sh`](scripts/check-upstream.sh) (skipping uncertified months until Google tags `_r1`). Builds missing releases sequentially in ascending month order (`max-parallel: 1`) with Kleaf (`--config=stamp --config=fast --lto=thin`), packages boot-only AnyKernel3 archives (`lazy-pixel-kernel-gki-<KVER>-r<N>.zip`), verifies them via [`scripts/verify-kernel.py`](scripts/verify-kernel.py), publishes GitHub Releases (`v<KVER>-<YYYY-MM>-r<N>`, `--latest` on the newest branch only), and runs the `cleanup` job via [`scripts/cleanup-old-releases.py`](scripts/cleanup-old-releases.py).
- **Manual upstream queries:**
  - `./scripts/check-upstream.sh --window 4 --json`
  - `./scripts/check-upstream.sh --branch <manifest-branch>`
- **Manual workflow dispatch:** Open **Build LazyPixelKernel GKI 6.1** → **Run workflow** (optional `manifest_branch` override, e.g. `common-android14-6.1-2026-06`, or `force_build`).
- **Pinned external tooling & Actions:**
  - `AnyKernel3`: `41f04bdb4ee30a44e429c2c1131d5e8bb32b15f1` (`AK3_SHA256=792b37fec7d1221570a4f1deb777a2d2cb8261596b1465a70bd7abfb30e268a2`)
  - `Magisk`: `v31.0` (`MAGISK_SHA256=2c8a488b9a5293e578e95ae4f07e3c57aba4feec4a52ca4dd852a2692d6dd4e8`)
  - `git-repo`: `v2.71` (`REPO_SHA256=05f571deafd6ed6da0d20fa707dde29aa5624dbf35553d697a40dbdd4c8d178a`)
  - `actions/checkout@11d5960a326750d5838078e36cf38b85af677262` (`v4.4.0`)
  - `actions/cache@0057852bfaa89a56745cba8c7296529d2fc39830` (`v4.3.0`)
  - `actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02` (`v4.6.2`)

### Local Build & Verification

```bash
repo init -u https://android.googlesource.com/kernel/manifest -b common-android14-6.1-2026-09 --depth=1
repo sync -c --no-tags --no-clone-bundle -j"$(nproc)"
git -C ./common fetch --depth=1 https://android.googlesource.com/kernel/common refs/tags/android14-6.1-2026-09_r11
git -C ./common checkout --detach FETCH_HEAD

/path/to/LazyPixelKernel/scripts/apply-patches.sh ./common /path/to/LazyPixelKernel/patches
tools/bazel build --config=stamp --config=fast --lto=thin //common:kernel_aarch64 //common:kernel_aarch64_gki_artifacts

/path/to/LazyPixelKernel/packaging/make-zip.sh --kernel-tree "$PWD" --out-dir ./out --cache-dir /tmp/pkg_cache --rev r11
unzip -p /tmp/pkg_cache/Magisk-v31.0.apk "lib/x86_64/libmagiskboot.so" > /tmp/magiskboot-x86_64
chmod +x /tmp/magiskboot-x86_64
python3 /path/to/LazyPixelKernel/scripts/verify-kernel.py \
  --kernel-tree "$PWD" \
  --expected-kver 6.1.176 \
  --zip ./out/lazy-pixel-kernel-gki-6.1.176-r11.zip \
  --magiskboot /tmp/magiskboot-x86_64
```

### Developer On-Device Verification & Smoke Tests

```sh
cat /proc/version
cat /proc/sys/net/core/default_qdisc                         # fq
cat /proc/sys/net/ipv4/tcp_available_congestion_control     # contains reno, bbr3, bbr, westwood, cubic
cat /proc/sys/net/ipv4/tcp_congestion_control               # defaults to bbr3
cat /sys/module/kfence/parameters/deferrable                # Y
cat /sys/module/workqueue/parameters/power_efficient        # Y
cat /proc/sys/net/ipv4/tcp_slow_start_after_idle            # 0
cat /proc/sys/vm/stat_interval                              # 5
grep -E 'ntfs3|cifs|smb3' /proc/filesystems
```

Runtime TCP congestion control switching:

```sh
su -c 'sysctl -w net.ipv4.tcp_congestion_control=bbr'       # or westwood / cubic / bbr3
```

Optional BBRv3 slab leak check (`bbr3_release()` lifecycle test) — sample `kmalloc-192` / `kmalloc-256` before and after repeatedly toggling congestion control (`bbr3` <-> `cubic` <-> `bbr`) under active TCP traffic to verify per-socket `struct bbr3` allocations do not grow unboundedly:

```sh
su -c "grep -E '^kmalloc-(192|256) ' /proc/slabinfo"
# Toggle CC several times while generating TCP connections, wait for sockets to close, then re-check:
su -c 'for cc in cubic bbr bbr3 cubic bbr3; do sysctl -w net.ipv4.tcp_congestion_control=$cc; sleep 2; done'
su -c "grep -E '^kmalloc-(192|256) ' /proc/slabinfo"
```

---

## [2026-12-29] Simplify README for End Users & Consolidate Technical Reference into Changelog

### Summary
Reorganized `README.md` / `README_ZHT.md` and `CHANGELOG.md` / `CHANGELOG_ZHT.md` to match the end-user vs. developer separation used in `ArisePixelKernel` (`17-qpr2`). Technical details were relocated intact into `CHANGELOG*.md` rather than deleted, and the `2026-12-21` release-cleanup change (`5a17ce2`) was recorded in history.

### Changes
- **[`README.md`](README.md) & [`README_ZHT.md`](README_ZHT.md)**
  - Streamlined into plain-language end-user guides: supported devices table, `6.1.x` version-matching warning, highlights, 3-step install guide, **Root Compatibility**, **Monthly System Updates & Returning to Stock**, **Releases & Automatic Updates**, **Credits & Acknowledgements**, **Disclaimer**, and **License**.
  - Removed raw Kconfig flags, internal C/ABI symbols, `repo init`/`bazel build` commands, and `/proc/slabinfo` smoke tests from the landing READMEs.
- **[`CHANGELOG.md`](CHANGELOG.md) & [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md)**
  - Added **Technical Reference** section housing the active 4-patch inventory, built-in kernel option tables, `NTFS3`/`CIFS` `=y` note, CI/tooling pins, local build & verification commands, and developer on-device verification / BBRv3 slab leak smoke tests.
  - Updated Invariant #7 to document per-`kver` release retention (`scripts/cleanup-old-releases.py`) and mode `100755` across all 5 scripts.
  - Added the `[2026-12-21]` changelog entry documenting commit `5a17ce2`.

### Rationale & Rejected Suggestions
- Keeping low-level Kconfig tables, ABI notes, and Bazel commands in `README.md` overwhelmed non-developer users looking to install a ZIP. Separating user guidance (`README*.md`) from maintainer/AI technical reference (`CHANGELOG*.md`) mirrors `ArisePixelKernel` without losing any repository knowledge.

### Verification
- Checked bilingual purity (zero CJK outside line-3 switcher in English docs; no Simplified Chinese variants in `_ZHT` docs), absence of low-level jargon in `README*.md`, relative markdown links, preservation of all historical changelog entries, `git status` scope (4 doc files only), and `100755` permissions on all 5 scripts.

---

## [2026-12-21] Auto-Clean Superseded Releases per Kernel Version (`5a17ce2`)

### Summary
Added automatic cleanup of superseded GitHub Releases and git tags per kernel version after builds succeed so each distinct `6.1.x` kernel version keeps only its newest published release.

### Changes
- **`scripts/cleanup-old-releases.py`** (mode `100755`)
  - Fetches published non-draft releases via `gh release list --json tagName,isDraft,isLatest`, parses tags matching `^v(?P<kver>\d+\.\d+\.\d+)-(?P<month>\d{4}-\d{2})-r(?P<rev>\d+)(?:-b(?P<build>\d+))?$`, skips drafts and non-standard tags, groups by `<kver>`, and sorts descending by integer `(month, rev, build)`.
  - Keeps the newest release per `<kver>` and deletes older releases (`gh release delete --yes`) and corresponding tag refs (`DELETE repos/<repo>/git/refs/tags/<tag>`). Supports `--dry-run` and writes summaries to `$GITHUB_STEP_SUMMARY`.
- **`.github/workflows/_build-gki.yml`**
  - Added `cleanup` job (`runs-on: ubuntu-24.04`, `timeout-minutes: 5`, pinned `actions/checkout@11d5960a326750d5838078e36cf38b85af677262`) gated by `if: always() && needs.check.result == 'success' && (needs.build.result == 'success' || needs.build.result == 'skipped')`.

### Rationale & Rejected Suggestions
- Prevents duplicate `rN` releases from accumulating for the same `<kver>` while preserving one latest release for every distinct kernel version (`1A` retention policy — older `kver` branches outside the 4-branch window are not pruned).
- Gating cleanup on `build` succeeding (or being skipped) ensures older releases are never deleted when a newer build fails.

### Verification
- Passed `python3 -m py_compile`, Ruby YAML validation, `plan_cleanup()` unit tests (`r2` vs `r11`, `-b5` vs `-b12`, cross-month same `kver`, draft and non-standard tag skipping), and live `--dry-run`.
- Confirmed in production GitHub Actions runs `50708563713`, `51034784682`, and `51783847041`, maintaining exactly 4 clean releases: `v6.1.182-2026-12-r3` (`Latest`), `v6.1.176-2026-09-r12`, `v6.1.172-2026-06-r23`, and `v6.1.162-2026-03-r28`.

---

## [2026-12-16] Remove CAKE Qdisc (Patch 0002 & CONFIG_NET_SCH_CAKE)

### Summary
Completely removed CAKE auto-attachment (`patches/0002`) and `CONFIG_NET_SCH_CAKE=y` (`patches/0003`) to keep the kernel lean on pure `fq` / stock `noqueue` after real-device hotspot measurements showed minimal practical benefit under variable cellular speeds.

### Changes

- **Removed `patches/0002-net-sched-auto-attach-CAKE-qdisc-on-tethering.patch`**
  - Deleted via `git rm` (`scripts/apply-patches.sh` applies `*.patch` dynamically in sort order, so `0003`–`0005` keep their original filenames and numbers).

- **`patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch`**
  - Removed `+CONFIG_NET_SCH_CAKE=y` and updated patch commit subject while keeping the historical patch filename unchanged.

- **`scripts/verify-kernel.py`**
  - Removed `"CONFIG_NET_SCH_CAKE=y"` from `REQUIRED_CONFIG_LINES` and `"cake_qdisc_ops"` from `REQUIRED_FEATURE_SYMBOLS`.

- **`packaging/anykernel.sh.in` & `.github/workflows/_build-gki.yml`**
  - Removed `CAKE/tether` from `kernel.string` in `packaging/anykernel.sh.in`.
  - Removed the CAKE feature bullet and `tc qdisc | grep -E -A2 'ap_br_|ncm[0-9]|rndis[0-9]'` verification line from `.github/workflows/_build-gki.yml` Release notes template.

- **Documentation**
  - Updated [`README.md`](README.md), [`README_ZHT.md`](README_ZHT.md), [`CHANGELOG.md`](CHANGELOG.md), and [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md) to remove CAKE feature listings/smoke tests and document the removal rationale.

### Rationale
- Real-device measurement (`tc -s qdisc show dev ap_br_wlan2`: `sent 454435270 bytes 356471 pkt (dropped 2, overlimit 0, requeues 0)`) confirmed that `unlimited` CAKE on an `IFF_NO_QUEUE` Linux bridge performs per-packet hashing/scheduling with almost zero queueing/AQM action.
- Static CAKE `bandwidth` limits are unsuitable for mobile cellular links whose throughput fluctuates dynamically (measured 20–450+ Mbps across locations and bands).
- Stock GKI already ships `fq` (global default), `fq_codel`, `codel`, `htb`, `tbf`, and `CONFIG_IFB=y`; removing `0002` restores zero-overhead stock `noqueue` bridge forwarding, uses `fq` on USB tethering alongside BBRv3, shrinks kernel `Image` size, and eliminates custom `net/sched/` maintenance patches.

### Verification
- Verified `scripts/apply-patches.sh` (all 4 remaining patches `0001`, `0003`, `0004`, `0005`) applies cleanly across all 4 certified AOSP tags (`2026-03_r26`, `2026-06_r22`, `2026-09_r11`, `2026-12_r1`).
- Verified `patches/0001*`, `patches/0004*`, and `patches/0005*` untouched; confirmed YAML, shell/Python syntax, bilingual hygiene, and `100755` script permissions.

---

## [2026-12-16] BBRv3 OOM Fallback & Loss Flag, CAKE LAN NAT Removal, GPL-2.0 License, and Bilingual Changelog

### Summary
Verified an external kernel code review (Claude) against [`patches/0001`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch), [`patches/0002`](patches/0002-net-sched-auto-attach-CAKE-qdisc-on-tethering.patch), upstream AOSP `android14-6.1` sources, and real-device hotspot `tc -s` telemetry. Refined `0001` (OOM fallback to `tcp_reno` + `TCP_CONG_WANTS_SKB_LOST` flag) and `0002` (removed redundant LAN-side `CAKE_FLOW_NAT_FLAG`), added GPL-2.0 [`LICENSE`](LICENSE), documented runtime smoke tests and architectural trade-offs, and added Traditional Chinese [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md).

### Changes

- **`patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`**
  - `include/net/tcp.h`: Added `#define TCP_CONG_WANTS_SKB_LOST 0x8` and included it in `TCP_CONG_MASK` (macro-only; 0 KMI impact).
  - `net/ipv4/tcp_bbr3.c`:
    - Added `#ifndef MODULE` fallback `inet_csk(sk)->icsk_ca_ops = &tcp_reno;` inside `bbr3_init()` when `kzalloc()` fails, preventing a frozen-cwnd no-op connection under extreme OOM while preserving all existing `if (!bbr || !bbr->initialized)` callback guards.
    - Added `TCP_CONG_WANTS_SKB_LOST` to `tcp_bbr_cong_ops.flags`.
  - `net/ipv4/tcp_input.c`: Replaced `strncmp(ca_ops->name, "bbr3", 4) == 0` in `tcp_notify_skb_loss_event()` with `ca_ops->flags & TCP_CONG_WANTS_SKB_LOST`.

- **`patches/0002-net-sched-auto-attach-CAKE-qdisc-on-tethering.patch`**
  - `net/sched/sch_cake.c`: Removed automatic LAN-side `CAKE_FLOW_NAT_FLAG` assignment inside `cake_init()` for tethering interfaces; retained `diffserv3`, `triple-isolate`, and `unlimited` (`rate_bps = 0`).

- **`.github/workflows/_build-gki.yml`**
  - Updated Release notes CAKE feature line from ``(`diffserv3`, `triple-isolate`, `nat`)`` to ``(`diffserv3`, `triple-isolate`, `unlimited`)``.

- **`LICENSE`**
  - Added verbatim GNU General Public License v2.0 text extracted from AOSP `LICENSES/preferred/GPL-2.0`.

- **Documentation**
  - Updated [`BBRv3.md`](BBRv3.md) and [`BBRv3_ZHT.md`](BBRv3_ZHT.md) (Steps 2 & 3) to document the `#ifndef MODULE` `tcp_reno` OOM fallback, complete callback NULL guards, and `TCP_CONG_WANTS_SKB_LOST` flag dispatch.
  - Updated [`README.md`](README.md) and [`README_ZHT.md`](README_ZHT.md): clarified CAKE egress direction / `IFF_NO_QUEUE` `unlimited` behavior / 85–90% tuning guidance / stock `CONFIG_IFB=y`; noted `NTFS3`/`CIFS` built-in (`=y`) trade-off; added optional runtime smoke tests (`tc -s qdisc show` and CC-toggle `/proc/slabinfo` leak check); added License section; linked `README_ZHT.md` to [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md).
  - Updated [`CHANGELOG.md`](CHANGELOG.md) and created Traditional Chinese [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md) with cross-links.

### Rationale & Audit Notes
- **Claude #1 (claimed NULL deref panic on `kzalloc` failure in `bbr3_main`/`bbr3_set_state`)**: Severity claim was a false alarm — inspecting `0001` confirmed all 10 registered `tcp_bbr_cong_ops` callbacks (`bbr3_main`, `bbr3_set_state`, `bbr3_cwnd_event`, `bbr3_undo_cwnd`, `bbr3_ssthresh`, `bbr3_tso_segs` -> `bbr_tso_segs_generic`, `bbr3_get_info`, `bbr3_release`, `bbr3_sndbuf_expand`, `bbr3_init`) plus `bbr3_skb_marked_lost` and `bbr_run_loss_probe_recovery` already check `!bbr || !bbr->initialized`. The `#ifndef MODULE` fallback to `&tcp_reno` was nevertheless adopted so an OOM-hit socket continues operating with valid congestion control instead of a frozen cwnd, without risking a module refcount leak if compiled as `=m`.
- **Claude #2 (hotspot CAKE effectiveness, `nat` overhead, and fixed bandwidth default)**:
  - Real-device measurement (`tc -s qdisc show dev ap_br_wlan2`) showed `sent 454435270 bytes 356471 pkt (dropped 2, overlimit 0, requeues 0)`, proving Pixel hotspot traffic traverses `ap_br_wlan2` CAKE (not bypassed by hardware offload) while confirming `IFF_NO_QUEUE` + `unlimited` builds minimal queue.
  - Confirmed in AOSP `net/sched/sch_cake.c` (`cake_update_flowkeys`) that LAN-side `CAKE_FLOW_NAT_FLAG` is redundant after `PREROUTING` de-NAT and removed it from `0002`.
  - Declined a fixed kernel default bandwidth cap: real-device tests showed wide variance (phone 463.5/34.6 Mbps vs hotspot client 30.8–52.7/21.2–22.8 Mbps); a loose built-in default either exceeds the true bottleneck (no AQM effect) or artificially throttles faster 6 GHz / USB links. Kept `unlimited` + documented 85–90% `tc qdisc change` guidance.
- **Stock `CONFIG_IFB=y`**: Confirmed already enabled in AOSP `arch/arm64/configs/gki_defconfig` (L352); no kernel config change needed.

### Verification
- Verified `scripts/apply-patches.sh` (`git am` for all 5 patches `0001`–`0005`) applies cleanly with zero conflicts across all 4 active certified AOSP tags: `android14-6.1-2026-03_r26`, `android14-6.1-2026-06_r22`, `android14-6.1-2026-09_r11`, and `android14-6.1-2026-12_r1`.
- Verified `patches/0003*`, `patches/0004*`, and `patches/0005*` untouched.
- Verified YAML syntax (`.github/workflows/*.yml`), shell/Python syntax (`bash -n`, `py_compile`), bilingual hygiene, and `100755` permissions on all 4 scripts.

---

## [2026-12-16] Verification Hardening, Supply-Chain Pinning, Patchlevel Warning, and AI Changelog

### Summary
Audited an external static code review (ChatGPT) against actual AOSP `android14-6.1` kernel sources and CI build logs (`actions/runs/49227410486`). Implemented high-value verification hardening, external dependency pinning with SHA256 verification, a non-blocking `6.1.x` patchlevel mismatch warning in AnyKernel3, and created this structured `CHANGELOG.md`. Kernel patches (`patches/0001`–`0005`) were verified sound and left untouched.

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
