#!/usr/bin/env python3
"""Verify LazyPixelKernel build outputs (.config, release, KMI CRCs, protected exports, and AK3 ZIP)."""

import argparse
import glob
import hashlib
import os
import posixpath
import re
import shutil
import stat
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
    "CONFIG_CRYPTO_CCM=y",
    "CONFIG_CRYPTO_CMAC=y",
    "CONFIG_CRYPTO_MD5=y",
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

SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def fail(msg: str) -> None:
    print(f"FAIL: {msg}", file=sys.stderr)
    raise SystemExit(1)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_sha256_file(path: str, expected_name: str | None = None) -> str:
    if not os.path.isfile(path):
        fail(f"Missing checksum file: {path}")
    with open(path, "r", encoding="utf-8") as f:
        lines = [ln.strip() for ln in f if ln.strip()]
    if len(lines) != 1:
        fail(f"Expected single checksum line in {path}, found {len(lines)}")
    parts = lines[0].split(None, 1)
    digest = parts[0].lower()
    if not SHA256_HEX_RE.match(digest):
        fail(f"Invalid SHA256 digest format in {path}: {parts[0]!r}")
    if expected_name is not None:
        if len(parts) != 2 or parts[1].lstrip("*") != expected_name:
            actual_name = parts[1].lstrip("*") if len(parts) == 2 else ""
            fail(f"Checksum filename mismatch in {path}: expected {expected_name!r}, got {actual_name!r}")
    return digest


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

    sym_names: set[str] = set()
    protected_matches: list[tuple[str, int]] = []
    for ln in lines:
        cols = ln.split()
        # Format: Num: Value Size Type Bind Vis [Other] Ndx Name
        if len(cols) >= 8 and cols[0].endswith(":"):
            name = cols[-1]
            sym_names.add(name)
            if name == "gki_protected_exports_symbols" or name.startswith("gki_protected_exports_symbols.llvm."):
                size_tok = cols[2]
                try:
                    size = int(size_tok, 16) if size_tok.startswith(("0x", "0X")) else int(size_tok)
                except ValueError:
                    fail(f"Failed to parse size for {name} in readelf output: {ln}")
                protected_matches.append((name, size))
                if size != 0:
                    fail(f"{name} has non-zero size ({size}): {ln}")
        elif "gki_protected_exports_symbols" in ln:
            fail(f"Malformed readelf line for gki_protected_exports_symbols: {ln}")

    if not protected_matches:
        fail("gki_protected_exports_symbols not found in vmlinux symbol table")
    matched_list = ", ".join(n for n, _ in protected_matches)
    print(f"OK: protected exports disabled in vmlinux (matches={len(protected_matches)}, size=0, symbols=[{matched_list}])")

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
        for lineno, raw in enumerate(f, 1):
            line = raw.strip()
            if not line:
                continue
            parts = raw.rstrip("\r\n").split("\t")
            if len(parts) < 2 or not parts[1]:
                fail(f"Malformed Module.symvers line {lineno}: {raw.rstrip()}")
            try:
                symvers[parts[1]] = int(parts[0], 16)
            except ValueError:
                fail(f"Invalid CRC in Module.symvers line {lineno}: {raw.rstrip()}")
    if not symvers:
        fail(f"No symbols parsed from {symvers_path}")

    stg_crcs: dict[str, int] = {}
    cur: dict[str, str] = {}
    in_sym = False
    block_start = 0
    malformed_lines: list[tuple[int, str]] = []
    malformed_blocks: list[int] = []
    kv_re = re.compile(r"^(\w+):\s*(.+)$")
    with open(stg_path, "r", encoding="utf-8") as f:
        for lineno, raw in enumerate(f, 1):
            line = raw.strip()
            if line == "elf_symbol {":
                if in_sym:
                    fail(f"Nested/unclosed elf_symbol block at line {lineno} (previous opened at line {block_start})")
                in_sym = True
                cur = {}
                block_start = lineno
            elif in_sym:
                if line == "}":
                    in_sym = False
                    if cur.get("is_defined") == "true":
                        if "name" in cur and "crc" in cur:
                            try:
                                stg_crcs[cur["name"]] = int(cur["crc"], 16)
                            except ValueError:
                                malformed_blocks.append(block_start)
                        else:
                            malformed_blocks.append(block_start)
                elif line:
                    m = kv_re.match(line)
                    if m:
                        cur[m.group(1)] = m.group(2).strip('"')
                    else:
                        malformed_lines.append((lineno, line))
    if in_sym:
        fail(f"Unclosed elf_symbol block starting at line {block_start} in {stg_path}")
    if malformed_lines or malformed_blocks:
        fail(
            f"Malformed STG entries in {stg_path}: "
            f"malformed_lines={len(malformed_lines)} {malformed_lines[:5]}, "
            f"malformed_blocks={len(malformed_blocks)} {malformed_blocks[:5]}"
        )
    if not stg_crcs:
        fail(f"No defined symbols parsed from {stg_path}")

    pixel_syms: list[str] = []
    with open(pixel_path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s and not s.startswith("[") and not s.startswith("#"):
                pixel_syms.append(s)
    if not pixel_syms:
        fail(f"No symbols parsed from {pixel_path}")

    gki_missing = [s for s in stg_crcs if s not in symvers]
    gki_mismatch = [(s, hex(stg_crcs[s]), hex(symvers[s])) for s in stg_crcs if s in symvers and symvers[s] != stg_crcs[s]]

    pix_missing = [s for s in pixel_syms if s not in symvers]
    pix_stg_missing = [s for s in pixel_syms if s not in stg_crcs]
    pix_mismatch = [
        (s, hex(stg_crcs[s]), hex(symvers[s]))
        for s in pixel_syms
        if s in stg_crcs and s in symvers and symvers[s] != stg_crcs[s]
    ]

    print(
        f"KMI check: Module.symvers={len(symvers)}, "
        f"GKI STG={len(stg_crcs)} (missing={len(gki_missing)}, mismatch={len(gki_mismatch)}), "
        f"Pixel={len(pixel_syms)} (missing={len(pix_missing)}, stg_missing={len(pix_stg_missing)}, mismatch={len(pix_mismatch)})"
    )
    if gki_missing or gki_mismatch or pix_missing or pix_stg_missing or pix_mismatch:
        fail(
            f"KMI check failed: gki_missing={gki_missing[:5]}, gki_mismatch={gki_mismatch[:5]}, "
            f"pix_missing={pix_missing[:5]}, pix_stg_missing={pix_stg_missing[:5]}, pix_mismatch={pix_mismatch[:5]}"
        )


def safe_extract_zip(zf: zipfile.ZipFile, dest_dir: str) -> None:
    bad_member = zf.testzip()
    if bad_member is not None:
        fail(f"Corrupt ZIP member: {bad_member}")

    dest_real = os.path.realpath(dest_dir)
    seen: set[str] = set()
    for info in zf.infolist():
        name = info.filename
        if name in seen:
            fail(f"Duplicate ZIP entry: {name}")
        seen.add(name)

        if not name or "\\" in name or name.startswith("/"):
            fail(f"Unsafe ZIP entry path: {name}")
        first_seg = name.split("/", 1)[0]
        if ":" in first_seg:
            fail(f"Unsafe ZIP entry with drive prefix: {name}")
        norm = posixpath.normpath(name)
        if norm == ".." or norm.startswith("../") or "/../" in f"/{name}/":
            fail(f"Path traversal in ZIP entry: {name}")
        if stat.S_ISLNK(info.external_attr >> 16):
            fail(f"Symlink entry disallowed in ZIP: {name}")

        rel = norm if not info.is_dir() else name.rstrip("/")
        if rel and rel != ".":
            target = os.path.realpath(os.path.join(dest_real, rel))
            if os.path.commonpath([dest_real, target]) != dest_real:
                fail(f"ZIP entry escapes destination directory: {name}")

    zf.extractall(dest_real)


def verify_zip(
    kernel_tree: str,
    zip_path: str,
    magiskboot: str | None,
    expected_kmajor: str | None = None,
    expected_kver: str | None = None,
) -> None:
    if not os.path.isfile(zip_path):
        fail(f"Missing ZIP archive: {zip_path}")

    zip_base = os.path.basename(zip_path)
    if zip_base != zip_base.lower():
        fail(f"ZIP filename must be lowercase: {zip_base}")

    sha_file = zip_path + ".sha256"
    expected_zip_sha = parse_sha256_file(sha_file, expected_name=zip_base)
    actual_zip_sha = sha256_file(zip_path)
    if actual_zip_sha != expected_zip_sha:
        fail(f"ZIP SHA256 mismatch: expected {expected_zip_sha}, got {actual_zip_sha}")
    print(f"OK: ZIP SHA256 verified ({actual_zip_sha})")

    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(zip_path, "r") as zf:
            safe_extract_zip(zf, tmp)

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
        if expected_kver and f'!= "{expected_kver}"' not in ak_txt:
            fail(f"Expected kernel patchlevel warning guard '!= \"{expected_kver}\"' missing from anykernel.sh")

        exp_img_sha = parse_sha256_file(image_sha_path, expected_name="Image")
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
            expected_kver=ver_src,
        )


if __name__ == "__main__":
    main()
