# Bluetooth HFP / eSCO Two-Way Call Audio Fix (`dada` / SM8750, ColorOS 17 + Linux 6.12)

Reproducible root-cause analysis and permanent, zero-loop, rootless fix for **completely silent two-way Bluetooth HFP/eSCO call audio** (WhatsApp / VoIP / cellular calls over Bluetooth headsets/earbuds) when pairing a **non-Xiaomi Linux 6.12 `bt_fm_swr.ko` kernel module** (e.g., OnePlus `dodge` / generic QTI SM8750 audio-kernel) with **Xiaomi 15 (`dada`) HyperOS `vendor` HAL blobs** (`OS4.0.0.11.XOCMIXM`) on **ColorOS 17 (`PLZ110_17.0.1.200`)**.

---

## 1. Symptoms & Failure Signature

- **Works:** Phone speaker/earpiece calls, Bluetooth A2DP media playback (`AAC`, `SBC`, etc.).
- **Broken:** Any HFP / eSCO voice call (e.g., WhatsApp call) over Bluetooth earbuds is **100% silent in both directions** (neither remote voice RX nor local earbud mic TX carries audio).
- **Kernel (`dmesg`) & Audio HAL (`logcat`) signature:**
  1. Bluetooth HCI eSCO link negotiates cleanly (`HCI_Enhanced_Setup_Synchronous_Connection` `0x043d`, `mSBC` `air_mode=0x05`, `IN/OUT_DATA_PATH=0x01`, `status=0x00`).
  2. `btfmcodec_dai_prepare` opens `btaudio_rx` (SoundWire port `1`) and `btaudio_tx` (SoundWire port `4`) at `16000 Hz`, logging:
     `btfm_get_sampling_rate: current usecase codec type CODEC_TYPE_INVALID and sampling rate:16000 khz`
  3. On port disable, `btaudio_tx` (port `4`) reads `SWRS_SCP_STATUS = 0` (never clocked/routed by BT Co-Processor `ganges`), whereas working A2DP playback reads `SWRS_SCP_STATUS = 64`.
  4. `VOIP_RECORD` stalls in 1-second `gsl_read` timeout loops (`ar_osal_signal_timedwait rc=110`, `AGM: graph_read failed -131`, `VOIP_RECORD read failed -22`), holding PAL mutexes and causing ~`1000 ms` `VOIP_PLAYBACK` / `PRIMARY_PLAYBACK` `pal_stream_start` stalls.

---

## 2. Exact Root Cause: `CODEC_TYPE_MIHC` Off-By-One Kernel/Vendor ABI Mismatch

Comparing Stock Xiaomi 15 `vendor_dlkm` `bt_fm_swr.ko` against the 6.12 SM8750 `bt_fm_swr.ko` (derived from OnePlus `dodge-mods`) and disassembling Xiaomi's vendor `/vendor/lib64/hw/android.hardware.bluetooth@1.0-impl-qti.so` proves an **exact off-by-one enum ABI mismatch** on `codec_id` passed in `BTM_BTFMCODEC_CONFIG_DMA_REQ` (`0x58000006`):

### 2.1 `bt_fm_swr.ko` `codec_text[]` Table Comparison

| Enum Index (`codec_id`) | Stock Xiaomi 15 `bt_fm_swr.ko` (`16` entries) | Non-MIHC 6.12 `bt_fm_swr.ko` (`15` entries) |
| :---: | :--- | :--- |
| `0x00` (`0`) | `CODEC_TYPE_SBC` | `CODEC_TYPE_SBC` |
| `0x01` (`1`) | `CODEC_TYPE_AAC` | `CODEC_TYPE_AAC` |
| `0x02`..`0x0d` (`2`..`13`) | `LDAC` .. `LHDC` (identical) | `LDAC` .. `LHDC` (identical) |
| **`0x0e` (`14`)** | **`CODEC_TYPE_MIHC`** *(Xiaomi proprietary codec)* | **`CODEC_TYPE_INVALID`** *(shifted down by 1!)* |
| **`0x0f` (`15`)** | **`CODEC_TYPE_INVALID`** *(SCO raw PCM / `NO_CODEC`)* | *(out of range)* |

### 2.2 Call-Path Failure Inside `XMPacketizer` (`android.hardware.bluetooth@1.0-impl-qti.so`)

1. For HFP/eSCO voice calls (raw 8 kHz CVSD / 16 kHz mSBC PCM over SoundWire), `libar-pal.so` selects ALSA mixer control `"BT codec type"` by **string name** (`"CODEC_TYPE_INVALID"`).
2. Because the non-MIHC 6.12 `bt_fm_swr.ko` omits `CODEC_TYPE_MIHC`, `"CODEC_TYPE_INVALID"` resolves to enum index **`0x0e` (`14`)** instead of **`0x0f` (`15`)**.
3. `btfmcodec_configure_dma()` sends `BTM_BTFMCODEC_CONFIG_DMA_REQ` (`opcode 0x58000006`) with `codec_id = 0x0e` to `android.hardware.bluetooth@aidl-service-qti` (`XMPacketizer::decode_and_dispatch_kp_pkt`).
4. Inside `android.hardware.bluetooth@1.0-impl-qti.so`:
   - `XMPacketizer::conn_proxy_transport_mngr_src_get_cop_ver` (`0x161ee4`) and `conn_proxy_transport_mngr_sink_get_cop_ver` (`0x162180`) explicitly check **`codec_id == 0x0f`** (`15`) AND `sample_rate == 8000 || 16000` to log `CODEC_ID_NO_CODEC (SOURCE/SINK) AND SAMPLE RATE 8000 | 16000` and return **`cop_ver = 4`** (SCO raw PCM).
   - Receiving `codec_id = 0x0e`, both functions treat SCO as a compressed codec (`0x0c..0x0e` = `SSC`/`LHDC`/`MIHC`), returning **`cop_ver = 1` (RX)** and **`cop_ver = 2` (TX)** and forwarding `codec_id = 0x0e` in `BTFMCODEC-->CP` packet `0x20001003`.
   - The `ganges` BT Co-Processor never configures raw SCO PCM SoundWire routing -> silent RX and dead TX port 4 (`SWRS_SCP_STATUS = 0`, `gsl_read -131`).
5. **Why A2DP `AAC` / `SBC` worked:** `CODEC_TYPE_SBC` (`0x00`) and `CODEC_TYPE_AAC` (`0x01`) sit **before** `CODEC_TYPE_MIHC` (`0x0e`), so their enum indices were unaffected.

*(Note: A secondary `PAL: setECRef status -19` seen briefly in logs only occurs on WhatsApp's transient `PCM_Record` primary-input open before `VOIP_RECORD`; `VOIP_RECORD` (`StreamTX=Voip_Tx`) sets EC-Ref cleanly with `ret 0`, `GKV Alias 296`.)*

---

## 3. Permanent Rootless Fix (Two Clean Options)

### Option A — Offset-Verified Vendor HAL Patch (`scripts/patch_bt_hal_xmpacketizer.py`) [Recommended for Multi-Kernel ROMs]

Patches `/vendor/lib64/hw/android.hardware.bluetooth@1.0-impl-qti.so` (`OS4.0.0.11.XOCMIXM`, `1,629,800 B`, `PT_LOAD Align 0x4000`) directly in-place with zero size change, zero PHDR/SHDR changes, zero NEON instructions, zero polling loops, and **full forward compatibility with both non-MIHC and MIHC kernels**.

- **Hook site (`0x1610bc` in `XMPacketizer::decode_and_dispatch_kp_pkt`):**
  Replaces `39401e61` (`ldrb w1, [x19, #0x7]`) with `17fccf91` (`b 0x094f00`).
- **52-byte (13-instruction) trampoline (`0x094f00..0x094f34` inside `2,860 B` zero `.text` alignment padding `0x0944d4..0x095000` before `__cfi_check`, `0` overlapping symbols, direct `b` target -> BTI-safe):**

```asm
0x094f00: 39401e61  ldrb w1, [x19, #0x7]    // codec_id from kernel BTM_BTFMCODEC_CONFIG_DMA_REQ
0x094f04: b8401262  ldur w2, [x19, #0x1]    // sample_rate from kernel
0x094f08: 7100383f  cmp  w1, #0xe           // 14 (non-MIHC CODEC_TYPE_INVALID)?
0x094f0c: 54000121  b.ne 0x094f30           // no -> untouched (SBC/AAC/LDAC/aptX/LHDC/0x0f)
0x094f10: 5287d009  mov  w9, #0x3e80        // 16000 Hz (WB mSBC SCO)
0x094f14: 6b09005f  cmp  w2, w9
0x094f18: 54000080  b.eq 0x094f28           // match -> remap
0x094f1c: 5283e809  mov  w9, #0x1f40        // 8000 Hz (NB CVSD SCO)
0x094f20: 6b09005f  cmp  w2, w9
0x094f24: 54000061  b.ne 0x094f30           // preserves 48/96 kHz MIHC if MIHC kernel is used!
0x094f28: 528001e1  mov  w1, #0xf           // remap to Xiaomi CODEC_ID_NO_CODEC (15)
0x094f2c: 39003e81  strb w1, [x20, #0xf]    // patch codec_id byte in CP 0x20001003 packet
0x094f30: 14033065  b    0x1610c4           // return to cmp w8, #0x2 (sink/src_get_cop_ver)
```

Because the remap is gated strictly on `codec_id == 0x0e && (sample_rate == 8000 || sample_rate == 16000)`:
- Non-MIHC kernels sending `0x0e` @ `8000/16000 Hz` are transparently remapped to `0x0f` + `cop_ver = 4` in both `w1` (for `src/sink_get_cop_ver`) and the outgoing `0x20001003` CP packet.
- Stock/MIHC kernels already send `0x0f` for SCO (passes through untouched) and `44.1/48/96 kHz` for `CODEC_TYPE_MIHC` (`0x0e`, also passes through untouched).
- All kernel `boot` / `vendor_boot` images remain bit-identical.

#### Binary Hashes & Usage

- **Stock Input SHA-256:** `3d6d9acfc993b8ba8a80283f6e7e6a3df7d54ce4ea1de26c68c0ae0e9fa0ad16` (`1,629,800 B`)
- **Patched Output SHA-256:** `c241bf8495e747413e2c09da3172b6bf0811431b04adc39b0a5d4b1ec440e616` (`1,629,800 B`)

```bash
# Dry-run verification
python3 patch_bt_hal_xmpacketizer.py --verify-only \
  -i vendor/lib64/hw/android.hardware.bluetooth@1.0-impl-qti.so

# Apply patch
python3 patch_bt_hal_xmpacketizer.py \
  -i vendor/lib64/hw/android.hardware.bluetooth@1.0-impl-qti.so \
  -o out/android.hardware.bluetooth@1.0-impl-qti.so
```

Deploy to `/vendor/lib64/hw/android.hardware.bluetooth@1.0-impl-qti.so` (`0644`, `0:0`, SELinux context `u:object_r:vendor_file:s0`) inside `vendor.img`.

### Option B — Reference Kernel-Side Fix (`bt_fm_swr_mihc_enum.patch`)

If building `bt_fm_swr.ko` from kernel/audio-kernel source exclusively for Xiaomi `dada` vendor blobs, insert `CODEC_TYPE_MIHC` immediately before `CODEC_TYPE_INVALID` in `enum codec_type` and `codec_text[]` (see `bt_fm_swr_mihc_enum.patch`). Note that Option A already remains 100% compatible even if Option B is later merged into the kernel.

---

## 4. Live Verification Results (Xiaomi 15 `dada`, ColorOS 17, Huawei FreeBuds SE 4)

| Metric / Verification Check | Before Fix | After Fix (`c241bf84...`) |
| :--- | :--- | :--- |
| **SCO RX (`stream_id:02`, `16000 Hz`)** | `codec_id:0e`, `cop_ver 01`, silent | **`codec_id:0f`**, **`CODEC_ID_NO_CODEC (SINK)`**, **`COP VERSION: 4`**, clear audio |
| **SCO TX (`stream_id:01`, `16000 Hz`)** | `codec_id:0e`, `cop_ver 02`, silent | **`codec_id:0f`**, **`CODEC_ID_NO_CODEC (SOURCE)`**, **`COP VERSION: 4`**, clear mic |
| **Two-Way WhatsApp Call (42 s continuous)** | Silent both ways | **Clear two-way audio (input + output on both phones)** |
| **`gsl_graph_read` / `AGM -131` / `VOIP_RECORD -22`** | Continuous 1 s timeout loop | **`0` / `0` / `0`** |
| **`VOIP_PLAYBACK` `>500 ms` mutex stalls** | `950–1000 ms` stalls | **`0`** |
| **A2DP Music (`AAC` `0x01`, `SBC` `0x00`)** | Working | **Working cleanly before & after call (`cop_ver 01`, `SWRS_SCP_STATUS=64`)** |
| **BT HAL Crashes / New SELinux AVCs** | — | **`0` crashes / `0` new BT HAL AVCs** |
| **Active Call Daemon CPU (`bt` / `audioserver` / `audiohal` / `bt@aidl`)** | Stalled timeout retries | **`0.0–3.5%` / `0.0–7.1%` / `0.0–7.1%` / `0.0%`** (zero spin) |
| **30 s Post-Call Screen-OFF Release** | — | **`btfmcodec IDLE` (`ports_open=0`), `AUDIO_BT_WAKELOCKS=0`, `psci_idle`, `GPU 160 MHz`, all daemons `0.0%`, SoC cooling (`41.7 -> 41.3 °C`, bat `36.8 -> 36.6 °C`)** |
