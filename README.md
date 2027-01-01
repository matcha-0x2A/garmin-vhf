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

Measured with a HackRF One across 3 known GPS positions and verified against `Astro320_460.gcd` (`VA 0x000fbef8` / `CRC-24`):
- **Frequency**: **155.125 MHz** (`155.1248 MHz`, legacy Astro 320 / DC 50 French channel prior to firmware v4.40)
- **Modulation**: 2-FSK, `+/- 3.75 kHz` deviation (`155.1211` / `155.1286 MHz`)
- **Bit rate**: **625 bps** (`2,500 sym/s` sub-symbols forming `625 Hz` `1100` vs `1,250 Hz` `1010` tones)
- **Burst duration**: `172 - 176 ms` every `5.00 s`
- **Frame layout (13 bytes / 104 bits, LSB-first inverted)**:
  - `bytes[0..2]`: frame type (`frame[0] & 0x1f = 0x07`) + 20-bit collar ID
  - `bytes[3..6]` (`r0` little-endian u32): 15-bit latitude `(r0 >> 17) & 0x7FFF` and 17-bit longitude `r0 & 0x1FFFF` (windowed `360 / 2^24` deg semicircles)
  - `bytes[7..9]`: status / motion / battery
  - `bytes[10..12]`: **CRC-24/FlexRay-A** (`0x15d6dcb`, seed `0x243af0` for 13 bytes)
- **Hardware note**: the DC 50 collar (FCC ID `IPH-02228`, HWID `1696`, `Si4461` transceiver) has a **USB port** (`091e:0003`).

## Repository Contents

- [frequencies.md](frequencies.md): Garmin France / EU channel table, RF measurements, PortaPack H4M I2C notes, and `hackrf_sweep` / `hackrf_transfer` commands
- [dc50_hardware.md](dc50_hardware.md): Garmin DC 50 PCB teardown (`STA8088EXG`, `MX25U1635E`, `CC2567`, `SN9B019`), firmware anchors, and the **Cynthion USB analyzer** walkthrough used to capture and decode the `WebUpdater` flashing protocol
- [sources.md](sources.md): official Garmin DC 50 (`2.10` - `2.70`) and Astro 320 (`2.70` - `4.60`) firmware URLs and SHA-256 inventory
- [demod_162m.py](demod_162m.py): Python demodulator (offline `.cs8` replay and `--live` streaming via `hackrf_transfer -r -`, supporting both `1,500 sym/s` collars and `--dc50` `625 bps` + CRC-24)
- [map_server.py](map_server.py) + [templates/index.html](templates/index.html): Flask + Leaflet.js real-time web map server with multi-channel HackRF decoding, SSE updates, RF telemetry, anti-jump filtering, persistent collar database, and CSV track logging
- [requirements.txt](requirements.txt): Python dependencies (`numpy`, `scipy`, `flask`, `Pillow`) for PC tools
- [fetch_osm_bmp.py](fetch_osm_bmp.py): downloads OpenStreetMap tiles and converts them to 24-bit BMP (`/OSM/{z}/{x}/{y}.bmp`) for PortaPack Mayhem
- [android/](android/): Kotlin Android app (`minSdk 26`, `targetSdk 35`), rootless HackRF USB OTG driver, and `osmdroid` map (no Google Play Services)

## Quick Start (PC)

Install Python dependencies:
```sh
pip install -r requirements.txt
```

Live reception on `162.250 MHz` (replace `--ref` with your approximate coordinates):
```sh
python3 demod_162m.py --live --ref 45.0 4.0
```

Live reception on `155.600 MHz`:
```sh
python3 demod_162m.py --live --center-hz 155500000 --target-hz 155600000 --ref 45.0 4.0
```

Live reception on **Garmin DC 50** (`155.125 MHz`, `625 bps` + CRC-24):
```sh
python3 demod_162m.py --live --dc50 --ref 45.0 4.0
```

Replay a saved `.cs8` capture:
```sh
python3 demod_162m.py capture.cs8 --ref 45.0 4.0
```

### Live Web Map Server (`map_server.py`)

Run the Flask + Leaflet web map on `http://localhost:8080`:
```sh
python3 map_server.py --ref 45.0 4.0
```

Replay a `.cs8` capture in real time on the map:
```sh
python3 map_server.py --replay captures/collar_162m_20s.cs8 --profile fr_162_25 --ref 45.0 4.0
```

Available radio profiles (`--profile`):
- `fr_all` (default): simultaneous **155.125 MHz (DC 50) + 155.600 MHz + 162.250 MHz** at `10 MS/s` (center `158.700 MHz`)
- `fr_155`: **155.125 + 155.600 MHz** at `2 MS/s`
- `dc50` / `fr_155_6` / `fr_162_25`: single-channel profiles at `2 MS/s`
- `eu_169`: **Atemos EU 169.4125 - 169.4625 MHz** (enabled when `../garmin-atemos` is present)

Features:
- **Map layers**: IGN Orthophoto (default), OpenStreetMap, OpenTopoMap, and Esri Satellite
- **Collar persistence & clean tracks**: known collar IDs, custom labels, and unified marker/track colors saved in `collars_db.json`; outlier GPS jumps filtered (`--max-jump-m`, default `350 m`); all frames logged to `logs/tracks_YYYY-MM-DD.csv`
- **Live control & RF telemetry**: fixed map by default with single-collar follow mode, live HackRF throughput / dBFS / per-channel SNR readout, and runtime profile or gain (`--lna`, `--vga`, `--amp`) adjustments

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

## In Progress

- **Garmin DC 50 reverse engineering (drawer hardware upgrade)**: repurposing legacy DC 50 collars (`STA8088EXG` + `Si4461` + `CC2567`) - Linux USB flasher validated (`2.70` -> `2.10` via Cynthion-decoded protocol); next step is dumping the primary bootloader (`0xb0000000..0xb0027fff`) and evaluating custom `155.600` / `162.250 MHz` RX + BLE firmware.

## Next Steps

1. **PortaPack H4M -> BLE bridge (`nRF52840`)**: connect a Seeed XIAO nRF52840 (`3V3`, `GND`, `D4/SDA`, `D5/SCL`) to the H4M side expansion port (`JP3`) to stream decoded fixes over BLE (Nordic UART Service) to the GrapheneOS map app.
2. **Standalone BLE pocket receiver (`nRF52840` + `NiceRF RF4463PRO-150`)**: battery-powered `142-175 MHz` receiver without needing the PortaPack.
3. **Multi-collar UI**: channel selector (`155.125` / `155.600` / `162.250` / `169.4xx MHz`), DC 50 mode, and distinct markers/tracks per collar ID (`hdr` / `cid`) in the Android app.
