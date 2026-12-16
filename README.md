# LazyPixelKernel

English | [繁體中文](README_ZHT.md) | [Changelog](CHANGELOG.md)

Pure GKI (`android14-6.1`) custom kernel patches, universal AnyKernel3 packaging (`lazy-pixel-kernel-gki-<KVER>-r<N>.zip`), and GitHub Actions automated build pipeline for Google Pixel 7, Pixel 8, and Pixel 9 series devices running Android 17 or later.

> [!WARNING]
> **Match your device's current stock kernel version — do not blindly flash the newest version.**
> Google's stock Pixel firmware typically lags behind the latest AOSP GKI branches (for example, stock builds may still ship `6.1.172` while AOSP has already published `6.1.176` or `6.1.182`). Before downloading, check your current kernel version (`Settings` -> `About phone` -> `Android version` -> `Kernel version`, or `cat /proc/version`) and select the release that matches your stock `6.1.x` version.

## Features & Architecture

- **Pure GKI `boot`-only Mode**: Repacks only the kernel `Image` into `boot` via AnyKernel3, leaving `init_boot` (KernelSU LKM), `vendor_boot` (OrangeFox / TWRP), `vendor_kernel_boot`, `vendor_dlkm`, `system_dlkm`, and `dtbo` untouched.
- **Pre-Flash Kernel Version Safety Guard**: Before modifying `boot`, AnyKernel3 unpacks the target `boot` image, verifies its kernel `major.minor` version matches `6.1.x` (aborting before flashing if a mismatched kernel branch is detected), and displays a warning if the `6.1.x` patchlevel differs from the package version.
- **Full Stock KMI Compatibility**: Preserves `MODVERSIONS` and keeps zero CRC drift across both Google GKI (`abi_gki_aarch64.stg`) and Pixel (`abi_gki_aarch64_pixel`) ABI symbol lists via `#ifndef __GENKSYMS__` and `ANDROID_KABI_USE` guards. Disables protected exports enforcement so stock signed `system_dlkm` / `vendor_dlkm` modules load normally.
- **KMI-safe TCP BBRv3 (`bbr3` Default) with `bbr3_sock_priv` Safety**: Enables `CONFIG_TCP_CONG_BBR3=y` and `CONFIG_DEFAULT_BBR3=y` (`net.ipv4.tcp_congestion_control = bbr3` by default), alongside built-in `bbr` (BBRv1), `westwood` (TCP Westwood+), `cubic`, and `reno` selectable at runtime via `sysctl`. Allocates `struct bbr3` state off the 104-byte `icsk_ca_priv` space using an owner- and magic-tagged `struct bbr3_sock_priv` header to prevent pointer aliasing or double-free on passively opened `sk_clone_lock()` child sockets. See [`BBRv3.md`](BBRv3.md) for the full technical architecture, KMI workaround walkthrough, and porting guide.
- **Default `fq` Qdisc**: Enables `CONFIG_NET_SCH_DEFAULT=y` and `CONFIG_DEFAULT_FQ=y` (`net.core.default_qdisc = fq`) for packet pacing alongside BBRv3.
- **Built-in CAKE Qdisc (Auto-Attached on Wi-Fi Hotspot & USB Tethering)**: Enables `CONFIG_NET_SCH_CAKE=y` and automatically attaches `cake` (`diffserv3`, `triple-isolate`, `unlimited`) to egress (**client download direction**) whenever tethering brings up a Wi-Fi Hotspot bridge (`ap_br_*`, e.g., `ap_br_wlan2`) or USB tethering interface (`ncm[0-9]*`, `rndis[0-9]*`), tearing it down automatically when tethering turns off; all other interfaces retain `fq`. Auto-attached CAKE defaults to unshaped (`unlimited`) mode without LAN-side `nat` overhead because cellular throughput fluctuates widely and bridge devices (`ap_br_*`) use `IFF_NO_QUEUE` without driver backpressure. While `ncm*`/`rndis*` interfaces possess real TX queues, active bufferbloat elimination on `ap_br_*` requires setting a bandwidth cap to ~85–90% of measured hotspot download speed (e.g., `tc qdisc change dev ap_br_wlan2 root cake bandwidth 45mbit`). Stock GKI also enables `CONFIG_IFB=y` (`ifb0`/`ifb1`) for optional userspace client-upload shaping via `tc` + `mirred`.
- **Native NTFS3 Read/Write Support**: Enables `CONFIG_NTFS3_FS=y` and `CONFIG_NTFS3_LZX_XPRESS=y` for native NTFS mounting with read/write and LZX/XPRESS decompression support.
- **Native SMB2/SMB3 (CIFS) Network Filesystem Support**: Enables `CONFIG_CIFS=y` for kernel-level mounting of SMB2/SMB3/CIFS shares (such as NAS or Windows network folders) directly into the local filesystem.
- **`iptables` / `ip6tables` TTL & HL Mangle**: Enables `CONFIG_IP_NF_TARGET_TTL`, `CONFIG_IP6_NF_MATCH_HL`, `CONFIG_IP6_NF_TARGET_HL`, `CONFIG_NETFILTER_XT_TARGET_HL`, and `CONFIG_NETFILTER_XT_MATCH_HL`.
- **Power & Runtime Defaults**: Enables deferrable KFENCE sampling (`CONFIG_KFENCE_DEFERRABLE=y` -> `kfence.deferrable = Y`), power-efficient workqueues (`CONFIG_WQ_POWER_EFFICIENT_DEFAULT=y` -> `workqueue.power_efficient = Y`), `net.ipv4.tcp_slow_start_after_idle = 0`, and `vm.stat_interval = 5` (5 seconds).

## Built-in Options

### TCP Congestion Control (`net.ipv4.tcp_congestion_control`)

| Algorithm | Status | Kernel Config | Notes |
|---|---|---|---|
| `bbr3` | **Default** | `CONFIG_TCP_CONG_BBR3=y`, `CONFIG_DEFAULT_BBR3=y` | BBRv3 with `bbr3_sock_priv` lifecycle guard |
| `bbr` | Built-in | `CONFIG_TCP_CONG_BBR=y` | Original BBRv1 |
| `westwood` | Built-in | `CONFIG_TCP_CONG_WESTWOOD=y` | TCP Westwood+ for wireless and cellular loss resilience |
| `cubic` | Built-in | `CONFIG_TCP_CONG_CUBIC=y` | Standard Linux CUBIC |
| `reno` | Built-in | Always built in | Baseline TCP Reno |

### Packet Schedulers / Qdiscs (`net.core.default_qdisc` & `tc qdisc`)

| Qdisc | Status | Kernel Config | Notes |
|---|---|---|---|
| `fq` | **Global Default** | `CONFIG_NET_SCH_FQ=y`, `CONFIG_NET_SCH_DEFAULT=y`, `CONFIG_DEFAULT_FQ=y` | Fair Queue pacing for BBRv3 / BBR |
| `cake` | **Auto on `ap_br_*`, `ncm[0-9]*`, `rndis[0-9]*`** | `CONFIG_NET_SCH_CAKE=y` | Auto-attached to Wi-Fi Hotspot (`ap_br_*`) and USB Tethering (`ncm[0-9]*`, `rndis[0-9]*`) egress (`diffserv3`, `triple-isolate`, `unlimited`) |
| `fq_codel` | Built-in | `CONFIG_NET_SCH_FQ_CODEL=y` | Fair Queuing Controlled Delay (GKI `gki_defconfig`) |
| `codel` | Built-in | `CONFIG_NET_SCH_CODEL=y` | Controlled Delay AQM (GKI `gki_defconfig`) |
| `htb` | Built-in | `CONFIG_NET_SCH_HTB=y` | Hierarchy Token Bucket traffic shaper |
| `prio` | Built-in | `CONFIG_NET_SCH_PRIO=y` | Priority band scheduler |
| `multiq` | Built-in | `CONFIG_NET_SCH_MULTIQ=y` | Hardware multi-queue scheduler |
| `sfq` | Built-in | `CONFIG_NET_SCH_SFQ=y` | Stochastic Fairness Queueing |
| `tbf` | Built-in | `CONFIG_NET_SCH_TBF=y` | Token Bucket Filter rate limiter |
| `netem` | Built-in | `CONFIG_NET_SCH_NETEM=y` | Network emulator |
| `ingress` / `clsact` | Built-in | `CONFIG_NET_SCH_INGRESS=y` | Ingress qdisc and ingress/egress BPF/filter hook (`clsact`) |

### Netfilter & Filesystem Extras

- **`iptables` / `ip6tables` TTL & HL Mangle**: `CONFIG_IP_NF_TARGET_TTL=y`, `CONFIG_IP6_NF_MATCH_HL=y`, `CONFIG_IP6_NF_TARGET_HL=y`, `CONFIG_NETFILTER_XT_TARGET_HL=y`, `CONFIG_NETFILTER_XT_MATCH_HL=y`
- **Native NTFS3 R/W**: `CONFIG_NTFS3_FS=y`, `CONFIG_NTFS3_LZX_XPRESS=y`
- **Native SMB2/SMB3 (CIFS) Client**: `CONFIG_CIFS=y`

> [!NOTE]
> Because Pure GKI `boot`-only leaves stock `system_dlkm` and `vendor_dlkm` untouched, `NTFS3` and `CIFS` are compiled built-in (`=y`) rather than as loadable modules, trading a modest increase in kernel `Image` size and resident attack surface for out-of-the-box filesystem support.

### Power & Runtime Defaults

| Parameter | Default | Override Method | Notes |
|---|---|---|---|
| `kfence.deferrable` | `Y` | Kernel cmdline (`kfence.deferrable=0`) | Enabled via `CONFIG_KFENCE_DEFERRABLE=y`; prevents KFENCE from waking idle CPUs every 500ms |
| `workqueue.power_efficient` | `Y` | Kernel cmdline (`workqueue.power_efficient=0`) | Enabled via `CONFIG_WQ_POWER_EFFICIENT_DEFAULT=y`; runs `WQ_POWER_EFFICIENT` queues unbound on already-awake CPUs |
| `net.ipv4.tcp_slow_start_after_idle` | `0` | `sysctl -w net.ipv4.tcp_slow_start_after_idle=1` | Prevents cwnd reset after idle on `cubic`/`westwood`/`reno` (`bbr3`/`bbr` handle idle restart natively) |
| `vm.stat_interval` | `5` | `sysctl -w vm.stat_interval=1` | 5-second vmstat update interval (up from 1s `HZ`) |

## Supported Devices

A single universal ZIP (`lazy-pixel-kernel-gki-<KVER>-r<N>.zip`) covers all supported `android14-6.1` Pixel devices running **Android 17 or later**:

### Verified on Hardware

- **Pixel 8 Series (`zuma`)**: Pixel 8 (`shiba`), Pixel 8 Pro (`husky`), Pixel 8a (`akita`)
- **Pixel 9 Series (`zumapro`)**: Pixel 9 (`tokay`), Pixel 9 Pro (`caiman`), Pixel 9 Pro XL (`komodo`), Pixel 9 Pro Fold (`comet`), Pixel 9a (`tegu`)

### Theoretical Support (Untested on Hardware)

- **Pixel 7 Series (`gs201`)**: Pixel 7 (`panther`), Pixel 7 Pro (`cheetah`), Pixel 7a (`lynx`)

## Upstream Tracking & GitHub Actions CI

- **4-Branch Sliding Window Locked to Certified Tags**: By default, [`scripts/check-upstream.sh`](scripts/check-upstream.sh) tracks the **4 newest certified** `common-android14-6.1-YYYY-MM` branches (currently `2026-03` / `6.1.162`, `2026-06` / `6.1.172`, `2026-09` / `6.1.176`, and `2026-12` / `6.1.182`), skipping uncertified newly-cut monthly branches until Google tags `_r1`. For each branch, builds are pinned strictly to its latest Google-certified `android14-6.1-YYYY-MM_r<N>` tag (`--latest` on the newest branch, `--latest=false` on older maintained quarterly branches) and published as `v<KVER>-<YYYY-MM>-r<N>` with lowercase archive `lazy-pixel-kernel-gki-<KVER>-r<N>.zip`. Any missing release within the 4-branch window is automatically detected and rebuilt sequentially in ascending month order (`max-parallel: 1`).
- **Reusable & Split Workflow Architecture**:
  - [`.github/workflows/_build-gki.yml`](.github/workflows/_build-gki.yml): Reusable `workflow_call` pipeline handling upstream resolution, missing-release detection, sequential ascending-month Kleaf compilation (`--config=stamp --config=fast --lto=thin`, `max-parallel: 1`), AnyKernel3 packaging, verification via [`scripts/verify-kernel.py`](scripts/verify-kernel.py), and GitHub Release publishing. This structure allows adding separate workflows for future kernel series without duplicating build logic.
  - [`.github/workflows/build-6.1.yml`](.github/workflows/build-6.1.yml): Runs automatically every **Tuesday at `03:23 UTC` and Friday at `05:20 UTC`** for `android14-6.1` (`window: 4`), spinning up runners only for branches whose latest certified `_r<N>` tag does not yet have a GitHub Release.
- **Manual Build & Branch Override**:
  - In GitHub Actions: open **Build LazyPixelKernel GKI 6.1** -> **Run workflow** at any time to trigger a manual build (optionally set `manifest_branch`, e.g. `common-android14-6.1-2026-06`, or enable `force_build`).
  - Locally: run `./scripts/check-upstream.sh --window 4 --json` for the 4-branch certified window, or `./scripts/check-upstream.sh --branch <manifest-branch>` to query a specific AOSP branch.

## Local Build & Verification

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

## Flashing & On-Device Verification

1. Flash `lazy-pixel-kernel-gki-<KVER>-r<N>.zip` in OrangeFox / TWRP (or your preferred AnyKernel3 flasher).
2. Reboot into Android and verify via `adb shell` or terminal:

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
# Enable Wi-Fi Hotspot or USB Tethering first, then verify CAKE auto-attachment:
tc qdisc | grep -E -A2 'ap_br_|ncm[0-9]|rndis[0-9]'
```

3. Optional: switch TCP congestion control at runtime (e.g., to `bbr`, `westwood`, or `cubic`) if needed:

```sh
su -c 'sysctl -w net.ipv4.tcp_congestion_control=bbr'       # or westwood / cubic / bbr3
```

### Optional Runtime Smoke Tests

1. **Hotspot CAKE traffic counters & optional bandwidth cap** (confirm packets traverse `ap_br_wlan2` CAKE and test shaping at ~85–90% of measured client download speed):

```sh
su -c 'tc -s qdisc show dev ap_br_wlan2'
# Optional: cap client download (egress) for active AQM / bufferbloat control:
su -c 'tc qdisc change dev ap_br_wlan2 root cake bandwidth 45mbit'
```

2. **BBRv3 slab leak check (`bbr3_release()` lifecycle test)**: sample `kmalloc-192` / `kmalloc-256` before and after repeatedly toggling congestion control (`bbr3` <-> `cubic` <-> `bbr`) under active TCP traffic to verify per-socket `struct bbr3` allocations do not grow unboundedly:

```sh
su -c "grep -E '^kmalloc-(192|256) ' /proc/slabinfo"
# Toggle CC several times while generating TCP connections, wait for sockets to close, then re-check:
su -c 'for cc in cubic bbr bbr3 cubic bbr3; do sysctl -w net.ipv4.tcp_congestion_control=$cc; sleep 2; done'
su -c "grep -E '^kmalloc-(192|256) ' /proc/slabinfo"
```

## Acknowledgements

This project directly uses source code, design patterns, and tooling from the following open-source projects:

- **Android Open Source Project (AOSP)** — Android Common Kernel (`android14-6.1`) and the Kleaf Bazel kernel build system ([android.googlesource.com/kernel/common](https://android.googlesource.com/kernel/common)).
- **Google BBR** — Upstream TCP BBRv3 congestion control algorithm and core TCP stack hooks ([github.com/google/bbr](https://github.com/google/bbr)).
- **`iliyian/k80-zorn-bbr`** — `bbr_sock_priv` (`state`, `owner`, `magic`) per-socket lifecycle validation design preventing passive-open `sk_clone_lock()` state aliasing and double-free ([github.com/iliyian/k80-zorn-bbr](https://github.com/iliyian/k80-zorn-bbr)).
- **AnyKernel3** — `boot`-only flashable ZIP installation framework by osm0sis ([github.com/osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3)).
- **Magisk** — Static `aarch64` `magiskboot` and `busybox` binaries bundled for on-device `boot` unpacking/repacking and AVB 2.0 footer preservation ([github.com/topjohnwu/Magisk](https://github.com/topjohnwu/Magisk)).
- **Linux Kernel Upstream Contributors** — CAKE (`net/sched/sch_cake.c`, Jonathan Morton, Toke Høiland-Jørgensen, and the Bufferbloat project), the Paragon NTFS3 filesystem driver (`fs/ntfs3`, Konstantin Komarov), and the Linux SMB3/CIFS client (`fs/smb/client`, Steve French and contributors).
- **Google Antigravity** — AI coding assistant used for kernel patch engineering, KMI verification tooling, CI automation, and documentation.

## License

This repository and its Linux kernel patches are distributed under the GNU General Public License v2.0 (see [`LICENSE`](LICENSE)). Individual upstream components retain their respective original licenses (for example, `tcp_bbr3.c` is dual-licensed BSD/GPL).
