#!/usr/bin/env python3
"""Verify LazyPixelKernel build outputs (.config, release, KMI CRCs, protected exports, and AK3 ZIP)."""

import argparse
import glob
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile


REQUIRED_CONFIG_LINES = [
    "CONFIG_NET_SCH_FQ=y",
    "CONFIG_NET_SCH_CAKE=y",
    "CONFIG_NET_SCH_DEFAULT=y",
    "CONFIG_DEFAULT_FQ=y",
    'CONFIG_DEFAULT_NET_SCH="fq"',
    "CONFIG_TCP_CONG_CUBIC=y",
    "CONFIG_TCP_CONG_WESTWOOD=y",
    "CONFIG_TCP_CONG_BBR=y",
    "CONFIG_TCP_CONG_BBR3=y",
    "CONFIG_DEFAULT_BBR3=y",
    "# CONFIG_DEFAULT_CUBIC is not set",
    'CONFIG_DEFAULT_TCP_CONG="bbr3"',
    "CONFIG_IP_NF_TARGET_TTL=y",
    "CONFIG_IP6_NF_MATCH_HL=y",
    "CONFIG_IP6_NF_TARGET_HL=y",
    "CONFIG_NETFILTER_XT_TARGET_HL=y",
    "CONFIG_NETFILTER_XT_MATCH_HL=y",
    "CONFIG_NTFS3_FS=y",
    "CONFIG_NTFS3_LZX_XPRESS=y",
    "CONFIG_CIFS=y",
    "CONFIG_WQ_POWER_EFFICIENT_DEFAULT=y",
    "CONFIG_KFENCE_DEFERRABLE=y",
    "CONFIG_KPROBES=y",
    "CONFIG_MODVERSIONS=y",
    "CONFIG_MODULE_SIG=y",
    "CONFIG_MODULE_SIG_PROTECT=y",
]

BANNED_CONFIG_PATTERNS = [
    re.compile(r"KERNELSU", re.IGNORECASE),
    re.compile(r"SUSFS", re.IGNORECASE),
    re.compile(r"SCHED_BORE", re.IGNORECASE),
    re.compile(r"(?:^|_)KSU(?:_|=|\b)"),
]

EXPECTED_DEVICES = [
    "panther",
    "cheetah",
    "lynx",
    "gs201",
    "husky",
    "shiba",
    "akita",
    "zuma",
    "komodo",
    "caiman",
    "tokay",
    "comet",
    "tegu",
    "zumapro",
]


def fail(msg: str) -> None:
    print(f"FAIL: {msg}", file=sys.stderr)
    raise SystemExit(1)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_config(kernel_tree: str) -> None:
    cfg_path = os.path.join(kernel_tree, "bazel-bin/common/kernel_aarch64_config/out_dir/.config")
    if not os.path.isfile(cfg_path):
        fail(f"Missing generated .config at {cfg_path}")

    with open(cfg_path, "r", encoding="utf-8") as f:
        lines = [ln.rstrip("\n") for ln in f]
    line_set = set(lines)

    missing = [req for req in REQUIRED_CONFIG_LINES if req not in line_set]
    if missing:
        fail(f"Missing required .config options: {missing}")

    banned_hits = []
    for ln in lines:
        if any(pat.search(ln) for pat in BANNED_CONFIG_PATTERNS):
            banned_hits.append(ln)
    if banned_hits:
        fail(f"Found disallowed config entries: {banned_hits[:5]}")

    print(f"OK: .config verified ({len(REQUIRED_CONFIG_LINES)} required flags, 0 banned)")


def verify_release(kernel_tree: str, expected_kver: str | None) -> str:
    rel_path = os.path.join(kernel_tree, "bazel-bin/common/kernel_aarch64/kernel.release")
    if not os.path.isfile(rel_path):
        fail(f"Missing kernel.release at {rel_path}")
    with open(rel_path, "r", encoding="utf-8") as f:
        rel = f.read().strip()
    if "dirty" in rel:
        fail(f"kernel.release contains 'dirty': {rel}")
    if expected_kver and not rel.startswith(f"{expected_kver}-android14-"):
        fail(f"kernel.release '{rel}' does not start with '{expected_kver}-android14-'")
    print(f"OK: kernel.release = {rel}")
    return rel


def find_llvm_readelf(kernel_tree: str) -> str:
    candidates = sorted(
        glob.glob(os.path.join(kernel_tree, "prebuilts/clang/host/linux-x86/clang-r*/bin/llvm-readelf")),
        reverse=True,
    )
    candidates.append(os.path.join(kernel_tree, "prebuilts/clang/host/linux-x86/llvm-binutils-stable/llvm-readelf"))
    for cand in candidates:
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    which_re = shutil.which("llvm-readelf") or shutil.which("readelf")
    if which_re:
        return which_re
    fail("Could not find executable llvm-readelf")
    return ""


REQUIRED_FEATURE_SYMBOLS = [
    "cake_qdisc_ops",
    "bbr3_release",
    "ntfs_fs_type",
    "cifs_fs_type",
    "smb3_fs_type",
]


def verify_vmlinux_symbols(kernel_tree: str) -> None:
    vmlinux = os.path.join(kernel_tree, "bazel-bin/common/kernel_aarch64/vmlinux")
    if not os.path.isfile(vmlinux):
        fail(f"Missing vmlinux at {vmlinux}")
    readelf = find_llvm_readelf(kernel_tree)
    proc = subprocess.run([readelf, "-sW", vmlinux], capture_output=True, text=True, check=True)
    lines = proc.stdout.splitlines()

    matches = [ln for ln in lines if "gki_protected_exports_symbols" in ln]
    for ln in matches:
        cols = ln.split()
        # Format: Num: Value Size Type Bind Vis Ndx Name
        if len(cols) >= 3:
            size_tok = cols[2]
            size = int(size_tok, 16) if size_tok.startswith("0x") else int(size_tok)
            if size != 0:
                fail(f"gki_protected_exports_symbols has non-zero size ({size}): {ln}")
    print(f"OK: protected exports disabled in vmlinux (matches={len(matches)}, size=0)")

    sym_names: set[str] = set()
    for ln in lines:
        cols = ln.split()
        if len(cols) >= 8 and cols[0].endswith(":"):
            sym_names.add(cols[-1])

    missing_syms = [
        req for req in REQUIRED_FEATURE_SYMBOLS
        if not any(s == req or s.startswith(req + ".llvm.") for s in sym_names)
    ]
    if missing_syms:
        fail(f"Missing expected feature symbols in vmlinux: {missing_syms}")
    print(f"OK: feature symbols present in vmlinux ({', '.join(REQUIRED_FEATURE_SYMBOLS)})")


def verify_kmi(kernel_tree: str) -> None:
    symvers_path = os.path.join(kernel_tree, "bazel-bin/common/kernel_aarch64/Module.symvers")
    stg_path = os.path.join(kernel_tree, "common/android/abi_gki_aarch64.stg")
    pixel_path = os.path.join(kernel_tree, "common/android/abi_gki_aarch64_pixel")

    for p in (symvers_path, stg_path, pixel_path):
        if not os.path.isfile(p):
            fail(f"Missing KMI input file: {p}")

    symvers: dict[str, int] = {}
    with open(symvers_path, "r", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 2:
                symvers[parts[1]] = int(parts[0], 16)

    stg_crcs: dict[str, int] = {}
    cur: dict[str, str] = {}
    in_sym = False
    kv_re = re.compile(r"^(\w+):\s*(.+)$")
    with open(stg_path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if line == "elf_symbol {":
                in_sym = True
                cur = {}
            elif in_sym:
                if line == "}":
                    in_sym = False
                    if cur.get("is_defined") == "true" and "name" in cur and "crc" in cur:
                        stg_crcs[cur["name"]] = int(cur["crc"], 16)
                else:
                    m = kv_re.match(line)
                    if m:
                        cur[m.group(1)] = m.group(2).strip('"')

    pixel_syms: list[str] = []
    with open(pixel_path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s and not s.startswith("[") and not s.startswith("#"):
                pixel_syms.append(s)

    gki_missing = [s for s in stg_crcs if s not in symvers]
    gki_mismatch = [(s, hex(stg_crcs[s]), hex(symvers[s])) for s in stg_crcs if s in symvers and symvers[s] != stg_crcs[s]]

    pix_missing = [s for s in pixel_syms if s not in symvers]
    pix_mismatch = [
        (s, hex(stg_crcs[s]), hex(symvers[s]))
        for s in pixel_syms
        if s in stg_crcs and s in symvers and symvers[s] != stg_crcs[s]
    ]

    print(
        f"KMI check: Module.symvers={len(symvers)}, "
        f"GKI STG={len(stg_crcs)} (missing={len(gki_missing)}, mismatch={len(gki_mismatch)}), "
        f"Pixel={len(pixel_syms)} (missing={len(pix_missing)}, mismatch={len(pix_mismatch)})"
    )
    if gki_missing or gki_mismatch or pix_missing or pix_mismatch:
        fail(
            f"KMI check failed: gki_missing={gki_missing[:5]}, gki_mismatch={gki_mismatch[:5]}, "
            f"pix_missing={pix_missing[:5]}, pix_mismatch={pix_mismatch[:5]}"
        )


def verify_zip(
    kernel_tree: str,
    zip_path: str,
    magiskboot: str | None,
    expected_kmajor: str | None = None,
) -> None:
    if not os.path.isfile(zip_path):
        fail(f"Missing ZIP archive: {zip_path}")

    zip_base = os.path.basename(zip_path)
    if zip_base != zip_base.lower():
        fail(f"ZIP filename must be lowercase: {zip_base}")

    sha_file = zip_path + ".sha256"
    if os.path.isfile(sha_file):
        with open(sha_file, "r", encoding="utf-8") as f:
            expected_zip_sha = f.read().strip().split()[0]
        actual_zip_sha = sha256_file(zip_path)
        if actual_zip_sha != expected_zip_sha:
            fail(f"ZIP SHA256 mismatch: expected {expected_zip_sha}, got {actual_zip_sha}")
        print(f"OK: ZIP SHA256 verified ({actual_zip_sha})")

    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(tmp)

        ak_sh = os.path.join(tmp, "anykernel.sh")
        image_path = os.path.join(tmp, "Image")
        image_sha_path = os.path.join(tmp, "Image.sha256")
        if not os.path.isfile(ak_sh) or not os.path.isfile(image_path) or not os.path.isfile(image_sha_path):
            fail("ZIP missing anykernel.sh, Image, or Image.sha256")

        subprocess.run(["bash", "-n", ak_sh], check=True)
        with open(ak_sh, "r", encoding="utf-8") as f:
            ak_txt = f.read()

        if re.search(r"@[A-Z0-9_]+@", ak_txt):
            fail("Unreplaced @PLACEHOLDER@ found in anykernel.sh")
        for dev in EXPECTED_DEVICES:
            if dev not in ak_txt:
                fail(f"Expected device '{dev}' missing from universal anykernel.sh")
        if "$SPLITIMG/kernel" not in ak_txt:
            fail("Pre-flash target boot kernel check ($SPLITIMG/kernel) missing from anykernel.sh")
        if expected_kmajor and f'!= "{expected_kmajor}"' not in ak_txt:
            fail(f"Expected kernel major guard '!= \"{expected_kmajor}\"' missing from anykernel.sh")

        with open(image_sha_path, "r", encoding="utf-8") as f:
            exp_img_sha = f.read().strip().split()[0]
        act_img_sha = sha256_file(image_path)
        if act_img_sha != exp_img_sha:
            fail(f"Bundled Image.sha256 mismatch: expected {exp_img_sha}, got {act_img_sha}")

        for tool in ("tools/magiskboot", "tools/busybox"):
            tool_path = os.path.join(tmp, tool)
            if not os.path.isfile(tool_path):
                fail(f"Missing bundled tool: {tool}")
            desc = subprocess.run(["file", "-b", tool_path], capture_output=True, text=True, check=True).stdout.strip()
            if "ARM aarch64" not in desc or "statically linked" not in desc:
                fail(f"Unexpected binary format for {tool}: {desc}")

        print(f"OK: AK3 ZIP verified (Image sha256={act_img_sha}, {len(EXPECTED_DEVICES)} devices, static arm64 tools)")

        boot_lz4 = os.path.join(kernel_tree, "bazel-bin/common/kernel_aarch64_gki_artifacts/boot-lz4.img")
        if magiskboot and os.path.isfile(magiskboot) and os.path.isfile(boot_lz4):
            repack_dir = os.path.join(tmp, "repack_test")
            os.makedirs(repack_dir, exist_ok=True)
            boot_orig = os.path.join(repack_dir, "boot-orig.img")
            boot_new = os.path.join(repack_dir, "boot-new.img")
            shutil.copy2(boot_lz4, boot_orig)

            with open(boot_orig, "rb") as f:
                orig_bytes = f.read()
            had_avbf = len(orig_bytes) >= 64 and orig_bytes[-64:-60] == b"AVBf"

            subprocess.run([magiskboot, "unpack", boot_orig], cwd=repack_dir, check=True, capture_output=True)
            shutil.copy2(image_path, os.path.join(repack_dir, "kernel"))
            subprocess.run([magiskboot, "repack", boot_orig, boot_new], cwd=repack_dir, check=True, capture_output=True)

            if had_avbf:
                with open(boot_new, "rb") as f:
                    new_bytes = f.read()
                if len(new_bytes) < 64 or new_bytes[-64:-60] != b"AVBf":
                    fail("Repacked boot-new.img lost trailing AVBf footer")

            check_dir = os.path.join(repack_dir, "check_unpacked")
            os.makedirs(check_dir, exist_ok=True)
            subprocess.run([magiskboot, "unpack", boot_new], cwd=check_dir, check=True, capture_output=True)
            unpacked_kernel_path = os.path.join(check_dir, "kernel")
            repacked_kernel_sha = sha256_file(unpacked_kernel_path)
            if repacked_kernel_sha != act_img_sha:
                fail(f"Repacked kernel SHA256 mismatch: expected {act_img_sha}, got {repacked_kernel_sha}")
            if expected_kmajor:
                with open(unpacked_kernel_path, "rb") as f:
                    kbytes = f.read()
                banner_pat = re.compile(rb"Linux version " + re.escape(expected_kmajor.encode("ascii")) + rb"\.\d+")
                if not banner_pat.search(kbytes):
                    fail(f"Unpacked kernel missing 'Linux version {expected_kmajor}.*' banner for AK3 guard")

            print(f"OK: Host magiskboot repack verified (kernel SHA256 match, had_avbf={had_avbf})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify LazyPixelKernel build & packaging artifacts")
    parser.add_argument("--kernel-tree", required=True, help="Path to AOSP Kleaf workspace")
    parser.add_argument("--expected-kver", default=None, help="Expected kernel version e.g. 6.1.176")
    parser.add_argument("--zip", default=None, help="Optional AK3 ZIP path to validate")
    parser.add_argument("--magiskboot", default=None, help="Optional host x86_64 magiskboot binary for repack test")
    args = parser.parse_args()

    tree = os.path.abspath(args.kernel_tree)
    verify_config(tree)
    rel = verify_release(tree, args.expected_kver)
    verify_vmlinux_symbols(tree)
    verify_kmi(tree)
    if args.zip:
        ver_src = args.expected_kver or rel.split("-", 1)[0]
        m_kmajor = re.match(r"^(\d+\.\d+)", ver_src)
        expected_kmajor = m_kmajor.group(1) if m_kmajor else None
        verify_zip(
            tree,
            os.path.abspath(args.zip),
            os.path.abspath(args.magiskboot) if args.magiskboot else None,
            expected_kmajor=expected_kmajor,
        )


if __name__ == "__main__":
    main()
