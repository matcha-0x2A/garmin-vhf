# Garmin DC 50 Hardware & Firmware Reference

Hardware teardown (microscope inspection of PCB label `02228-00`, FCC ID `IPH-02228`, HWID `1696`) and firmware reverse-engineering anchors (`DC50_210` - `DC50_270`), aimed at understanding the radio/GNSS/BLE architecture and evaluating custom firmware repurposing (VHF + GPS + BLE pocket receiver).

## Identified PCB Components

| Subsystem | Part / Marking | Notes |
|---|---|---|
| **Main SoC + GNSS** | STMicroelectronics `STA8088EXG` (`AA050 VQ TWN AK 317`) | *Teseo II* SoC: **ARM946E-S** host MCU + GNSS baseband + integrated USB 2.0 FS PHY + SQI Flash controller; adjacent `26` MHz crystal (`N37N1Q 26 D6 A0`) |
| **System / GNSS SQI Flash** | Macronix `MX25U1635EZNI` (`L132463-10G`, `3K662700A1`) | **1.8 V** 16 Mbit (2 MB) SQI/SPI NOR Flash mapped at `0xb0000000` (`fw` at `0xb0028000`), directly next to `STA8088EXG` with 8 exposed gold test pads |
| **ANT+ / Bluetooth** | Texas Instruments `CC2567` (`31C1Y7I YF`) | Dual-mode ANT+ / Bluetooth HCI transceiver with dedicated `26.0` MHz crystal |
| **Power Management (PMIC)** | `SN9B019 A0` (`34K D3VF`) | Custom Garmin / TI multi-rail buck-boost PMIC with dual power inductors |
| **Auxiliary ST IC** | ST `1T66 Y325` | QFN package with adjacent `A326N` crystal (likely sensor / RTC / auxiliary MCU - to be confirmed) |
| **RF / Clock QFN-20** | `CEH 6297 B8U5Q` | 20-pin QFN on PCB marked `237-3 (LF) 2` near `26` MHz crystal |
| **Board / Unit Label** | `02228-00` / `38726 51033` | Matches FCC ID `IPH-02228` |
| **External Interface** | USB (`091e:0003`) | Used by Garmin WebUpdater / `Updater.exe` (Boot Block mode) |

### Pending Inspection (Under RF Shield / Opposite Side)
- **VHF Transceiver**: Silicon Labs `Si4461` (`Si446x` EZRadioPRO family, confirmed in firmware) + VHF PA stage
- **Debug / Programming Pads**: `JTAG` / `UART` / `BOOT` test points for `STA8088EXG` (in case USB Boot Block rejects unsigned images)

## Firmware & Bootloader Anchors

Extracted payloads are inventoried in [sources.md](sources.md).

### Bootloader (`DC50_210_boot.bin`, region 12)
- `0x00aea8`: `START CODE PROGRAM` handler used over USB (`091e:0003`) in Garmin Boot Block mode to program region `14` (`fw`) from `.rgn` containers.

### Application Firmware (`DC50_270_fw.bin`, region 14, base `0xb0028000`)
- Entry point `0xb0028000`: ARM946E-S vector (`ldr pc, [pc, #8]` -> `0xb0028014`, `mcr p15, 0, ...` CP15 init)
- `0xb0063890` (`file 0x03b890`): `&si446x_smphr` - Silicon Labs `Si446x` VHF transceiver driver semaphore
- `0xb00638a4` (`file 0x03b8a4`): `&si446x_rx_buf_smphr` - `Si446x` RX buffer semaphore
- `0xb006f524` (`file 0x047524`): `btm_cc2567_init_hci_device` - TI `CC2567` ANT+ / Bluetooth HCI initialization
- `0xb008aee0` (`file 0x062ee0`): `&rfc_dc50_fsm_track_smphr` - DC 50 radio tracking FSM semaphore
- GNSS / NVM strings: `[rtc][reset]`, `gnss_time_reset`, `[nvm][flsh]`

### Live USB Protocol Probing & Cynthion Capture (`091e:0003`)
- Verified `UnitID=3872651033`, `ProductID=1696`, `DC50v5 Software Version 2.10`
- Region size query (`pid=980` -> `pid=981` over Bulk IN):
  - Region `12` (`boot` / RAM loader): max `0x2af00` (`175,872` B)
  - Region `14` (`fw`): max `0xc0000` (`786,432` B), protected in XIP app mode (`flag 0x02` -> `pid=75` returns `pid=74`, error `0x0001`)
  - Region `85` (`reg85`): max `0x18000` (`98,304` B)

#### How the Flashing Handshake Was Uncovered with a Cynthion USB Analyzer
When trying to flash region `12` directly from Linux without the exact handshake, the collar disconnected immediately. To see what Garmin `WebUpdater` actually sends on the wire without guessing, we placed a **Great Scott Gadgets Cynthion** (`1d50:615b`) inline as a passive USB 2.0 Full Speed (12 Mbps) analyzer:
- `CONTROL` (USB-C) -> Linux host running **Packetry** (captures raw USB packets to `.pcapng`)
- `TARGET-C` (USB-C) -> Windows VM running Garmin `WebUpdater` (passed through via QEMU `usb-host`)
- `TARGET-A` (USB-A) -> Garmin DC 50 collar

Reassembling the captured `DATA0`/`DATA1` transfers revealed the exact 4-step USB flashing protocol:
1. **Session & Buffer Negotiation** (required before any region write):
   - `OUT pt=0 pid=5` (`Pid_Start_Session`) -> `IN pt=0 pid=6` (`UnitID`)
   - `OUT pt=0 pid=16` -> `IN pt=0 pid=17` returns `max_pkt_size` (`0x400` = `1024` B in app mode, `0x330` = `816` B in Boot Block mode)
2. **Upload Region `12` (RAM Loader / `boot`)**:
   - `OUT pt=20 pid=75` (`u16 = 12`) -> `IN pt=20 pid=74` (`0x0000` = OK)
   - `OUT pt=20 pid=36` (`u32 offset` + `1008` B payload chunks, streamed without per-chunk ACK; send a USB Zero-Length Packet whenever `len(pkt) % 64 == 0`, such as `1024` B transfers)
   - `OUT pt=20 pid=45` (`u16 = 12`) -> collar jumps into SRAM Boot Block (`0x3a000000`, `max_pkt_size = 816` B)
3. **Flash Region `85` (`0x55`) & Region `14` (`0x0e`, `fw`) in Boot Block**:
   - Re-run `pid=5` + `pid=16` (`0x330` = `816` B)
   - `OUT pt=20 pid=75` (`u16 = rid`) -> wait for `IN pt=20 pid=74` (`0x0000` after flash erase, ~5-15 s for region `14`)
   - `OUT pt=20 pid=36` (`u32 offset` + `800` B payload chunks)
   - `OUT pt=20 pid=45` (`u16 = rid`) -> collar finalizes and reboots
4. **Validated on Hardware**: full round-trip `2.70` -> `2.10` downgrade (`DC50_210.rgn`) completed in ~15 s from Linux (`pyusb`) and verified back on `DC50v5 Software Version 2.10`.
5. **Next step**: push a minimal ARM946E-S region `14` payload to dump the primary bootloader (`0xb0000000..0xb0027fff`) over USB.

### Radio Protocol Summary
See [frequencies.md](frequencies.md) for the measured `155.125 MHz` (`625 bps`, 13-byte frame, CRC-24/FlexRay-A) profile and [demod_162m.py](demod_162m.py) (`--dc50`) for the live/offline decoder.
