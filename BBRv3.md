# Implementing KMI-Safe TCP BBRv3 on Pure GKI (`android14-6.1`)

English | [繁體中文](BBRv3_ZHT.md)

An architectural and implementation guide to running upstream Google TCP BBRv3 cleanly inside a **Pure GKI `boot`-only** Android 14 Linux 6.1 kernel—preserving **zero KMI ABI CRC drift** across stock Google and vendor modules (`system_dlkm`, `vendor_dlkm`, `vendor_boot`, `init_boot`) while preventing pointer-aliasing and double-free bugs on `icsk_ca_priv`.

---

## 1. Overview & Comparison of Approaches

On modern Android GKI devices (e.g., Pixel 8 `zuma` and Pixel 9 `zumapro`), modifying only the generic `boot` partition is the **strictest** environment for landing TCP stack features like BBRv3:

- Every out-of-tree kernel module in stock `vendor_dlkm` and `system_dlkm` stays untouched and remains **CRC-locked** via `CONFIG_MODVERSIONS=y` and Google's ABI lists (`abi_gki_aarch64.stg`, `abi_gki_aarch64_pixel`).
- A single byte mismatch in an exported struct layout or enum hash can break module loading at early boot or cause subtle memory corruption across the kernel–module boundary.

By contrast, kernels where you control more partitions or more build artifacts have progressively fewer constraints:

| Approach | Scope Modified | KMI CRC Constraints | Can Run BBRv3? | Why / Trade-offs |
|---|---|---|---|---|
| **Pure GKI `boot`-only** (this guide / LazyPixelKernel) | Generic `Image` inside `boot` only | **Strictest** — 0 CRC drift on all GKI + vendor symbols | **Yes** | Hardest to engineer, but universal across stock `init_boot`, `vendor_dlkm`, `system_dlkm`, and custom recoveries (`vendor_boot`) without vendor source. |
| **Full-Source / Non-GKI Custom Kernel** (kernel + vendor modules built together) | `Image` + all `vendor_dlkm` / `system_dlkm` modules | **Relaxed** — modules are compiled against your headers | **Yes (Easier)** | You can either apply this exact KMI-safe patch directly, OR expand `ICSK_CA_PRIV_SIZE` and extend `tcp_congestion_ops` / `tcp_sock` inline without heap indirection or `__GENKSYMS__` guards. |
| **Out-of-Tree LKM (`tcp_bbr.ko` via `ksud insmod`)** (e.g., `iliyian/k80-zorn-bbr`) | No `boot` modification; runtime `.ko` load | Must match running kernel's BTF / struct offsets & CFI | **No (BBRv1 only)** | Ideal for BBRv1 on closed-source vendor kernels, because `tcp_bbr.c` fits inside `icsk_ca_priv` (104 B) and uses only existing hooks. BBRv3 requires core changes in `tcp_input.c`, `tcp_output.c`, and `tcp_rate.c`, so it cannot live solely in an out-of-tree module. |

**Bottom line:** If a BBRv3 implementation passes Pure GKI (`android14-6.1`) with zero KMI CRC drift, porting it to any full-source or non-GKI kernel is strictly easier.

---

## 2. Why Naive Upstream BBRv3 Breaks Pure GKI (The 5 KMI Blockers)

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

Upstream Linux `google/bbr` v3 modifies five ABI-sensitive areas that immediately fail Pure GKI KMI verification if applied naively:

| # | Kernel Object | Stock `android14-6.1` GKI | Upstream BBRv3 Needs | Why Naive Patch Breaks Pure GKI |
|---|---|---|---|---|
| 1 | `struct bbr3` vs `icsk_ca_priv` | `struct inet_connection_sock` = **1536 B**<br>`ICSK_CA_PRIV_SIZE` = **104 B** | `sizeof(struct bbr3)` = **152 B** | Exceeds `ICSK_CA_PRIV_SIZE` by **48 bytes** (`BUILD_BUG_ON` failure). Growing `icsk_ca_priv` alters `inet_connection_sock` size and every downstream field offset, breaking KMI CRCs. |
| 2 | `struct tcp_congestion_ops` | Frozen at **192 B** | New callback `void (*skb_marked_lost)(...)` | Appending a function pointer grows `tcp_congestion_ops` to 200 B and changes its `genksyms` / STG CRC across networking symbols. |
| 3 | `struct tcp_sock` | Frozen at **2368 B** | `u8 fast_ack_mode:2;`<br>`u8 tlp_orig_data_app_limited:1;` | Appending fields directly changes `tcp_sock` size and CRC. |
| 4 | `struct tcp_skb_cb` (`skb->cb[48]`) | Fixed 48-byte `sk_buff::cb` control buffer (`tx.first_tx_mstamp` + `tx.delivered_mstamp` are two `u64`s = 16 B) | 32-bit timestamps + `u32 in_flight:20` + `u32 lost` | Directly changing `u64` fields to `u32` alters `struct tcp_skb_cb` symbol types exposed to `genksyms` if headers are parsed by exported helpers. |
| 5 | `struct rate_sample` / `struct tcp_bbr_info` / `enum tcp_ca_event` | `rate_sample` = **72 B**<br>`union tcp_cc_info` = **20 B**<br>`enum tcp_ca_event` = 6 enumerators | Extra BBRv3 rate fields, 7 extra `tcp_bbr_info` stats fields, `CA_EVENT_TLP_RECOVERY` | Directly modifying these definitions changes `genksyms` CRCs for exported TCP symbols (`tcp_rack_*`, congestion helpers, etc.). |

### Why `#ifndef __GENKSYMS__` + Appending Works Safely Here

In `patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`, `#ifndef __GENKSYMS__` hides newly appended struct fields or helpers only from the `genksyms` CRC parser—which only establishes that the symbol hash matches. **Hiding a layout change from `genksyms` is only runtime-safe when external modules never allocate, copy, or index past the stock prefix of that struct.**

Each guarded addition in our BBRv3 patch obeys that rule:

1. **`struct bbr3` & `struct bbr3_sock_priv`**: Only accessed by built-in `net/ipv4/tcp_bbr3.c` and `net/ipv4/tcp_input.c`. Never touched by vendor modules.
2. **`struct rate_sample`**: Stack-allocated and consumed solely inside built-in core TCP (`tcp_input.c`, `tcp_rate.c`, congestion control modules built into `vmlinux`). Note that external `.ko` congestion modules do not receive extra fields past offset 72 unless compiled against our headers, and stock `vendor_dlkm` / `system_dlkm` do not allocate or register `struct rate_sample` extensions.
3. **`struct tcp_bbr_info` (`union tcp_cc_info`)**: Populated via `tcp_congestion_ops->get_info()` (`net/ipv4/tcp_diag.c` / `ss`), where `tcp_bbr3.c` writes the extended fields only when `bbr3` itself is active inside built-in `tcp_diag`. (Avoid expanding it blindly if out-of-tree modules pass fixed 20-byte `union tcp_cc_info` buffers on the stack without querying `INET_DIAG_BBRINFO` for `bbr3`—on GKI Pixel targets, `tcp_diag` and `bbr3` are both built-in).
4. **`enum tcp_ca_event`**: `CA_EVENT_TLP_RECOVERY` is appended after all existing enumerators, leaving `0..CA_EVENT_ECN_IS_CE` numeric values unchanged.

> [!NOTE]
> **Intentional omission of PLB (`tcp_plb.c`)**: Upstream `google/bbr` v3 bundles Protective Load Balancing (IPv6 Flow Label rehashing for datacenter ECMP/WCMP switches, plus extra sysctls and per-netns context structs). That adds netns/sysctl plumbing without benefit on Pixel mobile Wi-Fi/5G links, so omitting `tcp_plb.c` keeps the Pure GKI surface minimal and zero-drift.

---

## 3. The Critical Memory Lifecycle Hazard (Bare Pointer vs `struct bbr3_sock_priv`)

To fit `struct bbr3` (152 B) behind `icsk_ca_priv` (104 B) without changing `struct inet_connection_sock`, `tcp_bbr3.c` must heap-allocate `struct bbr3` in `bbr3_init()`, store a reference in `inet_csk_ca(sk)`, and free it in `bbr3_release()`.

Many public BBRv3 GKI backports store a **bare pointer**:

```c
*(struct bbr3 **)inet_csk_ca(sk) = bbr;   /* UNSAFE bare pointer pattern */
```

### Why Bare Pointers Fail in Production

1. **`sk_clone_lock()` Pointer Aliasing / UAF / Double-Free**:
   When a listening TCP socket accepts an incoming connection (`tcp_v4_syn_recv_sock()` / `inet_csk_clone_lock()`), the kernel shallow-copies the parent `sock` + `inet_connection_sock`—including the raw bytes of `icsk_ca_priv`—into the newly cloned child socket before `tcp_ca_openreq_child()` / `tcp_init_congestion_control()` runs. If `icsk_ca_priv` holds only a bare pointer without an ownership check:
   - Child sockets temporarily inherit the parent's `struct bbr3 *` address.
   - Any error teardown or release path before full child re-initialization can trigger `kfree()` on the parent's allocation (double-free / Use-After-Free).
2. **Leak on Repeated `bbr3_init()`**:
   Calling `bbr3_init()` again on the same `sk` (e.g., via `setsockopt(TCP_CONGESTION)` or `tcp_disconnect()` re-init) unconditionally executes `kmalloc()` and overwrites the old pointer, leaking the previous 152-byte allocation.
3. **Hardcoded `GFP_ATOMIC` Exhaustion**:
   Unconditional `kmalloc(..., GFP_ATOMIC)` consumes precious emergency atomic memory reserves even during `setsockopt()` or socket setup where sleeping (`GFP_KERNEL`) is allowed, making OOM failures under memory pressure more likely.
4. **Missing NULL / Initialization Guard in `bbr3_cwnd_event()`**:
   If allocation ever returns `NULL` under severe memory pressure, callbacks like `bbr3_cwnd_event()` (which dereferences `bbr->idle_restart` on `CA_EVENT_TX_START`) will immediately kernel panic if they omit `if (!bbr || !bbr->initialized) return;`.

### `struct bbr3_sock_priv` Memory Layout Comparison

By using the `bbr3_sock_priv` pattern from [`iliyian/k80-zorn-bbr`](https://github.com/iliyian/k80-zorn-bbr) (24 bytes out of 104 available bytes in `icsk_ca_priv`):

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

## 4. Step-by-Step KMI-Safe Implementation Walkthrough

All references below map directly to [`patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch).

### Step 1: Tagged Private Header & Validated Accessor (`include/net/tcp.h`)

Define `struct bbr3`, `BBR3_PRIV_MAGIC`, `struct bbr3_sock_priv`, and shared `bbr3_get_priv()` inside `#ifndef __GENKSYMS__` so both `net/ipv4/tcp_bbr3.c` and `net/ipv4/tcp_input.c` share identical ownership validation without affecting any GKI symbol CRC:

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

On a freshly cloned socket whose `icsk_ca_priv` was copied from a listening parent, `p->owner` points to the parent socket (`p->owner != child_sk`), so `bbr3_get_priv(child_sk)` immediately returns `NULL` until `bbr3_init(child_sk)` allocates dedicated state owned by `child_sk`.

### Step 2: Context-Aware Allocation, Reuse, and Safe Release (`net/ipv4/tcp_bbr3.c`)

1. **`bbr3_init(struct sock *sk)`**:
   - Check `bbr3_get_priv(sk)` first. If the **same** `sk` already owns a valid `state`, zero-reset (`memset(bbr, 0, sizeof(*bbr))`) and reuse it instead of leaking memory.
   - Otherwise allocate with context-appropriate GFP flags:
     `gfp_t gfp = (in_atomic() || in_softirq()) ? GFP_ATOMIC : GFP_KERNEL;`
     followed by `kzalloc(sizeof(*bbr), gfp)`. If allocation fails, log via `pr_warn_ratelimited()` and, for built-in builds (`#ifndef MODULE`), fall back to `&tcp_reno` (`inet_csk(sk)->icsk_ca_ops = &tcp_reno;`) so the connection retains working congestion control instead of freezing its cwnd.
   - Otherwise bind `p->state = bbr; p->owner = sk; p->magic = BBR3_PRIV_MAGIC;`.
2. **`bbr3_release(struct sock *sk)`**:
   - Verify `p->magic == BBR3_PRIV_MAGIC && p->owner == sk` before calling `kfree(p->state)`, then clear all three fields (`state = NULL`, `owner = NULL`, `magic = 0`).
3. **Compile-time size guard in `bbr3_register()`**:
   - Enforce `BUILD_BUG_ON(sizeof(struct bbr3_sock_priv) > ICSK_CA_PRIV_SIZE);` (24 B <= 104 B).
4. **Defensive NULL + `initialized` guards across all callbacks**:
   - Guard all 10 callbacks and loss hooks (`bbr3_cwnd_event()`, `bbr3_main()`, `bbr3_tso_segs()` -> `bbr_tso_segs_generic()`, `bbr3_skb_marked_lost()`, `bbr_run_loss_probe_recovery()`, `bbr3_undo_cwnd()`, `bbr3_ssthresh()`, `bbr3_get_info()`, and `bbr3_set_state()`) with `if (!bbr || !bbr->initialized) return ...;` as defense-in-depth (and for modular builds) so an allocation failure can never panic the kernel.

### Step 3: Keep `struct tcp_congestion_ops` Frozen at 192 Bytes

Instead of adding `skb_marked_lost` to `struct tcp_congestion_ops`, store the callback inside `struct bbr3` and advertise an opt-in bit (`TCP_CONG_WANTS_SKB_LOST = 0x8`, included in `TCP_CONG_MASK`) in `tcp_bbr_cong_ops.flags`:

- In `bbr3_init()`: `bbr->skb_marked_lost = bbr3_skb_marked_lost;`
- In `tcp_bbr_cong_ops`: include `TCP_CONG_WANTS_SKB_LOST` in `.flags`
- In [`net/ipv4/tcp_input.c`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch) (`tcp_notify_skb_loss_event()`):

```c
if (ca_ops && (ca_ops->flags & TCP_CONG_WANTS_SKB_LOST)) {
	bbr3 = bbr3_get_priv(sk);
	if (bbr3 && bbr3->skb_marked_lost)
		bbr3->skb_marked_lost(sk, skb);
}
```

Checking `ca_ops->flags & TCP_CONG_WANTS_SKB_LOST` AND routing through `bbr3_get_priv(sk)` guarantees:
- Other algorithms (`bbr` v1, `westwood`, `cubic`, `reno`) are never touched — even any custom algorithm whose name happens to share a prefix — allowing `CONFIG_TCP_CONG_BBR=y` and `CONFIG_TCP_CONG_BBR3=y` to coexist with zero symbol or runtime conflicts.
- Even if a socket switches algorithms or fails init, `bbr3_get_priv(sk)` validates `magic` and `owner == sk` before dereferencing anything.

### Step 4: Use Android's Official KABI Reserve in `struct tcp_sock` (`include/linux/tcp.h`)

Stock `android14-6.1` already provides `ANDROID_KABI_RESERVE(1);` (a 64-bit placeholder) inside `struct tcp_sock`. Replace it cleanly with `ANDROID_KABI_USE`:

```c
	ANDROID_KABI_USE(1, struct {
		u8 fast_ack_mode:2;
		u8 tlp_orig_data_app_limited:1;
		u8 pad_unused:5;
	});
```

`ANDROID_KABI_USE` preserves the exact 8-byte alignment, total `struct tcp_sock` size (2368 B), and KMI CRC while exposing BBRv3's `fast_ack_mode` and `tlp_orig_data_app_limited` fields natively.

### Step 5: Overlay `tcp_skb_cb::tx` Under `#ifdef __GENKSYMS__` (`include/net/tcp.h`)

`struct tcp_skb_cb::tx` originally ends with two `u64` timestamps (16 bytes total). By placing the original `u64` declarations under `#ifdef __GENKSYMS__` and mapping four 32-bit slots (`u32 first_tx_mstamp`, `u32 in_flight:20` + `unused2:12`, `u32 delivered_mstamp`, `u32 lost`) into an equal-sized 16-byte anonymous union for actual compilation, `sizeof(struct tcp_skb_cb)` remains identical and `genksyms` CRCs stay untouched. Make sure corresponding delta helpers (`tcp_stamp32_us_delta()` in `net/ipv4/tcp_rate.c`) match the 32-bit microsecond timestamps.

### Step 6: Kleaf `defconfig`, `fq` Pacing, and Protected Exports

1. **Kconfig / `arch/arm64/configs/gki_defconfig`** ([`patches/0003-...`](patches/0003-arm64-gki_defconfig-enable-TTL-HL-BBRv3-default-CAKE.patch)):
   - Enable `CONFIG_TCP_CONG_ADVANCED=y`, `CONFIG_TCP_CONG_BBR3=y`, `CONFIG_DEFAULT_BBR3=y` (optionally also `CONFIG_TCP_CONG_BBR=y`, `CONFIG_TCP_CONG_WESTWOOD=y`).
   - Enable **`CONFIG_NET_SCH_DEFAULT=y` and `CONFIG_DEFAULT_FQ=y`** (`net.core.default_qdisc = fq`). BBR/BBRv3 pacing relies on `fq` for optimal shaping and low queueing delay.
   - Keep `gki_defconfig` lines in canonical `savedefconfig` order so Kleaf's `check_defconfig` (`//common:kernel_aarch64_config`) passes with zero diff.
2. **Protected exports enforcement** ([`patches/0004-...`](patches/0004-gki-disable-protected-exports-enforcement.patch)):
   - In Pure GKI `boot`-only builds where stock Google-signed `system_dlkm` modules remain on the device, remove the `protected_exports_list` enforcement in `BUILD.bazel`, `kernel/module/Makefile`, and `scripts/gen_gki_modules_headers.sh` so `gki_protected_exports_symbols` has size `0` in `vmlinux` and stock modules are not rejected with `-EACCES`.

---

## 5. Key Pitfalls

| # | Pitfall | Symptom / Consequence | Solution |
|---|---|---|---|
| 1 | Tracking uncertified AOSP monthly branches (e.g., freshly cut `2026-12` before Google certifies `_r1`) | Device freezes and watchdog-reboots unpredictably—even with BBRv3 disabled—due to unfinished upstream Android 14 GKI base | Track only Google-certified branches that have `refs/tags/android14-6.1-YYYY-MM_r*` releases (as implemented in [`scripts/check-upstream.sh`](scripts/check-upstream.sh)). |
| 2 | Storing a bare `struct bbr3 *` in `inet_csk_ca(sk)` | Passive-open `sk_clone_lock()` copies raw pointer bytes; repeated `init()` leaks memory; potential UAF or double-free | Wrap state inside `struct bbr3_sock_priv` (`state`, `owner == sk`, `magic`) and always access via `bbr3_get_priv()`. |
| 3 | Omitting `if (!bbr \|\| !bbr->initialized)` in callbacks (especially `bbr3_cwnd_event()`) | Immediate NULL-pointer dereference kernel panic if allocation fails under memory pressure | Guard every `tcp_congestion_ops` callback and `bbr3_skb_marked_lost()`. |
| 4 | Editing KMI structs without `ANDROID_KABI_USE` or `#ifndef __GENKSYMS__` | `Module.symvers` CRCs drift from `abi_gki_aarch64.stg` / `abi_gki_aarch64_pixel`; stock `vendor_dlkm` / `system_dlkm` fail to load at boot | Freeze all KMI-exported struct sizes/hashes and verify **0** missing/mismatched symbols before flashing. |
| 5 | Out-of-order lines in `gki_defconfig` | Kleaf `check_defconfig` fails the build even though options are valid Kconfig | Match exact `savedefconfig` symbol order (test rapidly via `tools/bazel build //common:kernel_aarch64_config`). |
| 6 | Enabling BBRv3 while leaving `default_qdisc = pfifo_fast` | Suboptimal burstiness and higher tail latency/retransmits | Set `CONFIG_NET_SCH_DEFAULT=y` and `CONFIG_DEFAULT_FQ=y`. |

---

## 6. Verification Checklist

Never trust a Pure GKI BBRv3 build until both **build-time ABI gates** and **on-device runtime checks** pass.

### A. Build-Time Checks (Automated by [`scripts/verify-kernel.py`](scripts/verify-kernel.py))

1. **`.config` checks**:
   - `CONFIG_TCP_CONG_BBR3=y`, `CONFIG_DEFAULT_BBR3=y`, `CONFIG_DEFAULT_TCP_CONG="bbr3"`
   - `CONFIG_NET_SCH_FQ=y`, `CONFIG_NET_SCH_DEFAULT=y`, `CONFIG_DEFAULT_FQ=y`, `CONFIG_DEFAULT_NET_SCH="fq"`
   - `CONFIG_MODVERSIONS=y`, `CONFIG_MODULE_SIG=y`, `CONFIG_MODULE_SIG_PROTECT=y`
2. **Release string**: `kernel.release` contains no `-dirty` suffix.
3. **`vmlinux` ELF symbols**:
   - `bbr3_release` symbol present (ensuring BBRv3 compiled and linked cleanly).
   - `gki_protected_exports_symbols` size == `0`.
4. **KMI CRC comparison (`Module.symvers` vs stock `.stg` + Pixel symbol list)**:
   - `GKI STG=8894 (missing=0, mismatch=0)`
   - `Pixel=2943 (missing=0, mismatch=0)`

### B. On-Device Runtime Verification (`adb shell` / Terminal)

```sh
cat /proc/version
cat /proc/sys/net/core/default_qdisc                         # expected: fq
cat /proc/sys/net/ipv4/tcp_available_congestion_control     # contains reno bbr3 bbr westwood cubic
cat /proc/sys/net/ipv4/tcp_congestion_control               # expected: bbr3
dmesg | grep -i -E "module|vermagic|disagree|EACCES|bbr3"   # no ABI/module load errors
```

To verify socket lifecycle stability (especially passive-open clones, TLS handshakes, and hotspot bridging), run sustained Wi-Fi + cellular transfers and concurrent browser/SSH/hotspot sessions, and confirm you can switch cleanly between algorithms at runtime without leaks or panics:

```sh
su -c 'sysctl -w net.ipv4.tcp_congestion_control=cubic'
su -c 'sysctl -w net.ipv4.tcp_congestion_control=bbr3'
```

---

## 7. Porting to Other Kernels

- **Other Pure GKI `android14-6.1` Devices (or `android15-6.6` with minor offset tweaks)**:
  Reuse [`patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch) directly, check `Module.symvers` against the target kernel's `abi_gki_aarch64*.stg` and vendor symbol lists, and verify 0 CRC mismatches.
- **Full-Source / Non-GKI Custom Kernels (Building Kernel + All Vendor Modules Together)**:
  You have two choices:
  1. **Option A (Zero effort)**: Apply [`patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch) as-is—it avoids ABI churn even if you build modules out of sync later.
  2. **Option B (Zero heap indirection)**: Since you recompile every `.ko` alongside `vmlinux`, you do **not** need `bbr3_sock_priv`, `kzalloc`, `ANDROID_KABI_USE`, or `#ifndef __GENKSYMS__`. You can simply enlarge `icsk_ca_priv` (`u64 icsk_ca_priv[sizeof(struct bbr3) / sizeof(u64)]` or `[160 / sizeof(u64)]`), add `skb_marked_lost` directly to `struct tcp_congestion_ops`, and embed `struct bbr3` inline in `icsk_ca_priv` just like upstream mainline/Google BBR.
- **Closed-Source Vendor Kernels Without Boot Source**:
  BBRv3 requires core TCP hooks (`tcp_input.c`, `tcp_output.c`, `tcp_rate.c`), so it cannot be loaded purely as an out-of-tree `.ko`. In that scenario, follow [`iliyian/k80-zorn-bbr`](https://github.com/iliyian/k80-zorn-bbr) to build and load `tcp_bbr.ko` (BBRv1) matched to the device's exact ACK BTF layout and AOSP Clang version.

---

## 8. References & Acknowledgements

- **Implementation Patch**: [`patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch`](patches/0001-net-tcp-add-KMI-safe-BBRv3-with-bbr3_sock_priv.patch)
- **Automated ABI & Artifact Verifier**: [`scripts/verify-kernel.py`](scripts/verify-kernel.py)
- **Google BBR (Upstream BBRv3)**: [github.com/google/bbr](https://github.com/google/bbr)
- **`iliyian/k80-zorn-bbr` (`bbr_sock_priv` lifecycle safety & educational inspiration)**: [github.com/iliyian/k80-zorn-bbr](https://github.com/iliyian/k80-zorn-bbr)
- **Android Open Source Project (ACK `android14-6.1` & Kleaf)**: [android.googlesource.com/kernel/common](https://android.googlesource.com/kernel/common)
