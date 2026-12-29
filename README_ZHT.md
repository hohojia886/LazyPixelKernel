# LazyPixelKernel

[English](README.md) | [繁體中文](README_ZHT.md)

LazyPixelKernel 是專為執行原廠 Android 17 或更新版本的 Google Pixel 7、Pixel 8 與 Pixel 9 系列打造的輕量 Pure GKI（`android14-6.1`）客製化核心。所有改動都整合成單一通用刷機檔，只會替換 `boot` 分區裡的核心映像，完全不會清除資料，也不會動到 Root、自訂 Recovery 或原廠驅動模組。

完整的技術細節、內建核心選項、修補檔清單、本機編譯指令與開發者驗證方式，請參閱 [CHANGELOG_ZHT.md](CHANGELOG_ZHT.md)。想深入了解 BBRv3 實作原理，請參閱 [BBRv3_ZHT.md](BBRv3_ZHT.md)。

## 支援裝置

| 系列 | 支援機型 | 適用系統版本 | 驗證狀態 |
|---|---|---|---|
| Pixel 8 系列（`zuma`） | Pixel 8 / Pixel 8 Pro / Pixel 8a | Android 17+（`6.1.x` GKI） | 已於實機驗證 |
| Pixel 9 系列（`zumapro`） | Pixel 9 / Pixel 9 Pro / Pixel 9 Pro XL / Pixel 9 Pro Fold / Pixel 9a | Android 17+（`6.1.x` GKI） | 已於實機驗證 |
| Pixel 7 系列（`gs201`） | Pixel 7 / Pixel 7 Pro / Pixel 7a | Android 17+（`6.1.x` GKI） | 理論支援（尚未於實機測試） |

> [!WARNING]
> **請務必對齊手機目前原廠的 `6.1.x` 核心版本，切勿盲目刷入最新版本。**
> Google 原廠 Pixel 韌體的核心版本通常會落後於最新的 AOSP GKI 分支（例如手機可能還在 `6.1.172`，但 Releases 上已經出現 `6.1.176` 或 `6.1.182`）。下載前請先前往「設定」→「關於手機」→「Android 版本」→「核心版本」確認目前版本，選擇對應的 `6.1.x` 壓縮檔，並於操作前先備份重要資料。

## 主要特色

- **輕量純 `boot` 設計** — 只替換 `boot` 分區內的核心，完全保留 `init_boot`（Magisk / KernelSU LKM）、`vendor_boot`（OrangeFox / TWRP）、`vendor_kernel_boot`、`vendor_dlkm`、`system_dlkm`、`dtbo` 與手機資料。
- **內建刷機安全檢查與自動備份** — 寫入前會先確認手機屬於相容的 `6.1.x` 核心分支（分支不符會直接中止，子版本不同則會提示警告），自動備份原本的 `boot` 映像，並保留 Android Verified Boot 結構。
- **更快速穩定的網路** — 預設採用 Google **BBRv3** 搭配 `fq` 封包排程，在行動網路與 Wi-Fi 下兼顧傳輸速度與低延遲（同時保留 `bbr`、`westwood`、`cubic` 與 `reno` 可供切換），並內建熱點分享常用的 `iptables` / `ip6tables` TTL 與 HL 修改支援。
- **內建外接硬碟與網路芳鄰支援** — 直接支援 **NTFS** 檔案系統讀寫（含 LZX/XPRESS 壓縮檔）以及掛載 **SMB2/SMB3（Windows / NAS）** 共用資料夾。
- **更安靜省電的預設調整** — 減少不必要的背景喚醒與週期性輪詢，同時維持與 Google Pixel 原廠模組的完整相容性。

## 安裝方式

1. 前往「設定」→「關於手機」→「Android 版本」→「核心版本」，確認目前的 `6.1.x` 核心版本。
2. 前往 [Releases](../../releases) 頁面**下載**對應 `6.1.x` 版本的通用壓縮檔（`lazy-pixel-kernel-gki-<KVER>-r<N>.zip`）。
3. 使用 **OrangeFox Recovery**、**TWRP** 或其他支援 AnyKernel3 的刷寫工具（例如 **Kernel Flasher**）**刷入**後，**重新開機**進入 Android。

### Root 相容說明

- **正在使用 KernelSU / KernelSU-Next（LKM 模式）或 Magisk？** 兩者都位於 `init_boot`，LazyPixelKernel 不會更動該分區，刷完後既有 Root 會原封不動保留。
- **尚未 Root？** 直接在 **OrangeFox / TWRP Recovery** 中刷入即可，手機會維持未 Root 狀態。

## 每月系統更新與還原原廠

安裝 Google 每月系統更新（透過 **Full OTA** 或移除 `-w` 參數的 **Factory Image** 以保留資料）後，只要確認更新後的新核心版本，重新刷入對應的 LazyPixelKernel 壓縮檔即可。

如需完全還原原廠核心，從對應版本的 Google Factory Image（解開裡面的 `image-*.zip`）取出原廠 `boot.img`，或使用刷機前自動產生的備份檔 `/data/local/tmp/boot-before.img`（備用路徑 `/tmp/boot-before.img`），透過 `fastboot` 刷回即可：

```sh
adb reboot bootloader
fastboot flash boot boot.img
fastboot reboot
```

## 自動建置與版本發布

- **涵蓋多個近期版本：** 自動追蹤最新 **4 個通過 Google 認證** 的 `android14-6.1` 分支，讓仍在近期月份韌體上的使用者也能找到相符的核心。
- **定期檢查與自動清理：** GitHub Actions 會於每週**二（`03:23 UTC`）與週五（`05:20 UTC`）** 自動檢查新的認證標籤、建置並驗證缺少的版本，並在成功後自動刪除同一核心版本的舊建置，讓每個核心版本都只保留最新的一版。
- **手動建置：** 隨時可至 GitHub Actions 分頁手動觸發 **Build LazyPixelKernel GKI 6.1** 工作流程；本機編譯指令與詳細流程請見 [CHANGELOG_ZHT.md](CHANGELOG_ZHT.md)。

## 引用與致謝

LazyPixelKernel 建構於下列開源專案與貢獻者的成果之上，特此致謝：

- **Android Open Source Project (AOSP)** — Android Common Kernel（`android14-6.1`）與 Kleaf 建置系統（[android.googlesource.com/kernel/common](https://android.googlesource.com/kernel/common)）。
- **Google BBR** — 上游 TCP BBRv3 壅塞控制演算法（[github.com/google/bbr](https://github.com/google/bbr)）。
- **`iliyian/k80-zorn-bbr`** — 提供安全管理 BBRv3 單一連線狀態生命週期的設計參考（[github.com/iliyian/k80-zorn-bbr](https://github.com/iliyian/k80-zorn-bbr)）。
- **osm0sis（[AnyKernel3](https://github.com/osm0sis/AnyKernel3)）** — 可刷入 ZIP 安裝框架。
- **topjohnwu（[Magisk](https://github.com/topjohnwu/Magisk)）** — `magiskboot` 與 `busybox` 開機映像工具。
- **Linux 核心上游貢獻者** — Paragon **NTFS3** 檔案系統驅動程式（Konstantin Komarov）與 Linux **SMB3/CIFS** 用戶端（Steve French 與貢獻者）。
- **Google Antigravity** — 協助核心修補、驗證工具、CI 自動化與文件整理的 AI 程式開發助理。

## 免責聲明

本專案為非官方社群客製核心，與 Google 無關且未受其背書。修改裝置韌體具有一定風險，操作前請務必備份重要資料與原廠映像檔。

## 授權條款

本儲存庫與核心修補檔採用 GNU General Public License v2.0（`GPL-2.0`）授權，詳見 [LICENSE](LICENSE)。各上游引用元件皆保留其原始授權條款（例如 `tcp_bbr3.c` 採 Dual BSD/GPL 授權）。
