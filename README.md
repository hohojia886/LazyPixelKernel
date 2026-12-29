# LazyPixelKernel

[English](README.md) | [繁體中文](README_ZHT.md)

LazyPixelKernel is a lightweight Pure GKI (`android14-6.1`) custom kernel for Google Pixel 7, Pixel 8, and Pixel 9 series phones running Stock Android 17 or later. It replaces only the kernel inside `boot` using one universal ZIP — keeping your data, root setup, custom recovery, and stock vendor/system modules untouched.

For full technical details, built-in kernel options, patch inventory, local build instructions, and developer verification commands, see [CHANGELOG.md](CHANGELOG.md). For an in-depth look at the BBRv3 implementation, see [BBRv3.md](BBRv3.md).

## Supported Devices

| Series | Models | Required System | Status |
|---|---|---|---|
| Pixel 8 Series (`zuma`) | Pixel 8 / Pixel 8 Pro / Pixel 8a | Android 17+ (`6.1.x` GKI) | Verified on hardware |
| Pixel 9 Series (`zumapro`) | Pixel 9 / Pixel 9 Pro / Pixel 9 Pro XL / Pixel 9 Pro Fold / Pixel 9a | Android 17+ (`6.1.x` GKI) | Verified on hardware |
| Pixel 7 Series (`gs201`) | Pixel 7 / Pixel 7 Pro / Pixel 7a | Android 17+ (`6.1.x` GKI) | Theoretical (untested on hardware) |

> [!WARNING]
> **Match your device's current stock `6.1.x` kernel version — do not blindly flash the newest version.**
> Google's stock Pixel firmware often lags behind the latest AOSP GKI branch (for example, your phone may still be on `6.1.172` while newer `6.1.176` or `6.1.182` builds are already posted). Check `Settings` → `About phone` → `Android version` → `Kernel version` first, download the ZIP matching your `6.1.x` version, and back up important data before flashing.

## Highlights

- **Lightweight `boot`-Only Design** — Only replaces the kernel inside `boot`, leaving `init_boot` (Magisk / KernelSU LKM), `vendor_boot` (OrangeFox / TWRP), `vendor_kernel_boot`, `vendor_dlkm`, `system_dlkm`, `dtbo`, and your user data completely untouched.
- **Built-in Flash Safety & Automatic Backup** — Verifies your phone is running a compatible `6.1.x` kernel before flashing (blocking mismatched kernel branches and warning on sub-version differences), automatically backs up your stock `boot` image before writing, and preserves Android Verified Boot metadata.
- **Faster, Steadier Networking** — Uses Google **BBRv3** with `fq` pacing by default for better throughput and lower latency over mobile data and Wi-Fi (with `bbr`, `westwood`, `cubic`, and `reno` also available), plus `iptables`/`ip6tables` TTL & HL mangle support for hotspot tethering.
- **Extra Drive & Network Storage Support** — Built-in read/write support for **NTFS** drives (including LZX/XPRESS compressed files) and direct mounting of **SMB2/SMB3 (Windows / NAS)** shared folders.
- **Quieter, More Power-Efficient Defaults** — Reduces unnecessary background wakeups and periodic polling while staying fully compatible with stock Google Pixel modules.

## How to Install

1. Check your current stock kernel version under `Settings` → `About phone` → `Android version` → `Kernel version`.
2. **Download** the universal ZIP matching your `6.1.x` version (`lazy-pixel-kernel-gki-<KVER>-r<N>.zip`) from the [Releases](../../releases) page.
3. **Flash** it in **OrangeFox Recovery**, **TWRP**, or your preferred AnyKernel3 flasher (such as **Kernel Flasher**), then **reboot** into Android.

### Root Compatibility

- **Using KernelSU / KernelSU-Next (LKM) or Magisk?** Both live in `init_boot`, which LazyPixelKernel never touches — your existing root setup stays intact automatically.
- **Not rooted?** Flash directly in **OrangeFox / TWRP Recovery**; your phone stays unrooted.

## Monthly System Updates & Returning to Stock

After installing a monthly Google update (using a **Full OTA** or a **Factory Image with `-w` removed** to keep your data), check your updated stock kernel version and flash the matching LazyPixelKernel ZIP.

To return completely to stock, flash back either the stock `boot.img` from the matching Google Factory Image (`image-*.zip`) or the automatic pre-flash backup saved at `/data/local/tmp/boot-before.img` (fallback `/tmp/boot-before.img`):

```sh
adb reboot bootloader
fastboot flash boot boot.img
fastboot reboot
```

## Releases & Automatic Updates

- **Multi-version coverage:** Tracks the latest **4 Google-certified** `android14-6.1` branches so users on both current and recent Pixel monthly builds have a matching kernel.
- **Schedule & auto-cleanup:** GitHub Actions checks for new certified tags every **Tuesday (`03:23 UTC`) and Friday (`05:20 UTC`)**, builds and verifies any missing releases automatically, and removes superseded older builds of the same kernel version so only the newest build per kernel version remains in Releases.
- **Building manually:** Trigger **Build LazyPixelKernel GKI 6.1** from the Actions tab at any time. See [CHANGELOG.md](CHANGELOG.md) for local build instructions and workflow details.

## Credits & Acknowledgements

LazyPixelKernel is built on the work of the following open-source projects and contributors:

- **Android Open Source Project (AOSP)** — Android Common Kernel (`android14-6.1`) and Kleaf build system ([android.googlesource.com/kernel/common](https://android.googlesource.com/kernel/common)).
- **Google BBR** — Upstream TCP BBRv3 congestion control algorithm ([github.com/google/bbr](https://github.com/google/bbr)).
- **`iliyian/k80-zorn-bbr`** — Per-socket lifecycle validation design for safely carrying BBRv3 state ([github.com/iliyian/k80-zorn-bbr](https://github.com/iliyian/k80-zorn-bbr)).
- **osm0sis ([AnyKernel3](https://github.com/osm0sis/AnyKernel3))** — Flashable ZIP installer framework.
- **topjohnwu ([Magisk](https://github.com/topjohnwu/Magisk))** — `magiskboot` and `busybox` boot image utilities.
- **Linux Kernel Upstream Contributors** — Paragon **NTFS3** filesystem driver (Konstantin Komarov) and Linux **SMB3/CIFS** client (Steve French and contributors).
- **Google Antigravity** — AI coding assistant supporting kernel patching, verification tooling, CI automation, and documentation.

## Disclaimer

This is an unofficial community kernel project and is not affiliated with or endorsed by Google. Modifying device firmware carries inherent risk — always keep backups of your data and stock firmware images.

## License

This repository and its kernel patches are licensed under the GNU General Public License v2.0 (`GPL-2.0`). See [LICENSE](LICENSE). Individual upstream components retain their respective original licenses (for example, `tcp_bbr3.c` is dual-licensed BSD/GPL).
