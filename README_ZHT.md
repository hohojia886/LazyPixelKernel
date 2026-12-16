# LazyPixelKernel

[English](README.md) | 繁體中文 | [變更紀錄](CHANGELOG_ZHT.md)

針對 Google Pixel 7、Pixel 8 與 Pixel 9 系列裝置（需執行 Android 17 或更新版本）所打造的 Pure GKI（`android14-6.1`）自訂核心修補檔、通用 AnyKernel3 刷機包（`lazy-pixel-kernel-gki-<KVER>-r<N>.zip`）以及 GitHub Actions 自動化建置流程。

> [!WARNING]
> **請務必對齊裝置目前原廠核心版本號——切勿盲目刷入最新版本。**
> Google 原廠 Pixel 韌體所使用的核心通常會落後於最新的 AOSP GKI 分支（例如原廠系統可能仍使用 `6.1.172`，而 AOSP 已發佈 `6.1.176` 或 `6.1.182`）。下載前請先檢查裝置目前的實際核心版本（前往「設定」->「關於手機」->「Android 版本」->「核心版本」，或執行 `cat /proc/version`），再選擇與原廠 `6.1.x` 版本相符的 Release 刷入。

## 功能特色與架構

- **Pure GKI 純 `boot` 分區模式**：透過 AnyKernel3 僅將核心 `Image` 重新打包進 `boot` 分區，完全保留原廠的 `init_boot`（KernelSU LKM）、`vendor_boot`（OrangeFox / TWRP）、`vendor_kernel_boot`、`vendor_dlkm`、`system_dlkm` 與 `dtbo`。
- **刷機前核心版本安全防呆檢查**：在修改 `boot` 分區之前，AnyKernel3 會先解開目標 `boot` 映像檔並檢查其核心主次版號是否為 `6.1.x`（若偵測到不符的核心分支將直接中止刷寫），若目標 `6.1.x` 子版本與刷機包版本不同則會顯示警告提示。
- **完整原廠 KMI 相容性**：保留 `MODVERSIONS` 並透過 `#ifndef __GENKSYMS__` 與 `ANDROID_KABI_USE` 防護機制，對 Google GKI（`abi_gki_aarch64.stg`）與 Pixel（`abi_gki_aarch64_pixel`）兩份 ABI 符號清單維持零 CRC 漂移；同時停用受保護匯出符號強制檢查，使原廠已簽章的 `system_dlkm` / `vendor_dlkm` 模組皆可正常載入。
- **具 `bbr3_sock_priv` 生命週期防護的 KMI 安全 TCP BBRv3（預設 `bbr3`）**：啟用 `CONFIG_TCP_CONG_BBR3=y` 與 `CONFIG_DEFAULT_BBR3=y`（`net.ipv4.tcp_congestion_control` 預設為 `bbr3`），並同時內建 `bbr`（BBRv1）、`westwood`（TCP Westwood+）、`cubic` 與 `reno`，可於執行時期透過 `sysctl` 切換。利用帶有擁有者與魔數標記的 `struct bbr3_sock_priv` 標頭在 104 位元組的 `icsk_ca_priv` 空間內管理 `struct bbr3` 狀態，防止被動連線呼叫 `sk_clone_lock()` 複製子 socket 時發生指標別名或雙重釋放錯誤。完整技術架構、KMI 繞過原理與移植指南請參閱 [`BBRv3_ZHT.md`](BBRv3_ZHT.md)。
- **預設 `fq` 佇列規則（Qdisc）**：啟用 `CONFIG_NET_SCH_DEFAULT=y` 與 `CONFIG_DEFAULT_FQ=y`（`net.core.default_qdisc = fq`），為 BBRv3 提供精準封包步調（pacing）。
- **內建 CAKE 佇列規則（Wi-Fi 熱點與 USB 網路共享自動掛載）**：啟用 `CONFIG_NET_SCH_CAKE=y`，當開啟 Wi-Fi 無線基地台建立 `ap_br_*` 橋接介面（例如 `ap_br_wlan2`）或開啟 USB 網路共享建立 `ncm[0-9]*`／`rndis[0-9]*` 介面時，自動在出口（**用戶端下載方向**）掛載 `cake`（`diffserv3`、`triple-isolate`、`unlimited`），關閉共享時自動卸載釋放；其他網路介面皆維持 `fq`。考量行動網路速度隨環境劇烈浮動且橋接端點（`ap_br_*`）已完成反 NAT 並採用無背壓的 `IFF_NO_QUEUE`，預設保持不限速並移除多餘的 LAN 側 `nat` 查詢開銷；不同於具備真實 TX 佇列的 USB 介面（`ncm*`/`rndis*`），Wi-Fi 熱點若需積極消除 bufferbloat，建議透過 `tc qdisc change dev ap_br_wlan2 root cake bandwidth <速率>` 將頻寬上限設為實測下載速度的 **85%–90%**（例如測得 `52.7 Mbps` 可設 `45mbit`）。另因原廠 GKI 已內建 `CONFIG_IFB=y`（`ifb0`/`ifb1`），必要時亦可在使用者空間以 `tc` + `mirred` 對用戶端上傳方向進行整形而無需修改核心。
- **原生 NTFS3 讀寫支援**：啟用 `CONFIG_NTFS3_FS=y` 與 `CONFIG_NTFS3_LZX_XPRESS=y`，原生支援掛載 NTFS 檔案系統讀寫及 LZX/XPRESS 解壓縮。
- **原生 SMB2/SMB3（CIFS）網路檔案系統支援**：啟用 `CONFIG_CIFS=y`，支援直接於核心層將 SMB2/SMB3/CIFS 網路共用資料夾（如 NAS 或 Windows 共用目錄）掛載至本機檔案系統。
- **`iptables` / `ip6tables` TTL 與 HL 修改支援**：啟用 `CONFIG_IP_NF_TARGET_TTL`、`CONFIG_IP6_NF_MATCH_HL`、`CONFIG_IP6_NF_TARGET_HL`、`CONFIG_NETFILTER_XT_TARGET_HL` 與 `CONFIG_NETFILTER_XT_MATCH_HL`。
- **省電與網路執行期預設最佳化**：啟用可延遲式 KFENCE 取樣（`CONFIG_KFENCE_DEFERRABLE=y` -> `kfence.deferrable = Y`）、省電型工作佇列（`CONFIG_WQ_POWER_EFFICIENT_DEFAULT=y` -> `workqueue.power_efficient = Y`）、`net.ipv4.tcp_slow_start_after_idle = 0`，以及 `vm.stat_interval = 5`（每 5 秒更新一次）。

## 內建選項一覽

### TCP 壅塞控制演算法（`net.ipv4.tcp_congestion_control`）

| 演算法 | 狀態 | 核心組態 | 說明 |
|---|---|---|---|
| `bbr3` | **預設** | `CONFIG_TCP_CONG_BBR3=y`, `CONFIG_DEFAULT_BBR3=y` | 具 `bbr3_sock_priv` 生命週期防護的 BBRv3 |
| `bbr` | 內建 | `CONFIG_TCP_CONG_BBR=y` | 原版 BBRv1 |
| `westwood` | 內建 | `CONFIG_TCP_CONG_WESTWOOD=y` | 針對無線與行動網路封包遺失更具韌性的 TCP Westwood+ |
| `cubic` | 內建 | `CONFIG_TCP_CONG_CUBIC=y` | 標準 Linux CUBIC |
| `reno` | 內建 | 永遠內建 | 基準 TCP Reno |

### 封包排程器 / 佇列規則（`net.core.default_qdisc` 與 `tc qdisc`）

| Qdisc | 狀態 | 核心組態 | 說明 |
|---|---|---|---|
| `fq` | **全域預設** | `CONFIG_NET_SCH_FQ=y`, `CONFIG_NET_SCH_DEFAULT=y`, `CONFIG_DEFAULT_FQ=y` | 搭配 BBRv3 / BBR 使用的 Fair Queue 步調排程器 |
| `cake` | **`ap_br_*`、`ncm[0-9]*`、`rndis[0-9]*` 自動掛載** | `CONFIG_NET_SCH_CAKE=y` | 自動掛載於 Wi-Fi 熱點（`ap_br_*`）與 USB 網路共享（`ncm[0-9]*`、`rndis[0-9]*`）出口（`diffserv3`、`triple-isolate`、`unlimited`） |
| `fq_codel` | 內建 | `CONFIG_NET_SCH_FQ_CODEL=y` | Fair Queuing Controlled Delay（GKI `gki_defconfig` 原生） |
| `codel` | 內建 | `CONFIG_NET_SCH_CODEL=y` | Controlled Delay AQM（GKI `gki_defconfig` 原生） |
| `htb` | 內建 | `CONFIG_NET_SCH_HTB=y` | 階層式令牌桶流量整形器 |
| `prio` | 內建 | `CONFIG_NET_SCH_PRIO=y` | 優先權頻段排程器 |
| `multiq` | 內建 | `CONFIG_NET_SCH_MULTIQ=y` | 硬體多佇列排程器 |
| `sfq` | 內建 | `CONFIG_NET_SCH_SFQ=y` | 隨機公平佇列排程器 |
| `tbf` | 內建 | `CONFIG_NET_SCH_TBF=y` | 令牌桶速率限制器 |
| `netem` | 內建 | `CONFIG_NET_SCH_NETEM=y` | 網路模擬器 |
| `ingress` / `clsact` | 內建 | `CONFIG_NET_SCH_INGRESS=y` | Ingress Qdisc 與 ingress/egress BPF／過濾器掛鉤（`clsact`） |

### Netfilter 與檔案系統附加功能

- **`iptables` / `ip6tables` TTL 與 HL 修改**：`CONFIG_IP_NF_TARGET_TTL=y`、`CONFIG_IP6_NF_MATCH_HL=y`、`CONFIG_IP6_NF_TARGET_HL=y`、`CONFIG_NETFILTER_XT_TARGET_HL=y`、`CONFIG_NETFILTER_XT_MATCH_HL=y`
- **原生 NTFS3 讀寫支援**：`CONFIG_NTFS3_FS=y`、`CONFIG_NTFS3_LZX_XPRESS=y`
- **原生 SMB2/SMB3（CIFS）網路檔案系統用戶端**：`CONFIG_CIFS=y`

> [!NOTE]
> 由於 Pure GKI 純 `boot` 分區模式不更動原廠 `system_dlkm` 與 `vendor_dlkm`，因此將 `NTFS3` 與 `CIFS` 直接編譯為核心內建（`=y`）而非可載入模組，以略微增加核心 `Image` 體積與常駐攻擊面為代價，換取開機即用的原生檔案系統支援。

### 省電與執行期預設參數

| 參數 | 預設值 | 覆寫方式 | 說明 |
|---|---|---|---|
| `kfence.deferrable` | `Y` | 核心開機參數（`kfence.deferrable=0`） | 透過 `CONFIG_KFENCE_DEFERRABLE=y` 啟用，避免 KFENCE 每 500ms 喚醒閒置 CPU |
| `workqueue.power_efficient` | `Y` | 核心開機參數（`workqueue.power_efficient=0`） | 透過 `CONFIG_WQ_POWER_EFFICIENT_DEFAULT=y` 啟用，將 `WQ_POWER_EFFICIENT` 佇列調度至已喚醒的 CPU |
| `net.ipv4.tcp_slow_start_after_idle` | `0` | `sysctl -w net.ipv4.tcp_slow_start_after_idle=1` | 防止 `cubic`/`westwood`/`reno` 在連線閒置後重置 cwnd（`bbr3`/`bbr` 本身即具備閒置重啟處理） |
| `vm.stat_interval` | `5` | `sysctl -w vm.stat_interval=1` | 將 vmstat 更新週期延長至 5 秒（原本為 1 秒 `HZ`） |

## 支援裝置

單一通用刷機包（`lazy-pixel-kernel-gki-<KVER>-r<N>.zip`）涵蓋所有執行 **Android 17 或更新版本** 的 `android14-6.1` Pixel 裝置：

### 已於實機驗證

- **Pixel 8 系列（`zuma`）**：Pixel 8（`shiba`）、Pixel 8 Pro（`husky`）、Pixel 8a（`akita`）
- **Pixel 9 系列（`zumapro`）**：Pixel 9（`tokay`）、Pixel 9 Pro（`caiman`）、Pixel 9 Pro XL（`komodo`）、Pixel 9 Pro Fold（`comet`）、Pixel 9a（`tegu`）

### 理論支援（尚未於實機測試）

- **Pixel 7 系列（`gs201`）**：Pixel 7（`panther`）、Pixel 7 Pro（`cheetah`）、Pixel 7a（`lynx`）

## 上游追蹤與 GitHub Actions 自動建置

- **4 層滑動窗口並鎖定已認證 Tag**：[`scripts/check-upstream.sh`](scripts/check-upstream.sh) 預設追蹤 **最新 4 個已通過 Google 認證** 的 `common-android14-6.1-YYYY-MM` 分支（目前為 `2026-03` / `6.1.162`、`2026-06` / `6.1.172`、`2026-09` / `6.1.176` 與 `2026-12` / `6.1.182`），會自動略過尚未打上 `_r1` 認證 tag 的新切月分支。每個分支皆嚴格鎖定其最新認證的 `android14-6.1-YYYY-MM_r<N>` tag（僅窗口內最新月份分支設為 `--latest`，較舊季度分支設為 `--latest=false`），並以 `v<KVER>-<YYYY-MM>-r<N>` 發佈 Release 搭配小寫壓縮檔 `lazy-pixel-kernel-gki-<KVER>-r<N>.zip`。只要 4 層窗口內有任一認證版本缺失 Release，workflow 會自動偵測並依月份由舊到新順序重建（`max-parallel: 1`）。
- **共用與分離式 Workflow 架構**：
  - [`.github/workflows/_build-gki.yml`](.github/workflows/_build-gki.yml)：以 `workflow_call` 封裝的共用建置流程，負責解析上游認證版次、偵測缺失或新發佈之 Release、依月份升冪順序進行 Kleaf 編譯（`--config=stamp --config=fast --lto=thin`，`max-parallel: 1`）、AnyKernel3 打包、透過 [`scripts/verify-kernel.py`](scripts/verify-kernel.py) 執行驗證，以及發佈 GitHub Release。此架構便於未來直接為其他核心系列新增獨立排程而無需重複編寫建置邏輯。
  - [`.github/workflows/build-6.1.yml`](.github/workflows/build-6.1.yml)：每週**二 `03:23 UTC` 與週五 `05:20 UTC`** 自動執行 `android14-6.1`（`window: 4`），僅針對最新認證 `_r<N>` tag 尚未發佈 Release 的分支啟動 runner。
- **手動建置與分支指定**：
  - 於 GitHub Actions 頁面開啟 **Build LazyPixelKernel GKI 6.1** -> **Run workflow** 即可隨時手動觸發（可選填 `manifest_branch`，例如指定 `common-android14-6.1-2026-06`，或勾選 `force_build` 強制重編）。
  - 於本機查詢：執行 `./scripts/check-upstream.sh --window 4 --json` 可列出 4 層認證窗口目標，或透過 `./scripts/check-upstream.sh --branch <manifest-branch>` 查詢單一指定 AOSP 分支。

## 本機編譯與驗證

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

## 刷入與實機驗證

1. 在 OrangeFox / TWRP（或任何支援 AnyKernel3 的刷寫工具）中刷入 `lazy-pixel-kernel-gki-<KVER>-r<N>.zip`。
2. 重新開機進入 Android 後，透過 `adb shell` 或終端機執行驗證：

```sh
cat /proc/version
cat /proc/sys/net/core/default_qdisc                         # fq
cat /proc/sys/net/ipv4/tcp_available_congestion_control     # 應包含 reno, bbr3, bbr, westwood, cubic
cat /proc/sys/net/ipv4/tcp_congestion_control               # 預設為 bbr3
cat /sys/module/kfence/parameters/deferrable                # Y
cat /sys/module/workqueue/parameters/power_efficient        # Y
cat /proc/sys/net/ipv4/tcp_slow_start_after_idle            # 0
cat /proc/sys/vm/stat_interval                              # 5
grep -E 'ntfs3|cifs|smb3' /proc/filesystems
# 請先開啟 Wi-Fi 無線基地台或 USB 網路共享，再確認已自動掛載 CAKE：
tc qdisc | grep -E -A2 'ap_br_|ncm[0-9]|rndis[0-9]'
```

3. 選用：如有需要，可隨時於執行期切換 TCP 壅塞控制演算法（例如切換至 `bbr`、`westwood` 或 `cubic`）：

```sh
su -c 'sysctl -w net.ipv4.tcp_congestion_control=bbr'       # 或 westwood / cubic / bbr3
```

### 進階實機壓力測試（選用）

1. **熱點 CAKE 封包計數與頻寬上限測試**（確認熱點流量確實經過 `ap_br_wlan2` 的 CAKE，並可視需要以實測下載速度的 85%–90% 啟用主動整形）：

```sh
su -c 'tc -s qdisc show dev ap_br_wlan2'
# 選用：針對用戶端下載方向（egress）設定頻寬上限以啟用 AQM／壓低 bufferbloat：
su -c 'tc qdisc change dev ap_br_wlan2 root cake bandwidth 45mbit'
```

2. **BBRv3 slab 記憶體洩漏檢查（`bbr3_release()` 生命週期測試）**：在產生 TCP 連線流量的情況下反覆切換壅塞控制演算法（`bbr3` <-> `cubic` <-> `bbr`），並比對前後 `/proc/slabinfo` 的 `kmalloc-192`／`kmalloc-256` 數量，確認每個 socket 動態配置的 `struct bbr3` 皆正常釋放：

```sh
su -c "grep -E '^kmalloc-(192|256) ' /proc/slabinfo"
# 產生連線同時反覆切換演算法，等待連線關閉後再次檢查：
su -c 'for cc in cubic bbr bbr3 cubic bbr3; do sysctl -w net.ipv4.tcp_congestion_control=$cc; sleep 2; done'
su -c "grep -E '^kmalloc-(192|256) ' /proc/slabinfo"
```

## 致謝

本專案於程式碼實作與打包工具鏈中直接使用了下列開源專案的原始碼、設計模式與工具：

- **Android Open Source Project (AOSP)** — Android Common Kernel（`android14-6.1`）與 Kleaf Bazel 核心建置系統（[android.googlesource.com/kernel/common](https://android.googlesource.com/kernel/common)）。
- **Google BBR** — 上游 TCP BBRv3 壅塞控制演算法與核心 TCP 堆疊掛鉤實作（[github.com/google/bbr](https://github.com/google/bbr)）。
- **`iliyian/k80-zorn-bbr`** — 提出 `bbr_sock_priv`（`state`、`owner`、`magic`）單一 socket 生命週期驗證設計，防範被動連線 `sk_clone_lock()` 造成的狀態別名與雙重釋放問題（[github.com/iliyian/k80-zorn-bbr](https://github.com/iliyian/k80-zorn-bbr)）。
- **AnyKernel3** — 由 osm0sis 開發的純 `boot` 可刷入 ZIP 打包安裝框架（[github.com/osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3)）。
- **Magisk** — 隨包附帶之靜態編譯 `aarch64` 版 `magiskboot` 與 `busybox` 執行檔，用於裝置端 `boot` 映像檔解包／重打包並保留 AVB 2.0 頁尾簽章結構（[github.com/topjohnwu/Magisk](https://github.com/topjohnwu/Magisk)）。
- **Linux 核心上游貢獻者** — CAKE 佇列排程器（`net/sched/sch_cake.c`，Jonathan Morton、Toke Høiland-Jørgensen 與 Bufferbloat 專案）、Paragon NTFS3 檔案系統驅動程式（`fs/ntfs3`，Konstantin Komarov），以及 Linux SMB3/CIFS 用戶端（`fs/smb/client`，Steve French 與其貢獻者）。
- **Google Antigravity** — 協助核心修補開發、KMI 驗證工具鏈、CI 自動化與技術文件撰寫之 AI 程式開發助理。

## 授權條款

本儲存庫與其 Linux 核心修補檔採用 GNU General Public License v2.0 授權發佈（詳見 [`LICENSE`](LICENSE)）。各上游引用元件皆保留其原有授權條款（例如 `tcp_bbr3.c` 採 Dual BSD/GPL 授權）。
