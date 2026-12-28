# garmin-vhf

PC tools (Python + HackRF) and an Android app (GrapheneOS + HackRF USB OTG + OpenStreetMap) for live reception, demodulation, and tracking of Garmin VHF GPS dog collars (France / Europe).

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

## Repository Contents

- [frequencies.md](frequencies.md): Garmin France / EU channel table, RF measurements, and `hackrf_sweep` / `hackrf_transfer` commands
- [demod_162m.py](demod_162m.py): Python demodulator (offline `.cs8` replay and `--live` streaming via `hackrf_transfer -r -`)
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

## Android App (Obtainium / GrapheneOS)

1. In **Obtainium**, add this repository URL: `https://github.com/matcha-0x2A/garmin-vhf`
2. Install the APK from the latest [GitHub Release](https://github.com/matcha-0x2A/garmin-vhf/releases).
3. Switch your PortaPack (if used) to **HackRF mode**, plug it into the phone via USB-C OTG, and tap **Demarrer RX (HackRF USB)**.

## Next Steps

1. **USB RTL-SDR support** (`RTL2832U` V3/V4 over USB-C OTG): replace/complement the HackRF USB source in the Android app so field testing works with a compact ~30 EUR dongle.
2. **Standalone BLE receiver (`nRF52840` + `NiceRF RF4463PRO-150`)**: battery-powered VHF receiver tuned to `142-175 MHz` (`155.600` / `162.250 MHz`) pushing decoded frames over BLE (Nordic UART Service) to the Android map app.
3. **Multi-collar UI**: channel selector (`155.600` / `162.250` / `169.4xx MHz`) and distinct markers/tracks per collar ID (`hdr`).
