# garmin-vhf

PC tools (Python + HackRF), PortaPack Mayhem live decoder + offline OSM map, and an Android app (GrapheneOS + HackRF USB OTG + OpenStreetMap) for live reception and tracking of Garmin VHF GPS dog collars (France / Europe).

## Reference and Credits

This project builds on the reverse-engineering work from the original repository:
- **Upstream reference**: [spicemank/garmin-atemos](https://github.com/spicemank/garmin-atemos) (protocol reverse engineering for Garmin Atemos K5/KT15 on the EU 169 MHz band at 2,500 sym/s, including windowed semicircle GPS coordinate decoding).

`garmin-vhf` extends those findings to the **French VHF channels (`155.600 MHz` and `162.250 MHz`)**, which use a **1,500 sym/s** radio profile (`0xB4` sync word) while keeping the same windowed semicircle coordinate encoding.

## Measured Radio Profile (French Collars)

Measured with a HackRF One across two separate collars:
- **Frequencies**: **155.600 MHz** and **162.250 MHz**
- **Modulation**: 2-FSK / GFSK, `+/- 2.25 kHz` deviation
- **Symbol rate**: **1,500 symbols/s**
- **Burst duration**: `67.9 ms` (fits inside the `75 ms` telemetry window of a `125 ms` TDMA slot)
- **Update rate**: `2.50 s` or `5.00 s` depending on collar configuration
- **Frame layout**: alternating preamble (`010101...`, 24+ bits) + sync `0xB4` + `hdr` (byte 0, e.g. `0xa9` or `0x8a`) + `lat` (17 bits) + `lon` (19 bits) + status / checksum

## Legacy Garmin DC 50 Profile (`155.125 MHz`)

Measured with a HackRF One across 3 known GPS positions:
- **Frequency**: **155.125 MHz** (`155.1248 MHz`, legacy Astro 320 / DC 50 French channel prior to firmware v4.40)
- **Modulation**: 2-FSK, `+/- 3.75 kHz` deviation (`155.1211` / `155.1286 MHz`)
- **Bit rate**: **625 bps** (`2,500 sym/s` sub-symbols forming `625 Hz` `1100` vs `1,250 Hz` `1010` tones)
- **Burst duration**: `172 - 173 ms` every `5.00 s`
- **Frame layout (101 bits after ~8 ms `1,250 Hz` preamble)**:
  - `bits 0..15`: fixed header (`11111111 01011111`)
  - `bits 16..27` and `bits 39..44`: position fields (isolated across 3 known fixes; uses a custom Astro/DC 50 bit mapping/whitening)
  - `bits 56..63`: motion/status byte (`0xd8` / `0xe8` moving, `0x80` stationary)
  - `bits 78..79`: 2-bit rolling counter
  - `bits 80..100`: CRC-16 + frame tail
- **Hardware note**: the DC 50 collar has a **USB port** (can be used for firmware/USB inspection if full coordinate un-scrambling is pursued later).

## Repository Contents

- [frequencies.md](frequencies.md): Garmin France / EU channel table, RF measurements, PortaPack H4M I2C notes, and `hackrf_sweep` / `hackrf_transfer` commands
- [demod_162m.py](demod_162m.py): Python demodulator (offline `.cs8` replay and `--live` streaming via `hackrf_transfer -r -`)
- [fetch_osm_bmp.py](fetch_osm_bmp.py): downloads OpenStreetMap tiles and converts them to 24-bit BMP (`/OSM/{z}/{x}/{y}.bmp`) for PortaPack Mayhem
- [android/](android/): Kotlin Android app (`minSdk 26`, `targetSdk 35`), rootless HackRF USB OTG driver, and `osmdroid` map (no Google Play Services)

## Quick Start (PC)

Live reception on `162.250 MHz` (replace `--ref` with your approximate coordinates):
```sh
python3 demod_162m.py --live --ref 45.0 4.0
```

Live reception on `155.600 MHz`:
```sh
python3 demod_162m.py --live --center-hz 155500000 --target-hz 155600000 --ref 45.0 4.0
```

Replay a saved `.cs8` capture:
```sh
python3 demod_162m.py capture.cs8 --ref 45.0 4.0
```

## PortaPack Mayhem (Standalone Live Decoder + Offline OSM Map)

A standalone Mayhem external app (`garmin_rx.ppma`) was built on top of `proc_fsk_rx` (`24 kHz` decimated rate, `16` samples/symbol = `1,500 sym/s`) with two firmware fixes in the local `mayhem-firmware` tree:
1. `proc_fsk_rx.cpp`: mask preamble comparison to `NUM_PREAMBLE_BYTE` (16-bit `0x5555`), slide bit-by-bit for 1-byte sync (`0xB4`), and remove the premature 4-call timeout / wideband power gate.
2. `ui_geomap.cpp`: focus `geomap` instead of read-only `geopos` in `GeoMapView::focus()` when in `DISPLAY` mode so the rotary encoder zooms immediately.

### Offline OSM Tiles for PortaPack (`/OSM/`)
Mayhem requires `/OSM/0/0/0.bmp` to enable OSM mode and continuous zoom levels (`1..19`) with no gaps (otherwise `set_osm_max_zoom()` resets to zoom `0`). Generate tiles for your area:
```sh
python3 fetch_osm_bmp.py 45.0 4.0 /path/to/sdcard/OSM
```

## Android App (Obtainium / GrapheneOS)

1. In **Obtainium**, add this repository URL: `https://github.com/matcha-0x2A/garmin-vhf`
2. Install the APK from the latest [GitHub Release](https://github.com/matcha-0x2A/garmin-vhf/releases).
3. Switch your PortaPack (if used) to **HackRF mode**, plug it into the phone via USB-C OTG, and tap **Demarrer RX (HackRF USB)**.

## Next Steps

1. **PortaPack H4M -> BLE bridge (`nRF52840`)**: connect a Seeed XIAO nRF52840 (`3V3`, `GND`, `D4/SDA`, `D5/SCL`) to the H4M side expansion port (`JP3`) to stream decoded fixes over BLE (Nordic UART Service) to the GrapheneOS map app.
2. **Standalone BLE pocket receiver (`nRF52840` + `NiceRF RF4463PRO-150`)**: battery-powered `142-175 MHz` receiver without needing the PortaPack.
3. **Multi-collar UI**: channel selector (`155.600` / `162.250` / `169.4xx MHz`) and distinct markers/tracks per collar ID (`hdr`) in the Android app.
4. **DC 50 coordinate un-scrambling (optional)**: inspect DC 50 firmware via its USB port to resolve the exact bit-level coordinate mapping on `155.125 MHz`.
