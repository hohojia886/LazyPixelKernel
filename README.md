# LazyPixelKernel

Pure GKI (`android14-6.1`) custom kernel patches, universal AnyKernel3 packaging (`LazyPixelKernel-GKI-<KVER>.zip`), and GitHub Actions automated build pipeline for Google Pixel 8 and Pixel 9 series devices.

## Features & Architecture

- **Pure GKI `boot`-only Mode**: Repacks only the kernel `Image` into `boot` via AnyKernel3, leaving `init_boot` (KernelSU LKM), `vendor_boot` (OrangeFox / TWRP), `vendor_kernel_boot`, `vendor_dlkm`, `system_dlkm`, and `dtbo` untouched.
- **Full Stock KMI Compatibility**: Preserves `MODVERSIONS` and keeps zero CRC drift across both Google GKI (`abi_gki_aarch64.stg`) and Pixel (`abi_gki_aarch64_pixel`) ABI symbol lists via `#ifndef __GENKSYMS__` and `ANDROID_KABI_USE` guards. Disables protected exports enforcement so stock signed `system_dlkm` / `vendor_dlkm` modules load normally.
- **KMI-safe TCP BBRv3 (`bbr3` Default) with `bbr3_sock_priv` Safety**: Enables `CONFIG_TCP_CONG_BBR3=y` and `CONFIG_DEFAULT_BBR3=y` (`net.ipv4.tcp_congestion_control = bbr3` by default), alongside built-in `bbr` (BBRv1), `westwood` (TCP Westwood+), `cubic`, and `reno` selectable at runtime via `sysctl`. Allocates `struct bbr3` state off the 104-byte `icsk_ca_priv` space using an owner- and magic-tagged `struct bbr3_sock_priv` header to prevent pointer aliasing or double-free on passively opened `sk_clone_lock()` child sockets. See [`BBRv3.md`](BBRv3.md) for the full technical architecture, KMI workaround walkthrough, and porting guide.
- **Default `fq` Qdisc**: Enables `CONFIG_NET_SCH_DEFAULT=y` and `CONFIG_DEFAULT_FQ=y` (`net.core.default_qdisc = fq`) for packet pacing alongside BBRv3.
- **Built-in CAKE Qdisc (Auto-Attached on Hotspot `ap_br_wlan2`)**: Enables `CONFIG_NET_SCH_CAKE=y` and automatically attaches `cake` (`diffserv3`, `triple-isolate`, `nat` via `CONFIG_NF_CONNTRACK`) whenever Wi-Fi Hotspot creates the `ap_br_wlan2` bridge interface, and automatically tears it down when Hotspot turns off. All other interfaces retain `fq`. Because `ap_br_wlan2` defaults to unshaped (`unlimited`) mode, you can optionally cap hotspot bandwidth from a root shell via `tc qdisc change dev ap_br_wlan2 root cake bandwidth <rate>`.
- **Native NTFS3 Read/Write Support**: Enables `CONFIG_NTFS3_FS=y` and `CONFIG_NTFS3_LZX_XPRESS=y` for native NTFS mounting with read/write and LZX/XPRESS decompression support.
- **`iptables` / `ip6tables` TTL & HL Mangle**: Enables `CONFIG_IP_NF_TARGET_TTL`, `CONFIG_IP6_NF_MATCH_HL`, `CONFIG_IP6_NF_TARGET_HL`, `CONFIG_NETFILTER_XT_TARGET_HL`, and `CONFIG_NETFILTER_XT_MATCH_HL`.
- **Power & Network Defaults**: Enables deferrable KFENCE sampling (`CONFIG_KFENCE_DEFERRABLE=y` -> `kfence.deferrable = Y`), power-efficient workqueues (`CONFIG_WQ_POWER_EFFICIENT_DEFAULT=y` -> `workqueue.power_efficient = Y`), client-initiated TCP ECN (`net.ipv4.tcp_ecn = 1` with `tcp_ecn_fallback = 1` preserved), `net.ipv4.tcp_slow_start_after_idle = 0`, and `vm.stat_interval = 5` (5 seconds).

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
| `cake` | **Auto on `ap_br_wlan2`** | `CONFIG_NET_SCH_CAKE=y` | Automatically attached to Wi-Fi Hotspot bridge (`diffserv3`, `triple-isolate`, `nat`) |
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

### Power & Runtime Defaults

| Parameter | Default | Override Method | Notes |
|---|---|---|---|
| `kfence.deferrable` | `Y` | Kernel cmdline (`kfence.deferrable=0`) | Enabled via `CONFIG_KFENCE_DEFERRABLE=y`; prevents KFENCE from waking idle CPUs every 500ms |
| `workqueue.power_efficient` | `Y` | Kernel cmdline (`workqueue.power_efficient=0`) | Enabled via `CONFIG_WQ_POWER_EFFICIENT_DEFAULT=y`; runs `WQ_POWER_EFFICIENT` queues unbound on already-awake CPUs |
| `net.ipv4.tcp_ecn` | `1` | `sysctl -w net.ipv4.tcp_ecn=2` | Client-initiated ECN negotiation enabled (`tcp_ecn_fallback = 1` kept active) |
| `net.ipv4.tcp_slow_start_after_idle` | `0` | `sysctl -w net.ipv4.tcp_slow_start_after_idle=1` | Prevents cwnd reset after idle on `cubic`/`westwood`/`reno` (`bbr3`/`bbr` handle idle restart natively) |
| `vm.stat_interval` | `5` | `sysctl -w vm.stat_interval=1` | 5-second vmstat update interval (up from 1s `HZ`) |

## Supported Devices

A single universal ZIP (`LazyPixelKernel-GKI-<KVER>.zip`) supports all Pixel 8 and Pixel 9 families:

- **Pixel 8 Series (`zuma`)**: Pixel 8 (`shiba`), Pixel 8 Pro (`husky`), Pixel 8a (`akita`)
- **Pixel 9 Series (`zumapro`)**: Pixel 9 (`tokay`), Pixel 9 Pro (`caiman`), Pixel 9 Pro XL (`komodo`), Pixel 9 Pro Fold (`comet`), Pixel 9a (`tegu`)

## Upstream Tracking & GitHub Actions CI

- **Latest Google-Certified GKI Tracking**: By default, [`scripts/check-upstream.sh`](scripts/check-upstream.sh) automatically resolves the newest `common-android14-6.1-YYYY-MM` branch that has official Google-certified `android14-6.1-YYYY-MM_r*` GKI release tags (skipping uncertified newly-cut monthly branches until Google certifies `_r1`; currently tracking `common-android14-6.1-2026-09` / `6.1.176`).
- **Scheduled CI**: [`.github/workflows/build.yml`](.github/workflows/build.yml) runs automatically every **Tuesday and Friday at `00:00 UTC`**. When a new upstream revision appears on the tracked certified branch without an existing GitHub Release, it syncs AOSP sources, applies [`patches/`](patches), builds with Kleaf (`--config=stamp --config=fast --lto=thin`), packages the universal AnyKernel3 ZIP, verifies `.config`, KMI CRCs, protected exports, feature symbols, and host `magiskboot` repacking via [`scripts/verify-kernel.py`](scripts/verify-kernel.py), and publishes a GitHub Release.
- **Manual Build & Branch Override**:
  - In GitHub Actions: open **Build LazyPixelKernel GKI** -> **Run workflow** at any time to trigger a manual build (optionally set `manifest_branch`, e.g. `common-android14-6.1-2026-06` for `6.1.172`, or enable `force_build`).
  - Locally: run `./scripts/check-upstream.sh` for the latest certified branch, or `./scripts/check-upstream.sh --branch <manifest-branch>` to query a specific AOSP branch.

## Local Build & Verification

```bash
repo init -u https://android.googlesource.com/kernel/manifest -b common-android14-6.1-2026-09 --depth=1
repo sync -c --no-tags --no-clone-bundle -j"$(nproc)"

/path/to/LazyPixelKernel/scripts/apply-patches.sh ./common /path/to/LazyPixelKernel/patches
tools/bazel build --config=stamp --config=fast --lto=thin //common:kernel_aarch64 //common:kernel_aarch64_gki_artifacts

/path/to/LazyPixelKernel/packaging/make-zip.sh --kernel-tree "$PWD" --out-dir ./out --cache-dir /tmp/pkg_cache
unzip -p /tmp/pkg_cache/Magisk-v31.0.apk "lib/x86_64/libmagiskboot.so" > /tmp/magiskboot-x86_64
chmod +x /tmp/magiskboot-x86_64
python3 /path/to/LazyPixelKernel/scripts/verify-kernel.py \
  --kernel-tree "$PWD" \
  --expected-kver 6.1.176 \
  --zip ./out/LazyPixelKernel-GKI-6.1.176.zip \
  --magiskboot /tmp/magiskboot-x86_64
```

## Flashing & On-Device Verification

1. Flash `LazyPixelKernel-GKI-<KVER>.zip` in OrangeFox / TWRP (or your preferred AnyKernel3 flasher).
2. Reboot into Android and verify via `adb shell` or terminal:

```sh
cat /proc/version
cat /proc/sys/net/core/default_qdisc                         # fq
cat /proc/sys/net/ipv4/tcp_available_congestion_control     # contains reno, bbr3, bbr, westwood, cubic
cat /proc/sys/net/ipv4/tcp_congestion_control               # defaults to bbr3
cat /sys/module/kfence/parameters/deferrable                # Y
cat /sys/module/workqueue/parameters/power_efficient        # Y
cat /proc/sys/net/ipv4/tcp_ecn                              # 1
cat /proc/sys/net/ipv4/tcp_slow_start_after_idle            # 0
cat /proc/sys/vm/stat_interval                              # 5
grep ntfs3 /proc/filesystems
# Enable Wi-Fi Hotspot first, then verify CAKE auto-attachment on ap_br_wlan2:
tc qdisc show dev ap_br_wlan2
```

3. Optional: switch TCP congestion control at runtime (e.g., to `bbr`, `westwood`, or `cubic`) if needed:

```sh
su -c 'sysctl -w net.ipv4.tcp_congestion_control=bbr'       # or westwood / cubic / bbr3
```

## Acknowledgements

This project directly uses source code, design patterns, and tooling from the following open-source projects:

- **Android Open Source Project (AOSP)** — Android Common Kernel (`android14-6.1`) and the Kleaf Bazel kernel build system ([android.googlesource.com/kernel/common](https://android.googlesource.com/kernel/common)).
- **Google BBR** — Upstream TCP BBRv3 congestion control algorithm and core TCP stack hooks ([github.com/google/bbr](https://github.com/google/bbr)).
- **`iliyian/k80-zorn-bbr`** — `bbr_sock_priv` (`state`, `owner`, `magic`) per-socket lifecycle validation design preventing passive-open `sk_clone_lock()` state aliasing and double-free ([github.com/iliyian/k80-zorn-bbr](https://github.com/iliyian/k80-zorn-bbr)).
- **AnyKernel3** — `boot`-only flashable ZIP installation framework by osm0sis ([github.com/osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3)).
- **Magisk** — Static `aarch64` `magiskboot` and `busybox` binaries bundled for on-device `boot` unpacking/repacking and AVB 2.0 footer preservation ([github.com/topjohnwu/Magisk](https://github.com/topjohnwu/Magisk)).
- **Linux Kernel Upstream Contributors** — CAKE (`net/sched/sch_cake.c`, Jonathan Morton, Toke Høiland-Jørgensen, and the Bufferbloat project) and the Paragon NTFS3 filesystem driver (`fs/ntfs3`, Konstantin Komarov).
