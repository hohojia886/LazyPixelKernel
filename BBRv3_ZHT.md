# 在 Pure GKI（`android14-6.1`）上實作 KMI 安全的 TCP BBRv3

[English](BBRv3.md) | 繁體中文

本技術指引說明如何在 **Pure GKI 純 `boot` 分區** 的 Android 14 Linux 6.1 核心中乾淨整合上游 Google TCP BBRv3——在確保所有 Google 與廠商模組（`system_dlkm`、`vendor_dlkm`、`vendor_boot`、`init_boot`）維持 **零 KMI ABI CRC 漂移** 的同時，徹底防範 `icsk_ca_priv` 指標別名與雙重釋放（double-free）錯誤。

---

## 1. 總覽與實作方式比較

在現代 Android GKI 裝置（例如 Pixel 8 `zuma` 與 Pixel 9 `zumapro`）上，只修改通用的 `boot` 分區是導入 BBRv3 這類 TCP 堆疊功能時限制**最嚴格**的環境：

- 位於原廠 `vendor_dlkm` 與 `system_dlkm` 中的所有樹外（out-of-tree）核心模組皆維持原封不動，且透過 `CONFIG_MODVERSIONS=y` 與 Google ABI 清單（`abi_gki_aarch64.stg`、`abi_gki_aarch64_pixel`）進行嚴格的 **CRC 鎖定**。
- 只要匯出結構（struct）配置或列舉（enum）雜湊值出現哪怕一個位元組的差異，就可能導致開機早期模組載入失敗，或在核心與模組邊界造成難以察覺的記憶體毀損。

相對地，若你能控制更多分區或編譯產物，所受的限制就會依序降低：

| 方案 | 修改範圍 | KMI CRC 限制 | 能否執行 BBRv3？ | 原因與取捨 |
|---|---|---|---|---|
| **Pure GKI 純 `boot`**（本指引／LazyPixelKernel） | 僅限 `boot` 內的通用 `Image` | **最嚴格** —— 所有 GKI + 廠商符號皆需維持 0 CRC 漂移 | **可以** | 工程難度最高，但不需廠商原始碼即可通用於原廠 `init_boot`、`vendor_dlkm`、`system_dlkm` 與第三方 Recovery（`vendor_boot`）。 |
| **完整原始碼／非 GKI 自訂核心**（核心與廠商模組一併編譯） | `Image` + 所有 `vendor_dlkm` / `system_dlkm` 模組 | **寬鬆** —— 模組會直接使用你的標頭檔重新編譯 | **可以（更簡單）** | 可直接套用本 KMI 安全修補，或是直接擴大 `ICSK_CA_PRIV_SIZE` 與擴充 `tcp_congestion_ops`／`tcp_sock`，無需堆積（heap）間接指標或 `__GENKSYMS__` 防護。 |
| **樹外核心模組（透過 `ksud insmod` 載入 `tcp_bbr.ko`）**（例如 `iliyian/k80-zorn-bbr`） | 不修改 `boot`；於執行期載入 `.ko` | 必須完全符合執行中核心的 BTF／struct 偏移與 CFI | **不行（僅限 BBRv1）** | 適合沒有開源 `boot` 的封閉廠商核心用來載入 BBRv1，因 `tcp_bbr.c` 可塞進 104 B 的 `icsk_ca_priv` 且只依賴既有掛鉤；BBRv3 需要改動 `tcp_input.c`、`tcp_output.c` 與 `tcp_rate.c` 等核心網路路徑，無法單靠樹外模組運作。 |

**核心結論：**只要一套 BBRv3 實作能在 Pure GKI（`android14-6.1`）通過零 KMI CRC 漂移驗證，將它移植到任何完整原始碼或非 GKI 核心都會比這更簡單。

---

## 2. 為何直接套用上游 BBRv3 會破壞 Pure GKI（5 大 KMI 阻礙）

```
  Stock Signed Partitions (Untouched)                Replaced Partition (boot)
┌──────────────────────────────────────┐          ┌──────────────────────────────┐
│ vendor_dlkm / system_dlkm (.ko)      │          │ LazyPixelKernel Image        │
│   compiled against stock CRCs:       │   KMI    │   MODVERSIONS=y              │
│   - inet_connection_sock (1536 B)    │◄────────►│   GKI STG  (8894 symbols): 0 │
│   - tcp_congestion_ops   ( 192 B)    │ Boundary │   Pixel    (2943 symbols): 0 │
│   - tcp_sock             (2368 B)    │          │   Built-in TCP stack + BBRv3 │
│   - rate_sample          (  72 B)    │          └──────────────────────────────┘
│   - union tcp_cc_info    (  20 B)    │
└──────────────────────────────────────┘
```

若直接將上游 Linux `google/bbr` v3 套用到 Pure GKI，會改動下列五處對 ABI 敏感的定義並立刻導致 KMI 驗證失敗：

| # | 核心物件 | 原廠 `android14-6.1` GKI | 上游 BBRv3 需求 | 直接套用為何破壞 Pure GKI |
|---|---|---|---|---|
| 1 | `struct bbr3` 與 `icsk_ca_priv` | `struct inet_connection_sock` = **1536 B**<br>`ICSK_CA_PRIV_SIZE` = **104 B** | `sizeof(struct bbr3)` = **152 B** | 超出 `ICSK_CA_PRIV_SIZE` 達 **48 位元組**（觸發 `BUILD_BUG_ON` 編譯失敗）。若直接放大 `icsk_ca_priv`，會改變 `inet_connection_sock` 大小及後續欄位偏移，進而破壞 KMI CRC。 |
| 2 | `struct tcp_congestion_ops` | 固定為 **192 B** | 新增函式指標 `void (*skb_marked_lost)(...)` | 在結尾附加函式指標會使 `tcp_congestion_ops` 膨脹至 200 B，並改變各網路符號的 `genksyms`／STG CRC。 |
| 3 | `struct tcp_sock` | 固定為 **2368 B** | `u8 fast_ack_mode:2;`<br>`u8 tlp_orig_data_app_limited:1;` | 直接附加欄位會改變 `tcp_sock` 大小與 CRC。 |
| 4 | `struct tcp_skb_cb`（`skb->cb[48]`） | 固定 48 位元組的 `sk_buff::cb` 控制緩衝區（`tx.first_tx_mstamp` + `tx.delivered_mstamp` 共兩個 `u64` = 16 B） | 32 位元時間戳記 + `u32 in_flight:20` + `u32 lost` | 若直接將 `u64` 欄位改為 `u32`，當標頭檔被匯出輔助函式解析時，會改變暴露給 `genksyms` 的 `struct tcp_skb_cb` 型別定義。 |
| 5 | `struct rate_sample` / `struct tcp_bbr_info` / `enum tcp_ca_event` | `rate_sample` = **72 B**<br>`union tcp_cc_info` = **20 B**<br>`enum tcp_ca_event` = 6 個列舉值 | 額外 BBRv3 速率欄位、7 個新增 `tcp_bbr_info` 統計欄位、`CA_EVENT_TLP_RECOVERY` | 直接修改這些定義會改動已匯出 TCP 符號（如 `tcp_rack_*`、壅塞輔助函式等）的 `genksyms` CRC。 |

### 為何在本專案中搭配 `#ifndef __GENKSYMS__` 附加欄位是安全的？

在 [`patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch) 中，`#ifndef __GENKSYMS__` 僅是對計算符號雜湊的 `genksyms` 解析器隱藏新增欄位或輔助結構。**對 `genksyms` 隱藏結構配置變化，只有在外部模組永遠不會自行配置、複製或存取該結構原廠前綴之後的範圍時，才具備執行期安全性。**

本修補程式中每一項受保護的擴充都嚴格遵守這條準則：

1. **`struct bbr3` 與 `struct bbr3_sock_priv`**：僅由內建的 `net/ipv4/tcp_bbr3.c` 與 `net/ipv4/tcp_input.c` 存取，廠商模組完全不會接觸。
2. **`struct rate_sample`**：於堆疊（stack）上配置並僅由內建 TCP 核心層（`tcp_input.c`、`tcp_rate.c` 與編進 `vmlinux` 的壅塞控制模組）消耗。除非以本專案標頭重編，外部 `.ko` 壅塞控制模組不會存取位移 72 之後的擴充欄位，且原廠 `vendor_dlkm`／`system_dlkm` 也不會配置或註冊 `struct rate_sample` 擴充內容。
3. **`struct tcp_bbr_info`（`union tcp_cc_info`）**：透過 `tcp_congestion_ops->get_info()`（`net/ipv4/tcp_diag.c`／`ss`）填入，且僅當內建 `tcp_diag` 查詢啟用中的 `bbr3` 時，才由 `tcp_bbr3.c` 寫入擴充欄位。（若遇有外部模組於堆疊上配置固定 20 位元組 `union tcp_cc_info` 且未檢查演算法就呼叫 `INET_DIAG_BBRINFO` 時應避免盲目擴充——但在 Pixel GKI 目標上，`tcp_diag` 與 `bbr3` 皆為核心內建。）
4. **`enum tcp_ca_event`**：`CA_EVENT_TLP_RECOVERY` 附加於所有既有列舉成員之後，確保 `0..CA_EVENT_ECN_IS_CE` 的數值完全不變。

> [!NOTE]
> **刻意省略 PLB（`tcp_plb.c`）**：上游 `google/bbr` v3 附帶的 Protective Load Balancing（透過重算 IPv6 Flow Label 供資料中心 ECMP/WCMP 交換器分流，並新增多組 sysctl 與 per-netns 結構）會額外增加 netns／sysctl 維護介面，卻對 Pixel 行動裝置的 Wi-Fi／5G 連線沒有實質助益；省略 `tcp_plb.c` 能讓 Pure GKI 改動面保持精簡與零漂移。

---

## 3. 關鍵記憶體生命週期風險（裸指標 vs `struct bbr3_sock_priv`）

為了在不改動 `struct inet_connection_sock` 的前提下將 152 B 的 `struct bbr3` 放進 104 B 的 `icsk_ca_priv`，`tcp_bbr3.c` 必須於 `bbr3_init()` 透過堆積動態配置 `struct bbr3`，將參考存放在 `inet_csk_ca(sk)`，並於 `bbr3_release()` 釋放。

許多公開的 BBRv3 GKI 移植做法會直接存入一個**裸指標（bare pointer）**：

```c
*(struct bbr3 **)inet_csk_ca(sk) = bbr;   /* UNSAFE bare pointer pattern */
```

### 為何裸指標在實際運作環境中容易出錯？

1. **`sk_clone_lock()` 造成的指標別名 / UAF / 雙重釋放（Double-Free）**：
   當處於監聽狀態的 TCP socket 接受連入連線時（`tcp_v4_syn_recv_sock()`／`inet_csk_clone_lock()`），核心會在 `tcp_ca_openreq_child()`／`tcp_init_congestion_control()` 執行之前，先把父 socket 的 `sock` 與 `inet_connection_sock`——包含 `icsk_ca_priv` 的原始位元組——直接淺複製（shallow copy）到新建立的子 socket。若 `icsk_ca_priv` 只存放缺乏擁有權檢查的裸指標：
   - 子 socket 會暫時繼承父 socket 的 `struct bbr3 *` 位址。
   - 只要子 socket 在尚未完成重新初始化前發生錯誤清理或進入 release 路徑，就會對父 socket 的記憶體執行 `kfree()`（導致雙重釋放或 Use-After-Free）。
2. **重複呼叫 `bbr3_init()` 造成的記憶體洩漏**：
   對同一個 `sk` 再次呼叫 `bbr3_init()`（例如透過 `setsockopt(TCP_CONGESTION)` 或 `tcp_disconnect()` 重新初始化）時，若無條件執行 `kmalloc()` 並覆寫舊指標，將會直接洩漏先前配置的 152 位元組記憶體。
3. **寫死 `GFP_ATOMIC` 導致原子記憶體耗盡**：
   在可睡眠的 `setsockopt()` 或一般建立連線情境也無條件使用 `kmalloc(..., GFP_ATOMIC)`，會耗損珍貴的緊急原子保留記憶體，在記憶體吃緊時提高 OOM 失敗機率。
4. **`bbr3_cwnd_event()` 缺少空指標／初始化檢查**：
   萬一在極端記憶體壓力下配置失敗回傳 `NULL`，如 `bbr3_cwnd_event()` 這類回呼函式（在 `CA_EVENT_TX_START` 時直接讀取 `bbr->idle_restart`）若未加上 `if (!bbr || !bbr->initialized) return;`，就會立刻觸發 kernel panic。

### `struct bbr3_sock_priv` 記憶體配置對照

採用來自 [`iliyian/k80-zorn-bbr`](https://github.com/iliyian/k80-zorn-bbr) 的 `bbr3_sock_priv` 模式（在 `icsk_ca_priv` 的 104 B 中使用 24 B）：

```
Bare Pointer (8 bytes) inside icsk_ca_priv[104]:
┌────────────────────┬──────────────────────────────────────────────────────┐
│ struct bbr3 *ptr   │ unused (96 B)                                        │
│ (no owner / magic) │                                                      │
└────────────────────┴──────────────────────────────────────────────────────┘
  -> Risk: cloned socket shares raw address; re-init leaks old kmalloc()

bbr3_sock_priv (24 bytes) inside icsk_ca_priv[104]:
┌────────────────────┬────────────────────┬────────────────────┬────────────┐
│ struct bbr3 *state │ struct sock *owner │ u64 magic          │ unused     │
│ (8 B)              │ (must == sk, 8 B)  │ 0x42425276334d4147 │ (80 B)     │
└────────────────────┴────────────────────┴────────────────────┴────────────┘
  -> Safe: cloned socket has owner != child_sk, so bbr3_get_priv() returns NULL
           and bbr3_release() never frees another socket's state.
```

---

## 4. KMI 安全實作逐步解析

以下所有位置皆直接對應 [`patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch)。

### 步驟 1：具標記的私有標頭與驗證存取器（`include/net/tcp.h`）

將 `struct bbr3`、`BBR3_PRIV_MAGIC`、`struct bbr3_sock_priv` 與共用的 `bbr3_get_priv()` 定義於 `#ifndef __GENKSYMS__` 區塊內，使 `net/ipv4/tcp_bbr3.c` 與 `net/ipv4/tcp_input.c` 共用同一套擁有權驗證邏輯，同時完全不影響任何 GKI 符號 CRC：

```c
#ifndef __GENKSYMS__
#define BBR3_PRIV_MAGIC 0x42425276334d4147ULL

struct bbr3_sock_priv {
	struct bbr3 *state;
	struct sock *owner;
	u64 magic;
};

static inline struct bbr3 *bbr3_get_priv(const struct sock *sk)
{
	const struct bbr3_sock_priv *p =
		(const struct bbr3_sock_priv *)inet_csk_ca(sk);

	if (p->magic == BBR3_PRIV_MAGIC && p->owner == sk)
		return p->state;
	return NULL;
}
#endif
```

當剛透過 `sk_clone_lock()` 複製出來的子 socket 繼承父監聽 socket 的 `icsk_ca_priv` 位元組時，由於 `p->owner` 指向父 socket（`p->owner != child_sk`），`bbr3_get_priv(child_sk)` 會立即回傳 `NULL`，直到 `bbr3_init(child_sk)` 真正為 `child_sk` 配置專屬狀態並綁定擁有權為止。

### 步驟 2：依執行情境配置、重用與安全釋放（`net/ipv4/tcp_bbr3.c`）

1. **`bbr3_init(struct sock *sk)`**：
   - 先呼叫 `bbr3_get_priv(sk)`。若**同一個** `sk` 已經擁有合法的 `state`，直接清零（`memset(bbr, 0, sizeof(*bbr))`）重用，避免重複配置導致洩漏。
   - 若無，則依執行情境選擇正確的 GFP 旗標：
     `gfp_t gfp = (in_atomic() || in_softirq()) ? GFP_ATOMIC : GFP_KERNEL;`
     並呼叫 `kzalloc(sizeof(*bbr), gfp)`。若配置失敗，除了以 `pr_warn_ratelimited()` 記錄警告外，在內建模式（`#ifndef MODULE`）下會直接安全退回 `&tcp_reno`（`inet_csk(sk)->icsk_ca_ops = &tcp_reno;`），讓該條連線維持正常的壅塞控制而不至於因 cwnd 凍結而無法傳輸。
   - 若成功則綁定 `p->state = bbr; p->owner = sk; p->magic = BBR3_PRIV_MAGIC;`。
2. **`bbr3_release(struct sock *sk)`**：
   - 先驗證 `p->magic == BBR3_PRIV_MAGIC && p->owner == sk`，確認無誤後才呼叫 `kfree(p->state)`，並將三個欄位全部清除（`state = NULL`、`owner = NULL`、`magic = 0`）。
3. **於 `bbr3_register()` 加入編譯期大小檢查**：
   - 強制執行 `BUILD_BUG_ON(sizeof(struct bbr3_sock_priv) > ICSK_CA_PRIV_SIZE);`（24 B <= 104 B）。
4. **為所有回呼函式加上 `NULL` 與 `initialized` 防呆檢查**：
   - 在全部 10 個註冊回呼與掉包掛鉤函式（`bbr3_cwnd_event()`、`bbr3_main()`、`bbr3_tso_segs()` -> `bbr_tso_segs_generic()`、`bbr3_skb_marked_lost()`、`bbr_run_loss_probe_recovery()`、`bbr3_undo_cwnd()`、`bbr3_ssthresh()`、`bbr3_get_info()` 與 `bbr3_set_state()`）開頭皆檢查 `if (!bbr || !bbr->initialized) return ...;`，作為縱深防禦（同時涵蓋模組化編譯情境），確保即便遭遇記憶體配置失敗也絕不觸發 kernel panic。

### 步驟 3：將 `struct tcp_congestion_ops` 凍結於 192 位元組

不將 `skb_marked_lost` 欄位加入 `struct tcp_congestion_ops`，而是將該回呼函式指標存放在 `struct bbr3` 內部，並透過 `tcp_bbr_cong_ops.flags` 的專用位元 `TCP_CONG_WANTS_SKB_LOST`（`0x8`，納入 `TCP_CONG_MASK`）精確宣告需要接收通知：

- 於 `bbr3_init()`：`bbr->skb_marked_lost = bbr3_skb_marked_lost;`
- 於 `tcp_bbr_cong_ops`：在 `.flags` 加入 `TCP_CONG_WANTS_SKB_LOST`
- 於 [`net/ipv4/tcp_input.c`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch)（`tcp_notify_skb_loss_event()`）：

```c
if (ca_ops && (ca_ops->flags & TCP_CONG_WANTS_SKB_LOST)) {
	bbr3 = bbr3_get_priv(sk);
	if (bbr3 && bbr3->skb_marked_lost)
		bbr3->skb_marked_lost(sk, skb);
}
```

同時驗證 `ca_ops->flags & TCP_CONG_WANTS_SKB_LOST` 並透過 `bbr3_get_priv(sk)` 取值，可保證：
- 其他壅塞控制演算法（`bbr` v1、`westwood`、`cubic`、`reno`，乃至任何名稱恰巧同字首的自訂演算法）完全不受影響，使 `CONFIG_TCP_CONG_BBR=y` 與 `CONFIG_TCP_CONG_BBR3=y` 能共存且零衝突。
- 即使 socket 剛切換演算法或初始化失敗，`bbr3_get_priv(sk)` 仍會先驗證 `magic` 與 `owner == sk`，不會發生誤取值。

### 步驟 4：善用 Android 在 `struct tcp_sock` 的官方 KABI 預留空間（`include/linux/tcp.h`）

原廠 `android14-6.1` 已在 `struct tcp_sock` 內提供一個 64 位元預留欄位 `ANDROID_KABI_RESERVE(1);`，直接使用 `ANDROID_KABI_USE` 替換即可：

```c
	ANDROID_KABI_USE(1, struct {
		u8 fast_ack_mode:2;
		u8 tlp_orig_data_app_limited:1;
		u8 pad_unused:5;
	});
```

`ANDROID_KABI_USE` 完整保留了 8 位元組對齊、`struct tcp_sock` 總大小（2368 B）與 KMI CRC，並原生提供 BBRv3 所需的 `fast_ack_mode` 與 `tlp_orig_data_app_limited` 欄位。

### 步驟 5：以 `#ifdef __GENKSYMS__` 疊加 `tcp_skb_cb::tx` 欄位配置（`include/net/tcp.h`）

`struct tcp_skb_cb::tx` 尾端原本是兩個 `u64` 時間戳記（共 16 位元組）。透過將原本的 `u64` 宣告置於 `#ifdef __GENKSYMS__` 之下，並在實際編譯分支以等長的 16 位元組匿名 union 映射四個 32 位元欄位（`u32 first_tx_mstamp`、`u32 in_flight:20` + `unused2:12`、`u32 delivered_mstamp`、`u32 lost`），可維持 `sizeof(struct tcp_skb_cb)` 完全相同且不變動 `genksyms` CRC。同時請確認對應的差值計算函式（`net/ipv4/tcp_rate.c` 的 `tcp_stamp32_us_delta()`）使用相符的 32 位元微秒時間戳記。

### 步驟 6：Kleaf `defconfig`、`fq` 步調排程與受保護匯出符號

1. **Kconfig / `arch/arm64/configs/gki_defconfig`**（[`patches/0003-...`](patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch)）：
   - 啟用 `CONFIG_TCP_CONG_ADVANCED=y`、`CONFIG_TCP_CONG_BBR3=y`、`CONFIG_DEFAULT_BBR3=y`（也可同時啟用 `CONFIG_TCP_CONG_BBR=y`、`CONFIG_TCP_CONG_WESTWOOD=y`）。
   - 啟用 **`CONFIG_NET_SCH_DEFAULT=y` 與 `CONFIG_DEFAULT_FQ=y`**（`net.core.default_qdisc = fq`）。BBR/BBRv3 的封包步調極度仰賴 `fq` 以達到最佳整形與低佇列延遲效果。
   - 務必保持 `gki_defconfig` 符號順序與 `savedefconfig` 標準順序完全一致，確保 Kleaf 的 `check_defconfig`（`//common:kernel_aarch64_config`）以零差異通過。
2. **停用受保護匯出符號強制檢查**（[`patches/0004-...`](patches/0004-gki-disable-protected-exports-enforcement.patch)）：
   - 在 Pure GKI 純 `boot` 建置中，裝置上仍保留 Google 原廠已簽章的 `system_dlkm` 模組；因此需移除 `BUILD.bazel`、`kernel/module/Makefile` 與 `scripts/gen_gki_modules_headers.sh` 中的 `protected_exports_list` 限制，使 `vmlinux` 內的 `gki_protected_exports_symbols` 大小為 `0`，避免原廠模組匯出符號時被誤判為 `-EACCES` 拒絕。

---

## 5. 關鍵避雷整理

| # | 常見陷阱 | 症狀／後果 | 解法 |
|---|---|---|---|
| 1 | 追蹤尚未認證的 AOSP 月分支（例如剛切出的 `2026-12` 在尚未認證 `_r1` 前） | 即使關閉 BBRv3，裝置仍可能因上游 Android 14 GKI 基礎尚未穩定而隨機凍結與 watchdog 重啟 | 只追蹤已打上 `refs/tags/android14-6.1-YYYY-MM_r*` 的 Google 認證分支（即 [`scripts/check-upstream.sh`](scripts/check-upstream.sh) 的實作方式）。 |
| 2 | 在 `inet_csk_ca(sk)` 直接存放裸指標 `struct bbr3 *` | 被動連線 `sk_clone_lock()` 複製原始指標位元組；重複 `init()` 造成記憶體洩漏；可能觸發 UAF 或雙重釋放 | 使用 `struct bbr3_sock_priv`（`state`、`owner == sk`、`magic`）封裝狀態並一律經由 `bbr3_get_priv()` 存取。 |
| 3 | 回呼函式遺漏 `if (!bbr \|\| !bbr->initialized)`（特別是 `bbr3_cwnd_event()`） | 記憶體壓力導致配置失敗時，直接因空指標解參考發生 kernel panic | 全面防護每一個 `tcp_congestion_ops` 回呼函式與 `bbr3_skb_marked_lost()`。 |
| 4 | 未經 `ANDROID_KABI_USE` 或 `#ifndef __GENKSYMS__` 即改動 KMI 結構 | `Module.symvers` 的 CRC 偏離 `abi_gki_aarch64.stg`／`abi_gki_aarch64_pixel`，導致開機時原廠 `vendor_dlkm`／`system_dlkm` 載入失敗 | 凍結所有 KMI 匯出結構的大小與雜湊，刷機前務必確認 missing 與 mismatch 皆為 **0**。 |
| 5 | `gki_defconfig` 選項順序未依規範排列 | 即使 Kconfig 選項本身合法，Kleaf `check_defconfig` 仍會判失敗 | 嚴格對齊 `savedefconfig` 輸出順序（可透過 `tools/bazel build //common:kernel_aarch64_config` 快速測試）。 |
| 6 | 啟用 BBRv3 卻保留 `default_qdisc = pfifo_fast` | 缺乏精準 pacing 導致突發傳送、較高的尾端延遲與封包重傳 | 設定 `CONFIG_NET_SCH_DEFAULT=y` 與 `CONFIG_DEFAULT_FQ=y`。 |

---

## 6. 驗證檢查清單

在編譯期 ABI 關卡與實機執行期檢查兩者皆通過前，切勿直接信任 Pure GKI BBRv3 建置產物。

### A. 編譯期自動化檢查（由 [`scripts/verify-kernel.py`](scripts/verify-kernel.py) 執行）

1. **`.config` 檢查**：
   - `CONFIG_TCP_CONG_BBR3=y`、`CONFIG_DEFAULT_BBR3=y`、`CONFIG_DEFAULT_TCP_CONG="bbr3"`
   - `CONFIG_NET_SCH_FQ=y`、`CONFIG_NET_SCH_DEFAULT=y`、`CONFIG_DEFAULT_FQ=y`、`CONFIG_DEFAULT_NET_SCH="fq"`
   - `CONFIG_MODVERSIONS=y`、`CONFIG_MODULE_SIG=y`、`CONFIG_MODULE_SIG_PROTECT=y`
2. **版本字串**：`kernel.release` 不得包含 `-dirty` 後綴。
3. **`vmlinux` ELF 符號**：
   - 必須存在 `bbr3_release` 符號（確認 BBRv3 已完整編譯並連結）。
   - `gki_protected_exports_symbols` 符號大小必須為 `0`。
4. **KMI CRC 比對（`Module.symvers` 對照原廠 `.stg` 與 Pixel 符號清單）**：
   - `GKI STG=8894 (missing=0, mismatch=0)`
   - `Pixel=2943 (missing=0, mismatch=0)`

### B. 實機執行期驗證（`adb shell`／終端機）

```sh
cat /proc/version
cat /proc/sys/net/core/default_qdisc                         # 預期：fq
cat /proc/sys/net/ipv4/tcp_available_congestion_control     # 包含 reno bbr3 bbr westwood cubic
cat /proc/sys/net/ipv4/tcp_congestion_control               # 預期：bbr3
dmesg | grep -i -E "module|vermagic|disagree|EACCES|bbr3"   # 不應有任何 ABI 或模組載入錯誤
```

若要完整驗證 socket 生命週期穩定性（特別是被動連線複製、TLS 握手與熱點橋接），請於 Wi-Fi 與行動網路下進行持續傳輸與多連線瀏覽器／SSH／熱點並行壓力測試，並確認執行期可乾淨切換演算法而不發生洩漏或當機：

```sh
su -c 'sysctl -w net.ipv4.tcp_congestion_control=cubic'
su -c 'sysctl -w net.ipv4.tcp_congestion_control=bbr3'
```

---

## 7. 移植至其他核心的指南

- **其他 Pure GKI `android14-6.1` 裝置（或微調位移後用於 `android15-6.6`）**：
  可直接沿用 [`patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch)，並將 `Module.symvers` 與目標核心的 `abi_gki_aarch64*.stg` 及廠商符號清單比對，確認 CRC mismatch 為 0 即可。
- **完整原始碼／非 GKI 自訂核心（核心與所有廠商模組一起重編）**：
  你有兩種選擇：
  1. **方案 A（零額外修改）**：原封不動套用 [`patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch)——即使日後模組不同步編譯也不會引發 ABI 變動。
  2. **方案 B（零堆積間接指標）**：既然所有 `.ko` 都會跟著 `vmlinux` 重新編譯，你**不需要** `bbr3_sock_priv`、`kzalloc`、`ANDROID_KABI_USE` 或 `#ifndef __GENKSYMS__`。可直接放大 `icsk_ca_priv`（`u64 icsk_ca_priv[sizeof(struct bbr3) / sizeof(u64)]` 或 `[160 / sizeof(u64)]`）、將 `skb_marked_lost` 直接加入 `struct tcp_congestion_ops`，並如同上游 mainline／Google BBR 一樣把 `struct bbr3` 直接內嵌在 `icsk_ca_priv` 中。
- **無法取得 `boot` 原始碼的封閉廠商核心**：
  由於 BBRv3 需要修改 `tcp_input.c`、`tcp_output.c` 與 `tcp_rate.c` 等核心 TCP 掛鉤，無法僅靠樹外 `.ko` 載入。此情境下請參考 [`iliyian/k80-zorn-bbr`](https://github.com/iliyian/k80-zorn-bbr)，依照裝置確切的 ACK BTF 版面與 AOSP Clang 版本編譯並載入 `tcp_bbr.ko`（BBRv1）。

---

## 8. 參考資料與致謝

- **實作修補檔**：[`patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch)
- **自動化 ABI 與產物驗證腳本**：[`scripts/verify-kernel.py`](scripts/verify-kernel.py)
- **Google BBR（上游 BBRv3）**：[github.com/google/bbr](https://github.com/google/bbr)
- **`iliyian/k80-zorn-bbr`（`bbr_sock_priv` 生命週期防護設計與技術啟發）**：[github.com/iliyian/k80-zorn-bbr](https://github.com/iliyian/k80-zorn-bbr)
- **Android Open Source Project（ACK `android14-6.1` 與 Kleaf）**：[android.googlesource.com/kernel/common](https://android.googlesource.com/kernel/common)
