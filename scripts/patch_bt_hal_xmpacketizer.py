#!/usr/bin/env python3
"""Offset-verified AArch64 ELF patcher for Xiaomi 15 (dada) Bluetooth HFP/eSCO
call audio fix on non-MIHC Linux 6.12 bt_fm_swr.ko kernels.

Target: /vendor/lib64/hw/android.hardware.bluetooth@1.0-impl-qti.so
        (Xiaomi 15 HyperOS OS4.0.0.11.XOCMIXM vendor blob, 1,629,800 bytes)

Root Cause:
  Stock Xiaomi 15 bt_fm_swr.ko includes CODEC_TYPE_MIHC at index 0x0e (14) and
  CODEC_TYPE_INVALID (SCO raw PCM / CODEC_ID_NO_CODEC) at index 0x0f (15).
  Non-MIHC 6.12 bt_fm_swr.ko omits CODEC_TYPE_MIHC, shifting CODEC_TYPE_INVALID
  to 0x0e (14). XMPacketizer::conn_proxy_transport_mngr_{src,sink}_get_cop_ver
  explicitly checks codec_id == 0x0f @ 8000|16000 Hz to select cop_ver=4, so
  receiving 0x0e sends cop_ver=1/2 + codec_id=0x0e to ganges CP, leaving HFP
  eSCO RX/TX completely silent.

Patch (zero size change, zero PHDR/SHDR change, 16 KiB PT_LOAD preserved, BTI-safe):
  - Hook at 0x1610bc (XMPacketizer::decode_and_dispatch_kp_pkt):
      39401e61 (ldrb w1, [x19, #0x7]) -> 17fccf91 (b 0x094f00)
  - 52-byte trampoline at 0x094f00..0x094f34 (inside 2,860 B zero .text pad
    0x0944d4..0x095000 before __cfi_check; 0 overlapping symbols):
      Remaps codec_id 0x0e -> 0x0f in both w1 and outgoing CP packet [x20 + 0xf]
      STRICTLY when sample_rate == 16000 (0x3e80) or 8000 (0x1f40), preserving
      all A2DP codecs and 48/96 kHz MIHC on stock/MIHC kernels.

Usage:
  patch_bt_hal_xmpacketizer.py --verify-only -i <in.so>
  patch_bt_hal_xmpacketizer.py -i <in.so> -o <out.so>
"""

import argparse
import hashlib
import struct
import sys
from pathlib import Path

EXPECTED_SIZE = 1_629_800
STOCK_SHA256 = "3d6d9acfc993b8ba8a80283f6e7e6a3df7d54ce4ea1de26c68c0ae0e9fa0ad16"
PATCHED_SHA256 = "c241bf8495e747413e2c09da3172b6bf0811431b04adc39b0a5d4b1ec440e616"

HOOK_OFFSET = 0x1610BC
HOOK_ORIG = struct.pack("<I", 0x39401E61)   # ldrb w1, [x19, #0x7]
HOOK_NEW = struct.pack("<I", 0x17FCCF91)    # b 0x094f00

CAVE_OFFSET = 0x094F00
TRAMPOLINE_WORDS = (
    0x39401E61,  # 0x094f00: ldrb w1, [x19, #0x7]    ; codec_id from kernel
    0xB8401262,  # 0x094f04: ldur w2, [x19, #0x1]    ; sample_rate from kernel
    0x7100383F,  # 0x094f08: cmp  w1, #0xe           ; non-MIHC CODEC_TYPE_INVALID?
    0x54000121,  # 0x094f0c: b.ne 0x094f30           ; no -> untouched
    0x5287D009,  # 0x094f10: mov  w9, #0x3e80        ; 16000 Hz (WB mSBC SCO)
    0x6B09005F,  # 0x094f14: cmp  w2, w9
    0x54000080,  # 0x094f18: b.eq 0x094f28           ; match -> remap
    0x5283E809,  # 0x094f1c: mov  w9, #0x1f40        ; 8000 Hz (NB CVSD SCO)
    0x6B09005F,  # 0x094f20: cmp  w2, w9
    0x54000061,  # 0x094f24: b.ne 0x094f30           ; preserves 48/96 kHz MIHC
    0x528001E1,  # 0x094f28: mov  w1, #0xf           ; remap to CODEC_ID_NO_CODEC
    0x39003E81,  # 0x094f2c: strb w1, [x20, #0xf]    ; patch CP 0x20001003 codec_id
    0x14033065,  # 0x094f30: b    0x1610c4           ; return to cmp w8, #0x2
)
TRAMPOLINE_BYTES = struct.pack(f"<{len(TRAMPOLINE_WORDS)}I", *TRAMPOLINE_WORDS)
CAVE_ZERO_BYTES = b"\x00" * len(TRAMPOLINE_BYTES)


def verify_elf64_aarch64_16k(data: bytes) -> None:
    if len(data) != EXPECTED_SIZE:
        raise ValueError(f"Unexpected file size {len(data)} != {EXPECTED_SIZE}")
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise ValueError("Not a 64-bit little-endian ELF binary")
    e_machine = struct.unpack_from("<H", data, 18)[0]
    if e_machine != 183:  # EM_AARCH64
        raise ValueError(f"Unexpected ELF machine {e_machine} != EM_AARCH64 (183)")
    e_phoff = struct.unpack_from("<Q", data, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 54)
    load_count = 0
    for idx in range(e_phnum):
        off = e_phoff + idx * e_phentsize
        p_type = struct.unpack_from("<I", data, off)[0]
        if p_type == 1:  # PT_LOAD
            p_align = struct.unpack_from("<Q", data, off + 48)[0]
            if p_align < 0x4000 or (p_align % 0x4000) != 0:
                raise ValueError(f"PT_LOAD[{idx}] p_align={p_align:#x} is not 16 KiB aligned")
            load_count += 1
    if load_count == 0:
        raise ValueError("No PT_LOAD segments found")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-i", "--input", required=True, type=Path, help="Input android.hardware.bluetooth@1.0-impl-qti.so")
    parser.add_argument("-o", "--output", type=Path, help="Output patched .so path (omit with --verify-only)")
    parser.add_argument("--verify-only", action="store_true", help="Verify stock or patched input without writing")
    args = parser.parse_args()

    raw = args.input.read_bytes()
    verify_elf64_aarch64_16k(raw)
    sha = hashlib.sha256(raw).hexdigest()

    if sha == PATCHED_SHA256:
        assert raw[HOOK_OFFSET:HOOK_OFFSET + 4] == HOOK_NEW
        assert raw[CAVE_OFFSET:CAVE_OFFSET + len(TRAMPOLINE_BYTES)] == TRAMPOLINE_BYTES
        print(f"OK: already patched (sha256={sha}, size={len(raw)}, 16 KiB PT_LOAD verified)")
        if not args.verify_only and args.output and args.output.resolve() != args.input.resolve():
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_bytes(raw)
        return 0

    if sha != STOCK_SHA256:
        print(f"REFUSING: sha256 {sha} does not match expected stock {STOCK_SHA256}", file=sys.stderr)
        return 1

    if raw[HOOK_OFFSET:HOOK_OFFSET + 4] != HOOK_ORIG:
        print(f"REFUSING: bytes at {HOOK_OFFSET:#x} mismatch expected {HOOK_ORIG.hex()}", file=sys.stderr)
        return 1

    if raw[CAVE_OFFSET:CAVE_OFFSET + len(TRAMPOLINE_BYTES)] != CAVE_ZERO_BYTES:
        print(f"REFUSING: code cave at {CAVE_OFFSET:#x} is not all zeros", file=sys.stderr)
        return 1

    if args.verify_only:
        print(f"VERIFY PASS: clean stock binary ready to patch (sha256={sha}, size={len(raw)}, 16 KiB PT_LOAD verified)")
        return 0

    if not args.output:
        print("ERROR: -o/--output is required unless --verify-only is specified", file=sys.stderr)
        return 2

    patched = bytearray(raw)
    patched[HOOK_OFFSET:HOOK_OFFSET + 4] = HOOK_NEW
    patched[CAVE_OFFSET:CAVE_OFFSET + len(TRAMPOLINE_BYTES)] = TRAMPOLINE_BYTES

    out_bytes = bytes(patched)
    verify_elf64_aarch64_16k(out_bytes)
    out_sha = hashlib.sha256(out_bytes).hexdigest()
    if out_sha != PATCHED_SHA256:
        print(f"INTERNAL ERROR: output sha256 {out_sha} != expected {PATCHED_SHA256}", file=sys.stderr)
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(out_bytes)
    print(f"PATCHED OK: {args.output} (sha256={out_sha}, size={len(out_bytes)}, 16 KiB PT_LOAD verified)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
