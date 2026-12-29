# 變更紀錄（Changelog）

[English](CHANGELOG.md) | 繁體中文

本檔案記錄 `LazyPixelKernel` 的技術架構、非顯性設計不變原則、內建核心選項、完整修補檔清單、本機編譯與驗證指令，以及依時間排序的更新歷史。內容採結構化格式撰寫，便於日後的 AI 開發助理與人類維護者在修改程式碼前，快速還原設計意圖與權衡依據。一般使用者的安裝與日常說明請參閱 [README_ZHT.md](README_ZHT.md)；BBRv3 架構解析請參閱 [BBRv3_ZHT.md](BBRv3_ZHT.md)。

---

## 維護規範

日後對本儲存庫進行任何非瑣碎變更時，請於「**技術規格與參考**」下方以倒序新增日期區塊（`## [YYYY-MM-DD] <簡短標題>`），並包含以下小節：

- **摘要（Summary）** — 以 1–3 句話說明改動內容與目的。
- **變更內容（Changes）** — 依元件（`patches/`、`scripts/`、`packaging/`、`.github/workflows/`、文件）分組列點，標明精確檔案路徑、符號／組態名稱，以及固定的版本號、commit SHA 與 SHA256 雜湊值。
- **設計理由與不採納建議（Rationale & Rejected Suggestions）** — 記錄重要權衡，以及經查證後刻意不採納的外部審查意見與原因。
- **驗證紀錄（Verification）** — 列出實際執行的本地檢查、CI run 編號／連結與驗證結果。

請保持紀錄精確、客觀，並維持英文版 [`CHANGELOG.md`](CHANGELOG.md) 與本檔 [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md) 同步更新。

---

## 專案不變原則與非顯性設計決策

在修改核心修補檔、Kconfig 組態、打包腳本或 CI 流程前，請維持或有意識地重新評估下列原則：

1. **Pure GKI 純 `boot` 分區邊界（不納入侵入式 Root／廠商掛鉤）**
   - 僅透過 AnyKernel3 將核心 `Image` 重打包至 `boot` 分區（`BLOCK=boot`），完全保留原廠 `init_boot`、`vendor_boot`、`vendor_kernel_boot`、`vendor_dlkm`、`system_dlkm` 與 `dtbo`。
   - [`scripts/verify-kernel.py`](scripts/verify-kernel.py) 強制禁止的組態樣式：`KERNELSU`、`SUSFS`、`SCHED_BORE`、`*_KSU*`。
   - 完整保留模組簽章與 ABI 保護：`CONFIG_MODVERSIONS=y`、`CONFIG_MODULE_SIG=y`、`CONFIG_MODULE_SIG_PROTECT=y` 與 `CONFIG_KPROBES=y`（維持原廠 `SCHEDSTATS`）。
   - 對 `common/android/abi_gki_aarch64.stg` 與 `common/android/abi_gki_aarch64_pixel` 兩份 ABI 清單維持零 KMI CRC 漂移（於 `patches/0001-*` 透過 `#ifndef __GENKSYMS__` 與 `ANDROID_KABI_USE` 達成）。

2. **BBRv3 的 KMI 安全生命週期與掉包通知機制（`patches/0001-*`）**
   - `struct bbr3`（約 152 B）透過 `struct bbr3_sock_priv`（`state`、`owner == sk`、`magic`）於堆積動態配置在 104 位元組的 `icsk_ca_priv` 後方，防範 `sk_clone_lock()` 造成的指標別名與雙重釋放。
   - 全部 10 個註冊於 `tcp_bbr_cong_ops` 的回呼與掉包掛鉤函式皆保留 `if (!bbr || !bbr->initialized)` 作為縱深防禦；當極端 OOM 導致 `bbr3_init()` 內的 `kzalloc()` 失敗時，內建編譯模式（`#ifndef MODULE`）會進一步將 `inet_csk(sk)->icsk_ca_ops` 退回 `&tcp_reno`，避免該連線的 cwnd 陷入凍結無反應狀態。選用 `tcp_reno` 而非 `cubic`，是因為 `net/ipv4/tcp_cubic.c` 的 `cubictcp` 為 `static` 私有變數且具內部狀態，而 `tcp_reno` 是 Linux 核心原生（`net/ipv4/tcp_cong.c`，宣告於 `include/net/tcp.h`）無狀態、零依賴的標準安全備胎。
   - `tcp_notify_skb_loss_event()` 改採專用旗標位元 `TCP_CONG_WANTS_SKB_LOST`（`0x8`，納入 `TCP_CONG_MASK` 與 `tcp_bbr_cong_ops.flags`）判斷，取代 `strncmp(ca_ops->name, "bbr3", 4)`，使 `struct tcp_congestion_ops` 維持凍結於 192 B 且對 KMI 零影響。

3. **為何 `patches/0003-*` 從 `gki_defconfig` 移除 `CONFIG_CRYPTO_CCM`／`CMAC`／`MD5`**
   - 在上游 AOSP `android14-6.1`（`fs/smb/client/Kconfig`）中，`config CIFS` 已明確宣告 `select CRYPTO_MD5`、`select CRYPTO_CMAC` 與 `select CRYPTO_CCM`。
   - 啟用 `CONFIG_CIFS=y` 後若仍在 `arch/arm64/configs/gki_defconfig` 保留這三行，會違反正規化 `savedefconfig` 規則，導致 Kleaf 的 `check_defconfig` 編譯失敗。
   - **切勿**在 `patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch` 恢復這三行；最終編譯 `.config` 中三者皆為 `=y`，並已由 [`scripts/verify-kernel.py`](scripts/verify-kernel.py) 的 `REQUIRED_CONFIG_LINES` 強制驗證。
   - `CONFIG_NTFS3_FS=y` 與 `CONFIG_CIFS=y` 刻意採核心內建（`=y`）而非 `.ko` 模組，因純 `boot` 分區模式不更動 `system_dlkm`／`vendor_dlkm`。

4. **為何 `patches/0004-*` 停用 `gki_protected_exports_symbols`**
   - 在 AOSP `kernel/module/main.c` 中，`if (!mod->sig_ok && gki_is_module_protected_export(...)) return -EACCES;` 會阻擋未通過本機編譯金鑰驗章的模組匯出 GKI 受保護符號。
   - 自編 Pure GKI `boot`-only 核心不具備 Google 原廠私鑰且刻意保留原廠 `system_dlkm`，載入原廠模組時 `mod->sig_ok` 為 `false`，若不停用受保護匯出強制檢查，原廠 `system_dlkm` 模組將因 `-EACCES` 無法載入。
   - `gki_module_unprotected.h`（`gki_is_module_unprotected_symbol`）與 `CONFIG_MODULE_SIG=y`／`CONFIG_MODULE_SIG_PROTECT=y` 均維持啟用；清空 `ABI_PROTECTED_EXPORTS_FILE` 後會在 `vmlinux` 產出大小為 `0` 的 `gki_protected_exports_symbols`。

5. **網路預設值（`patches/0005-*`）**
   - `net.ipv4.tcp_ecn` 刻意維持 AOSP 原廠設定（`2`）——實機測試顯示強制改為 `1` 會在部分遠端伺服器或中介設備造成影音串流卡頓。
   - CAKE 自動掛載（`patches/0002-*`）與 `CONFIG_NET_SCH_CAKE=y` 已刻意移除：實機量測（`tc -s qdisc show dev ap_br_wlan2`：`356,471 pkt`、`dropped 2`、`requeues 0`）證實於變動劇烈的行動網路與 `IFF_NO_QUEUE` 橋接介面幾乎無實際效益；移除後 Wi-Fi 熱點（`ap_br_*`）恢復原廠 `noqueue` 快路徑，USB 與其他介面則使用全域預設 `fq`。註：[`patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch`](patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch) 雖已移除 `CONFIG_NET_SCH_CAKE=y`，但刻意保留歷史檔名以維持既有文件連結有效。

6. **刷機前核心版本安全檢查（`packaging/anykernel.sh.in`）**
   - 優先解包目標分區的 `$SPLITIMG/kernel` 檢查版本（僅在不存在時退回 `uname -r`），當 `major.minor != @KMAJOR@`（`6.1`）時**強制中止**。
   - 同屬 `6.1.x` 時因 KMI 相容，若完整 `@KVER@` 子版本不同僅印出**警告（Warning）**並繼續刷寫，兼顧跨小版測試彈性與防呆提醒。

7. **CI、腳本、授權與文件規範**
   - Workflow 觸發條件：僅限排程（`build-6.1.yml`）與 `workflow_dispatch`，**切勿**加入 `push` 觸發。
   - 編譯與快取：維持 `--config=stamp --config=fast --lto=thin`，且**僅快取** `/tmp/pkg_cache`（不快取 Bazel／Kleaf 建置產物）。
   - 追蹤視窗：[`scripts/check-upstream.sh`](scripts/check-upstream.sh) 追蹤最新 `4` 個已通過 Google 認證的 `android14-6.1-YYYY-MM` 分支，遇缺漏 Release 依月份由舊到新依序重建（`max-parallel: 1`）。
   - Release 保留原則：[`scripts/cleanup-old-releases.py`](scripts/cleanup-old-releases.py) 依核心版本 `<kver>` 僅保留最新一筆正式發布，刪除舊版 `rN`／`-bN` Release 與 tag，並略過 Draft 與非標準 tag。
   - 檔案權限：維持全部 5 支腳本為 `100755`（`packaging/make-zip.sh`、`scripts/apply-patches.sh`、`scripts/check-upstream.sh`、`scripts/cleanup-old-releases.py` 與 `scripts/verify-kernel.py`）。
   - 不可更名 `patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch`。
   - 授權條款：採用 GNU General Public License v2.0（[`LICENSE`](LICENSE)）。
   - 維持英文文件（`README.md`、`BBRv3.md`、`CHANGELOG.md`，除第 3 行語言切換外全英文）與繁體中文文件（`README_ZHT.md`、`BBRv3_ZHT.md`、`CHANGELOG_ZHT.md`，無簡體字）同步。

---

## 技術規格與參考

### 完整修補檔清單（共 4 個活躍修補檔）

1. `patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch` — 具 `bbr3_sock_priv` 生命週期防護、`#ifndef MODULE` `&tcp_reno` OOM 退回機制與 `TCP_CONG_WANTS_SKB_LOST`（`0x8`）旗標的 KMI 安全 TCP BBRv3（詳見 [`BBRv3.md`](BBRv3.md)／[`BBRv3_ZHT.md`](BBRv3_ZHT.md)）。
2. `patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch` — 啟用 `bbr3` 預設（保留 `bbr`／`westwood`／`cubic`／`reno`）、預設 `fq` Qdisc、TTL／HL netfilter 目標與比對、內建 `NTFS3`（LZX/XPRESS）與 `CIFS`、`WQ_POWER_EFFICIENT_DEFAULT=y` 與 `KFENCE_DEFERRABLE=y`（`CONFIG_NET_SCH_CAKE=y` 已於 `2026-12-16` 移除；刻意保留檔名以維持連結穩定；`CRYPTO_CCM`／`CMAC`／`MD5` 因 `CIFS` `select` 與 Kleaf `check_defconfig` 規則省略）。
3. `patches/0004-gki-disable-protected-exports-enforcement.patch` — 清空 `gki_protected_exports_symbols`（`size=0`），使純 `boot` 模式下的 Google 原廠簽章 `system_dlkm` 模組可正常載入而不觸發 `-EACCES`。
4. `patches/0005-kernel-optimize-power-and-network-defaults.patch` — 設定 `sysctl_tcp_slow_start_after_idle = 0` 與 `sysctl_stat_interval = 5 * HZ`，並維持 `net.ipv4.tcp_ecn` 為 AOSP 原廠設定（`2`）。

*（註：`0002-net-sched-auto-attach-CAKE-qdisc-on-tethering.patch` 已於 `2026-12-16` 移除。）*

### 內建核心選項

#### TCP 壅塞控制演算法（`net.ipv4.tcp_congestion_control`）

| 演算法 | 狀態 | 核心組態 | 說明 |
|---|---|---|---|
| `bbr3` | **預設** | `CONFIG_TCP_CONG_BBR3=y`, `CONFIG_DEFAULT_BBR3=y` | 具 `bbr3_sock_priv` 生命週期防護的 BBRv3 |
| `bbr` | 內建 | `CONFIG_TCP_CONG_BBR=y` | 原版 BBRv1 |
| `westwood` | 內建 | `CONFIG_TCP_CONG_WESTWOOD=y` | 針對無線與行動網路封包遺失更具韌性的 TCP Westwood+ |
| `cubic` | 內建 | `CONFIG_TCP_CONG_CUBIC=y` | 標準 Linux CUBIC |
| `reno` | 內建 | 永遠內建 | 基準 TCP Reno |

#### 封包排程器 / 佇列規則（`net.core.default_qdisc` 與 `tc qdisc`）

| Qdisc | 狀態 | 核心組態 | 說明 |
|---|---|---|---|
| `fq` | **全域預設** | `CONFIG_NET_SCH_FQ=y`, `CONFIG_NET_SCH_DEFAULT=y`, `CONFIG_DEFAULT_FQ=y` | 搭配 BBRv3 / BBR 使用的 Fair Queue 步調排程器 |
| `fq_codel` | 內建 | `CONFIG_NET_SCH_FQ_CODEL=y` | Fair Queuing Controlled Delay（GKI `gki_defconfig` 原生） |
| `codel` | 內建 | `CONFIG_NET_SCH_CODEL=y` | Controlled Delay AQM（GKI `gki_defconfig` 原生） |
| `htb` | 內建 | `CONFIG_NET_SCH_HTB=y` | 階層式令牌桶流量整形器 |
| `prio` | 內建 | `CONFIG_NET_SCH_PRIO=y` | 優先權頻段排程器 |
| `multiq` | 內建 | `CONFIG_NET_SCH_MULTIQ=y` | 硬體多佇列排程器 |
| `sfq` | 內建 | `CONFIG_NET_SCH_SFQ=y` | 隨機公平佇列排程器 |
| `tbf` | 內建 | `CONFIG_NET_SCH_TBF=y` | 令牌桶速率限制器 |
| `netem` | 內建 | `CONFIG_NET_SCH_NETEM=y` | 網路模擬器 |
| `ingress` / `clsact` | 內建 | `CONFIG_NET_SCH_INGRESS=y` | Ingress Qdisc 與 ingress/egress BPF／過濾器掛鉤（`clsact`） |

#### Netfilter 與檔案系統附加功能

- **`iptables` / `ip6tables` TTL 與 HL 修改**：`CONFIG_IP_NF_TARGET_TTL=y`、`CONFIG_IP6_NF_MATCH_HL=y`、`CONFIG_IP6_NF_TARGET_HL=y`、`CONFIG_NETFILTER_XT_TARGET_HL=y`、`CONFIG_NETFILTER_XT_MATCH_HL=y`
- **原生 NTFS3 讀寫支援**：`CONFIG_NTFS3_FS=y`、`CONFIG_NTFS3_LZX_XPRESS=y`
- **原生 SMB2/SMB3（CIFS）網路檔案系統用戶端**：`CONFIG_CIFS=y`

> [!NOTE]
> 由於 Pure GKI 純 `boot` 分區模式不更動原廠 `system_dlkm` 與 `vendor_dlkm`，因此將 `NTFS3` 與 `CIFS` 直接編譯為核心內建（`=y`）而非可載入模組，以略微增加核心 `Image` 體積與常駐攻擊面為代價，換取開機即用的原生檔案系統支援。

#### 省電與執行期預設參數

| 參數 | 預設值 | 覆寫方式 | 說明 |
|---|---|---|---|
| `kfence.deferrable` | `Y` | 核心開機參數（`kfence.deferrable=0`） | 透過 `CONFIG_KFENCE_DEFERRABLE=y` 啟用，避免 KFENCE 每 500ms 喚醒閒置 CPU |
| `workqueue.power_efficient` | `Y` | 核心開機參數（`workqueue.power_efficient=0`） | 透過 `CONFIG_WQ_POWER_EFFICIENT_DEFAULT=y` 啟用，將 `WQ_POWER_EFFICIENT` 佇列調度至已喚醒的 CPU |
| `net.ipv4.tcp_slow_start_after_idle` | `0` | `sysctl -w net.ipv4.tcp_slow_start_after_idle=1` | 防止 `cubic`/`westwood`/`reno` 在連線閒置後重置 cwnd（`bbr3`/`bbr` 本身即具備閒置重啟處理） |
| `vm.stat_interval` | `5` | `sysctl -w vm.stat_interval=1` | 將 vmstat 更新週期延長至 5 秒（原本為 1 秒 `HZ`） |

### 自動化流程與工具鎖定版本

- **`.github/workflows/build-6.1.yml` 與 [`.github/workflows/_build-gki.yml`](.github/workflows/_build-gki.yml)：** 每週**二 `03:23 UTC` 與週五 `05:20 UTC`**（`23 3 * * 2`、`20 5 * * 5`）自動透過 [`scripts/check-upstream.sh`](scripts/check-upstream.sh) 解析最新 `window: 4` 個已通過 Google 認證的 `common-android14-6.1-YYYY-MM` 分支（自動略過尚未打上 `_r1` 標籤的新月分支）。缺失版本會依月份由舊到新依序（`max-parallel: 1`）以 Kleaf 建置（`--config=stamp --config=fast --lto=thin`）、打包為純 `boot` AnyKernel3 壓縮檔（`lazy-pixel-kernel-gki-<KVER>-r<N>.zip`）、透過 [`scripts/verify-kernel.py`](scripts/verify-kernel.py) 驗證、發佈 GitHub Release（`v<KVER>-<YYYY-MM>-r<N>`，僅窗口內最新月份分支標註 `--latest`），並執行 `cleanup` job 呼叫 [`scripts/cleanup-old-releases.py`](scripts/cleanup-old-releases.py)。
- **本機查詢上游指令：**
  - `./scripts/check-upstream.sh --window 4 --json`
  - `./scripts/check-upstream.sh --branch <manifest-branch>`
- **手動觸發建置：** 於 GitHub Actions 分頁開啟 **Build LazyPixelKernel GKI 6.1** → **Run workflow**（可選填 `manifest_branch`，例如 `common-android14-6.1-2026-06`，或勾選 `force_build`）。
- **外部工具與 Actions 鎖定版本：**
  - `AnyKernel3`：`41f04bdb4ee30a44e429c2c1131d5e8bb32b15f1`（`AK3_SHA256=792b37fec7d1221570a4f1deb777a2d2cb8261596b1465a70bd7abfb30e268a2`）
  - `Magisk`：`v31.0`（`MAGISK_SHA256=2c8a488b9a5293e578e95ae4f07e3c57aba4feec4a52ca4dd852a2692d6dd4e8`）
  - `git-repo`：`v2.71`（`REPO_SHA256=05f571deafd6ed6da0d20fa707dde29aa5624dbf35553d697a40dbdd4c8d178a`）
  - `actions/checkout@11d5960a326750d5838078e36cf38b85af677262`（`v4.4.0`）
  - `actions/cache@0057852bfaa89a56745cba8c7296529d2fc39830`（`v4.3.0`）
  - `actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02`（`v4.6.2`）

### 本機編譯與驗證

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

### 開發者實機驗證與壓力測試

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
```

執行期切換 TCP 壅塞控制演算法：

```sh
su -c 'sysctl -w net.ipv4.tcp_congestion_control=bbr'       # 或 westwood / cubic / bbr3
```

選用之 BBRv3 slab 記憶體洩漏檢查（`bbr3_release()` 生命週期測試）——在產生 TCP 連線流量的情況下反覆切換壅塞控制演算法（`bbr3` <-> `cubic` <-> `bbr`），比對前後 `/proc/slabinfo` 的 `kmalloc-192`／`kmalloc-256` 數量，確認每個 socket 動態配置的 `struct bbr3` 皆正常釋放：

```sh
su -c "grep -E '^kmalloc-(192|256) ' /proc/slabinfo"
# 產生連線同時反覆切換演算法，等待連線關閉後再次檢查：
su -c 'for cc in cubic bbr bbr3 cubic bbr3; do sysctl -w net.ipv4.tcp_congestion_control=$cc; sleep 2; done'
su -c "grep -E '^kmalloc-(192|256) ' /proc/slabinfo"
```

---

## [2026-12-29] 精簡 README 並將技術規格整合至 Changelog

### 摘要
比照 `ArisePixelKernel`（`17-qpr2`）的文件分工重組 `README.md`／`README_ZHT.md` 與 `CHANGELOG.md`／`CHANGELOG_ZHT.md`。所有低階技術細節皆完整遷移至 `CHANGELOG*.md` 並未遺失，同時補登 `2026-12-21` 的自動清理舊版 Release 紀錄（`5a17ce2`）。

### 變更內容
- **[`README.md`](README.md) 與 [`README_ZHT.md`](README_ZHT.md)**
  - 改寫為面向一般使用者的白話說明：支援裝置表格、`6.1.x` 版本對齊警告、主要特色、3 步驟安裝說明、**Root 相容說明**、**每月系統更新與還原原廠**、**自動建置與版本發布**、**引用與致謝**、**免責聲明**與**授權條款**。
  - 移除原始 Kconfig 旗標、內部 C／ABI 符號、`repo init`／`bazel build` 指令與 `/proc/slabinfo` 壓力測試等開發者內容。
- **[`CHANGELOG.md`](CHANGELOG.md) 與 [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md)**
  - 新增「**技術規格與參考**」章節，集中收錄 4 個活躍修補檔清單、內建核心選項表格、`NTFS3`／`CIFS` `=y` 權衡說明、CI／外部工具鎖定版本、本機編譯驗證指令，以及開發者實機驗證與 BBRv3 slab 洩漏測試指令。
  - 更新不變原則 #7，納入依 `<kver>` 保留最新 Release 規則（`scripts/cleanup-old-releases.py`）與全部 5 支腳本之 `100755` 權限規範。
  - 補登 `[2026-12-21]` commit `5a17ce2` 之更新紀錄。

### 設計理由與不採納建議
- 原先將低階 Kconfig 表格、ABI 說明與 Bazel 編譯指令放在 `README_ZHT.md` 會讓一般下載安裝的使用者感到資訊過載。比照 `ArisePixelKernel` 區分「一般使用者指南（`README*.md`）」與「維護者／AI 技術參考（`CHANGELOG*.md`）」，可兼顧易讀性與完整知識保存。

### 驗證紀錄
- 檢查雙語純淨度（英文檔除第 3 行切換連結外無 CJK；`_ZHT` 檔無簡體字）、`README*.md` 無低階技術術語殘留、相對 Markdown 連結有效性、全部歷史更新區塊完整保留、`git status` 範圍僅限 4 份文件，以及全部 5 支腳本維持 `100755` 權限。

---

## [2026-12-21] 自動清理同核心版本的舊版 Release 與 Tag（`5a17ce2`）

### 摘要
新增於建置成功後依核心版本自動清理舊版 GitHub Release 與 git tag 的機制，使每個不同的 `6.1.x` 核心版本都只保留最新的一筆正式發布。

### 變更內容
- **`scripts/cleanup-old-releases.py`**（權限 `100755`）
  - 透過 `gh release list --json tagName,isDraft,isLatest` 讀取已發布之正式 Release，解析符合 `^v(?P<kver>\d+\.\d+\.\d+)-(?P<month>\d{4}-\d{2})-r(?P<rev>\d+)(?:-b(?P<build>\d+))?$` 的 tag，略過 Draft 與非標準命名，依 `<kver>` 分組並以整數 `(month, rev, build)` 降冪排序。
  - 每組保留最新 1 筆，其餘依序刪除 Release（`gh release delete --yes`）與對應 tag ref（`DELETE repos/<repo>/git/refs/tags/<tag>`）。支援 `--dry-run` 並將摘要寫入 `$GITHUB_STEP_SUMMARY`。
- **`.github/workflows/_build-gki.yml`**
  - 新增 `cleanup` job（`runs-on: ubuntu-24.04`、`timeout-minutes: 5`、釘選 `actions/checkout@11d5960a326750d5838078e36cf38b85af677262`），執行條件為 `if: always() && needs.check.result == 'success' && (needs.build.result == 'success' || needs.build.result == 'skipped')`。

### 設計理由與不採納建議
- 避免同一核心版本 `<kver>` 持續累積多個重複的 `rN` Release，同時保留不同核心版本的各自最新版（採 `1A` 保留原則，不額外刪除滑動窗口以外的其他 `<kver>`）。
- 限制僅在 `build` 成功或略過時執行清理，確保新版編譯失敗時絕不會誤刪既有可用版本。

### 驗證紀錄
- 通過 `python3 -m py_compile`、Ruby YAML 驗證、`plan_cleanup()` 單元測試（含 `r2` vs `r11`、`-b5` vs `-b12`、跨月份同版號、Draft 與非標準 tag 略過）與 `--dry-run` 實測。
- 已於 GitHub Actions 實際執行（`50708563713`、`51034784682`、`51783847041`）驗證運作正常，線上精確維持 4 個乾淨 Release：`v6.1.182-2026-12-r3`（`Latest`）、`v6.1.176-2026-09-r12`、`v6.1.172-2026-06-r23` 與 `v6.1.162-2026-03-r28`。

---

## [2026-12-16] 移除 CAKE 佇列規則（刪除 0002 修補與 `CONFIG_NET_SCH_CAKE`）

### 摘要
徹底移除 CAKE 自動掛載（`patches/0002`）與 `CONFIG_NET_SCH_CAKE=y`（`patches/0003`），在實機熱點數據證實變動行動網路環境下效益極低後，讓核心回歸純淨的 `fq`／原廠 `noqueue` 路徑。

### 變更內容

- **移除 `patches/0002-net-sched-auto-attach-CAKE-qdisc-on-tethering.patch`**
  - 透過 `git rm` 刪除（[`scripts/apply-patches.sh`](scripts/apply-patches.sh) 會動態依序搜尋 `*.patch`，因此 `0003`–`0005` 無需更名）。

- **`patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch`**
  - 移除 `+CONFIG_NET_SCH_CAKE=y` 並更新 commit 主旨，同時保留原始檔案名稱不變。

- **`scripts/verify-kernel.py`**
  - 從 `REQUIRED_CONFIG_LINES` 移除 `"CONFIG_NET_SCH_CAKE=y"`，並從 `REQUIRED_FEATURE_SYMBOLS` 移除 `"cake_qdisc_ops"`。

- **`packaging/anykernel.sh.in` 與 `.github/workflows/_build-gki.yml`**
  - 從 `packaging/anykernel.sh.in` 的 `kernel.string` 移除 `CAKE/tether`。
  - 從 `.github/workflows/_build-gki.yml` Release Notes 範本刪除 CAKE 功能描述與 `tc qdisc | grep -E -A2 'ap_br_|ncm[0-9]|rndis[0-9]'` 驗證行。

- **文件**
  - 更新 [`README.md`](README.md)、[`README_ZHT.md`](README_ZHT.md)、[`CHANGELOG.md`](CHANGELOG.md) 與 [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md)，移除 CAKE 特色表格／測試指令並記錄移除理由。

### 設計理由
- 實機測試數據（`tc -s qdisc show dev ap_br_wlan2`：`sent 454435270 bytes 356471 pkt (dropped 2, overlimit 0, requeues 0)`）顯示 `unlimited` CAKE 在 `IFF_NO_QUEUE` 橋接介面幾乎不觸發佇列管理，卻增加每個封包的雜湊／排程計算成本。
- 固定頻寬上限難以應對行動網路劇烈波動的速率（實測依地點與頻段在 20–450+ Mbps 間跳動）。
- 原廠 GKI 已內建 `fq`（全域預設）、`fq_codel`、`codel`、`htb`、`tbf` 與 `CONFIG_IFB=y`；徹底移除 `0002` 與 `CONFIG_NET_SCH_CAKE` 可讓 `ap_br_*` 恢復零負擔的原廠 `noqueue` 轉發、USB 共享使用與 BBRv3 搭配的最佳 `fq`，同時縮小 `Image` 體積並免去自訂 `net/sched/` C 碼維護成本。

### 驗證紀錄
- 針對全部 4 個認證 AOSP tag（`2026-03_r26`、`2026-06_r22`、`2026-09_r11`、`2026-12_r1`）驗證 [`scripts/apply-patches.sh`](scripts/apply-patches.sh)（其餘 4 支 patch `0001`、`0003`、`0004`、`0005`）皆零衝突套用通過。
- 確認 `patches/0001*`、`patches/0004*`、`patches/0005*` 未異動；通過 YAML、Shell／Python 語法、雙語純淨度與 `100755` 權限檢查。

---

## [2026-12-16] BBRv3 OOM 退回與掉包旗標、移除 CAKE LAN NAT、GPL-2.0 授權與雙語變更紀錄

### 摘要
針對外部核心程式碼審查（Claude）逐項比對 [`patches/0001`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch)、[`patches/0002`](patches/0002-net-sched-auto-attach-CAKE-qdisc-on-tethering.patch)、上游 AOSP `android14-6.1` 原始碼與實機熱點 `tc -s` 統計數據。優化了 `0001`（OOM 時退回 `tcp_reno` + `TCP_CONG_WANTS_SKB_LOST` 旗標）與 `0002`（移除多餘的 LAN 側 `CAKE_FLOW_NAT_FLAG`），補齊 GPL-2.0 [`LICENSE`](LICENSE)，補充實機壓力測試與架構權衡說明，並新增繁體中文版 [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md)。

### 變更內容

- **`patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`**
  - `include/net/tcp.h`：新增 `#define TCP_CONG_WANTS_SKB_LOST 0x8` 並納入 `TCP_CONG_MASK`（純巨集定義，對 KMI 零影響）。
  - `net/ipv4/tcp_bbr3.c`：
    - 於 `bbr3_init()` 遭遇 `kzalloc()` 失敗時加入 `#ifndef MODULE` 保護的 `inet_csk(sk)->icsk_ca_ops = &tcp_reno;` 退回機制，避免極端 OOM 下該條連線 cwnd 凍結，同時完整保留所有現有 `if (!bbr || !bbr->initialized)` 防護。
    - 於 `tcp_bbr_cong_ops.flags` 加入 `TCP_CONG_WANTS_SKB_LOST`。
  - `net/ipv4/tcp_input.c`：將 `tcp_notify_skb_loss_event()` 中的 `strncmp(ca_ops->name, "bbr3", 4) == 0` 改為 `ca_ops->flags & TCP_CONG_WANTS_SKB_LOST`。

- **`patches/0002-net-sched-auto-attach-CAKE-qdisc-on-tethering.patch`**
  - `net/sched/sch_cake.c`：移除 `cake_init()` 中對 LAN 側 tethering 介面自動附加的 `CAKE_FLOW_NAT_FLAG`；保留 `diffserv3`、`triple-isolate` 與 `unlimited`（`rate_bps = 0`）。

- **`.github/workflows/_build-gki.yml`**
  - 將 Release Notes 的 CAKE 特色說明由 ``(`diffserv3`, `triple-isolate`, `nat`)`` 更新為 ``(`diffserv3`, `triple-isolate`, `unlimited`)``。

- **`LICENSE`**
  - 補上取自 AOSP `LICENSES/preferred/GPL-2.0` 之完整 GNU General Public License v2.0 原文。

- **文件**
  - 更新 [`BBRv3.md`](BBRv3.md) 與 [`BBRv3_ZHT.md`](BBRv3_ZHT.md)（步驟 2 與步驟 3），同步說明 `#ifndef MODULE` `tcp_reno` OOM 退回、完整回呼空指標防護及 `TCP_CONG_WANTS_SKB_LOST` 旗標分派。
  - 更新 [`README.md`](README.md) 與 [`README_ZHT.md`](README_ZHT.md)：釐清 CAKE 僅控管出口（用戶端下載方向）、`IFF_NO_QUEUE` `unlimited` 行為、85%–90% 限速建議與原廠已內建 `CONFIG_IFB=y`；補充 `NTFS3`／`CIFS` 採 `=y` 的映像體積與攻擊面權衡；新增選用實機壓力測試（`tc -s qdisc show` 與 CC 切換 `/proc/slabinfo` 洩漏檢查）；新增授權條款章節；將 `README_ZHT.md` 連結指向 [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md)。
  - 更新 [`CHANGELOG.md`](CHANGELOG.md) 並建立對應的 [`CHANGELOG_ZHT.md`](CHANGELOG_ZHT.md) 與雙語切換連結。

### 設計理由與審查查證紀錄
- **Claude #1（指稱 `kzalloc` 失敗時 `bbr3_main`／`bbr3_set_state` 會 NULL 解參考造成 Panic）**：嚴重度屬誤判——逐行檢查 `0001` 確認全部 10 個註冊回呼（`bbr3_main`、`bbr3_set_state`、`bbr3_cwnd_event`、`bbr3_undo_cwnd`、`bbr3_ssthresh`、`bbr3_tso_segs` -> `bbr_tso_segs_generic`、`bbr3_get_info`、`bbr3_release`、`bbr3_sndbuf_expand`、`bbr3_init`）加上 `bbr3_skb_marked_lost` 與 `bbr_run_loss_probe_recovery` 皆已具備 `!bbr || !bbr->initialized` 防護，不會發生 Panic。但仍採納以 `#ifndef MODULE` 保護的 `&tcp_reno` 退回機制，讓遭遇極端 OOM 的單一 socket 維持正常壅塞控制而不致 cwnd 凍結，同時避免模組化編譯時發生 refcount 洩漏。
- **Claude #2（熱點 CAKE 效果、`nat` 成本與固定預設上限）**：
  - 實機執行 `tc -s qdisc show dev ap_br_wlan2` 測得 `sent 454435270 bytes 356471 pkt (dropped 2, overlimit 0, requeues 0)`，證實 Pixel 熱點流量確實經過 `ap_br_wlan2` 的 CAKE（未被硬體卸載繞過），同時印證 `IFF_NO_QUEUE` 搭配 `unlimited` 時佇列累積極低。
  - 查閱上游 AOSP `net/sched/sch_cake.c`（`cake_update_flowkeys`）確認 LAN 側出口封包在 `PREROUTING` 已完成反 NAT，故從 `0002` 移除多餘的 `CAKE_FLOW_NAT_FLAG`。
  - 不採納核心固定預設頻寬上限：實測手機本機（463.5 / 34.6 Mbps）與熱點用戶端（30.8–52.7 / 21.2–22.8 Mbps）落差甚大，寬鬆預設值在低速下無效、在高速 Wi-Fi 6E／USB 共享下又會誤限速，因此維持 `unlimited` 並於文件提供 85%–90% 調校指引。
- **原廠 `CONFIG_IFB=y`**：已查證上游 AOSP `arch/arm64/configs/gki_defconfig`（L352）早已內建 `CONFIG_IFB=y`，無需修改核心組態。

### 驗證紀錄
- 針對全部 4 個活躍上游認證 tag（`android14-6.1-2026-03_r26`、`android14-6.1-2026-06_r22`、`android14-6.1-2026-09_r11`、`android14-6.1-2026-12_r1`）執行 `scripts/apply-patches.sh`（5 支 patch `0001`–`0005` 全數 `git am` 零衝突通過）。
- 確認 `patches/0003*`、`patches/0004*`、`patches/0005*` 未異動。
- 通過 YAML 語法（`.github/workflows/*.yml`）、Shell／Python 語法（`bash -n`、`py_compile`）、雙語規範與四支腳本 `100755` 權限檢查。

---

## [2026-12-16] 驗證器強化、供應鏈版本固定、子版本警告與 AI 變更紀錄

### 摘要
針對外部靜態程式碼審查報告（ChatGPT）比對實際 AOSP `android14-6.1` 核心原始碼與 CI 執行紀錄（`actions/runs/49227410486`）。落實高價值的驗證器防呆強化、外部建置依賴釘選與 SHA256 校驗、AnyKernel3 `6.1.x` 子版本不符警告，並建立結構化 `CHANGELOG.md`。五支核心修補檔（`patches/0001`–`0005`）經驗證無誤維持原樣。

### 變更內容

- **`scripts/verify-kernel.py`**
  - 於 `REQUIRED_CONFIG_LINES` 加入 `CONFIG_CRYPTO_CCM=y`、`CONFIG_CRYPTO_CMAC=y` 與 `CONFIG_CRYPTO_MD5=y`，於最終 `.config` 驗證 `CONFIG_CIFS=y` 自動選入此三項演算法。
  - 新增嚴格的 `parse_sha256_file()`，要求單行 64 碼十六進位雜湊值且檔名相符。
  - 強化 `verify_vmlinux_symbols()`（審查 §2.1）：當符號表找不到 `gki_protected_exports_symbols`（含 `.llvm.*` 後綴）或 readelf 格式異常時直接判定失敗，並於 CI log 印出實際比對到的符號名稱與數量，同時強制 `size == 0`。
  - 強化 `verify_kmi()`（審查 §2.2、§9.2）：
    - 新增 `pix_stg_missing = [s for s in pixel_syms if s not in stg_crcs]` 並納入失敗條件（已驗證 `2026-03_r26`、`2026-06_r22`、`2026-09_r11`、`2026-12_r1` 皆為 `0`）。
    - 拒絕空的 `symvers`／`stg_crcs`／`pixel_syms` 解析結果、格式錯誤的 `Module.symvers` 行、巢狀或未閉合 `elf_symbol {` 區塊、異常 key-value 行及缺 `name`/`crc` 的定義項目。
  - 強化 `verify_zip()`（審查 §2.3、§9.1、§2.4）：
    - 將 `.zip.sha256` 改為強制存在並透過 `parse_sha256_file()` 驗證格式與檔名。
    - 同等驗證內部 `Image.sha256`（檔名須為 `Image`）。
    - 新增 `safe_extract_zip()`：執行 `zf.testzip()`，拒絕重複 entry、絕對路徑、反斜線／磁碟機前綴、`..` 路徑穿越、symlink 與 `realpath` 逃逸。
    - 驗證 `anykernel.sh` 同時包含 `@KMAJOR@` 中止檢查與 `@KVER@` 子版本警告語句。

- **`packaging/anykernel.sh.in`**（審查 §2.4 方案 A）
  - 維持 `cur_kmajor != "@KMAJOR@"`（`6.1`）時強制 `abort`。
  - 同屬 `6.1.x` 但 `cur_kver != "@KVER@"` 時改以 `ui_print` 顯示警告並允許繼續刷寫。

- **`packaging/make-zip.sh`**（審查 §3.1、§3.2）
  - 將可變動的 `AnyKernel3` `refs/heads/master.tar.gz` 改釘固定 commit `41f04bdb4ee30a44e429c2c1131d5e8bb32b15f1`（`AK3_SHA256=792b37fec7d1221570a4f1deb777a2d2cb8261596b1465a70bd7abfb30e268a2`）。
  - 固定 Magisk `v31.0` APK 校驗值（`MAGISK_SHA256=2c8a488b9a5293e578e95ae4f07e3c57aba4feec4a52ca4dd852a2692d6dd4e8`），保留快取檔名 `Magisk-v31.0.apk` 以相容 `_build-gki.yml`。
  - 新增 `verify_sha256()`，同時驗證新下載檔（先寫 `.tmp` 再原子移動）與快取檔，校驗失敗即自動刪除損毀檔案並中止。

- **`.github/workflows/_build-gki.yml`**（審查 §3.3、§3.4）
  - 將 GitHub Actions 全部釘選至完整 40 碼 commit SHA：
    - `actions/checkout@11d5960a326750d5838078e36cf38b85af677262`（`v4.4.0`）
    - `actions/cache@0057852bfaa89a56745cba8c7296529d2fc39830`（`v4.3.0`）
    - `actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02`（`v4.6.2`）
  - 將未固定版本的 `storage.googleapis.com/git-repo-downloads/repo` 改從官方不可變 AOSP `git-repo` tag `v2.71` 下載並以 `sha256sum -c` 驗證（`REPO_SHA256=05f571deafd6ed6da0d20fa707dde29aa5624dbf35553d697a40dbdd4c8d178a`）。
  - 同步更新 Release Notes 預刷機安全檢查描述。

- **文件**
  - 建立 [`CHANGELOG.md`](CHANGELOG.md) 並更新 [`README.md`](README.md) 與 [`README_ZHT.md`](README_ZHT.md)。

### 設計理由與不採納建議
- **審查 §7（建議在 `patches/0003-*` 恢復 `CONFIG_CRYPTO_CCM/CMAC/MD5`）**：不採納。查證 AOSP `fs/smb/client/Kconfig` 顯示 `config CIFS` 自動 `select` 此三項；補回 `gki_defconfig` 會導致 Kleaf `check_defconfig` 編譯失敗，改於 `verify-kernel.py` 斷言 `.config` 保留此三項 `=y`。
- **審查 §4（建議縮小 `patches/0004-*` 範圍）**：不採納。查證 AOSP `kernel/module/main.c`（`!mod->sig_ok && gki_is_module_protected_export(...)`）確認停用受保護匯出強制檢查為純 `boot` 搭配原廠 `system_dlkm` 之結構性必要條件。
- **審查 P2 SBOM／JSON manifest**：略過，避免過度設計；各 Release Notes 已完整記錄上游分支、認證 tag、`common` SHA、KREL 與 ZIP SHA256。
- **AnyKernel3 子版本鎖定（§2.4）**：採「警告但允許繼續（方案 A）」取代硬性中止，兼顧 GKI `6.1.x` KMI 跨小版彈性與提醒效果。

### 驗證紀錄
- 通過 `bash -n`（`make-zip.sh`、`apply-patches.sh`、`check-upstream.sh`）、`python3 -m py_compile`（`verify-kernel.py`）與 workflow YAML 語法檢查。
- 完成 `make-zip.sh` 冷下載、熱快取重驗與損毀快取拒絕測試，以及 `anykernel.sh` 方案 A 模擬測試（`6.1.182`、`6.1.172`、`6.6.50`）。
- 完成 `verify-kernel.py` 全項正反單元與整合測試（含 Zip Slip、重複 entry、symlink、缺 sidecar、非法 hex 與異常 STG 攔截），以及 `git-repo v2.71` 下載與校驗測試。

---

## [2026-12-14] 初始正式版本（`dae34a3`）

### 摘要
建立乾淨的 Pure GKI（`android14-6.1`）基線儲存庫，並於 4 層認證滑動窗口完成首批四個正式版本發佈。

### 基線元件
- **核心修補檔（`patches/`）**
  - `0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`：具 `bbr3_sock_priv` 生命週期防護之 TCP BBRv3（詳見 [`BBRv3.md`](BBRv3.md)／[`BBRv3_ZHT.md`](BBRv3_ZHT.md)）與 `#ifndef __GENKSYMS__`／`ANDROID_KABI_USE` KMI 保護。
  - `0002-net-sched-auto-attach-CAKE-qdisc-on-tethering.patch`：於 `ap_br_*`、`ncm[0-9]*` 與 `rndis[0-9]*` 網路共享介面自動掛載 `cake`（當時含 `diffserv3`、`triple-isolate`、`nat`、`unlimited`）。
  - `0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch`：啟用 `bbr3` 預設（內建 `bbr`／`westwood`／`cubic`）、預設 `fq`、`NET_SCH_CAKE`、TTL／HL netfilter、`NTFS3_FS` + `NTFS3_LZX_XPRESS`、`CIFS`、`WQ_POWER_EFFICIENT_DEFAULT` 與 `KFENCE_DEFERRABLE`。
  - `0004-gki-disable-protected-exports-enforcement.patch`：清空 `gki_protected_exports_symbols` 以相容純 `boot` 模式下的原廠 `system_dlkm`。
  - `0005-kernel-optimize-power-and-network-defaults.patch`：設定 `sysctl_tcp_slow_start_after_idle = 0` 與 `sysctl_stat_interval = 5 * HZ`，維持原廠 `net.ipv4.tcp_ecn = 2`。
- **自動化、打包與驗證**
  - `scripts/check-upstream.sh`、`scripts/apply-patches.sh`、`scripts/verify-kernel.py`。
  - `packaging/make-zip.sh`、`packaging/anykernel.sh.in`（支援 Pixel 7 `gs201`、Pixel 8 `zuma`、Pixel 9 `zumapro` 共 14 個裝置代號）。
  - `.github/workflows/build-6.1.yml` 與 `.github/workflows/_build-gki.yml` 依序追蹤最新 4 個認證分支。
- **首批 CI 建置（`actions/runs/49227410486`）與發佈**
  - 發佈 `v6.1.162-2026-03-r26`、`v6.1.172-2026-06-r22`、`v6.1.176-2026-09-r11` 與 `v6.1.182-2026-12-r1`（`Latest`），全數維持 0 KMI 缺失與不符。
