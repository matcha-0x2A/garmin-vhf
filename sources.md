# Firmware Sources

Official Garmin firmware containers used for offline protocol and hardware verification (not stored in this Git repository). See [dc50_hardware.md](dc50_hardware.md) for PCB components and firmware reverse-engineering anchors.

## Download URLs

| Device | Version(s) | Source URL |
|---|---|---|
| Garmin DC 50 (`HWID 1696`, `006-B1696-00`) | `2.70` | `https://download.garmin.com/software/DC50_270.rgn` |
| Garmin DC 50 (`2.10` - `2.70`) | `2.10`, `2.20`, `2.30`, `2.40`, `2.50`, `2.60`, `2.70` | `https://archive.org/download/garmin_perry_archive/astro_alpha.7z` |
| Garmin Astro 320 (`HWID 1339`) | `4.60` | `https://download.garmin.com/software/Astro320_460.gcd` |
| Garmin Astro 320 (`2.70` - `4.50`) | `2.70` - `4.50` | `https://archive.org/download/garmin_perry_archive/astro_alpha.7z` |

## Extracted Payloads Reference (SHA-256 prefix)

### Garmin DC 50 (`.rgn` -> region 12 `boot`, region 14 `fw`, region 85 `reg85`)
- `DC50_210.rgn` (`676,698 B`): `boot=3b0d953eac20` (`125,184 B`), `fw=b1d281175b7e` (`482,816 B`), `reg85=ad746500b545` (`68,608 B`)
- `DC50_220.rgn` (`609,114 B`): `boot=e7f1126b7a15` (`57,600 B`), `fw=d784e8fad127` (`482,816 B`)
- `DC50_230.rgn` (`609,114 B`): `boot=1e83305cde1b` (`57,600 B`), `fw=35e0d69e9554` (`482,816 B`)
- `DC50_240.rgn` (`609,370 B`): `boot=d428f898330b` (`57,600 B`), `fw=03e2c373e3d7` (`483,072 B`)
- `DC50_250.rgn` (`709,210 B`): `boot=e8c92db22db8` (`142,592 B`), `fw=cde87a1ea6b9` (`497,920 B`)
- `DC50_260.rgn` (`709,210 B`): `boot=d0b11cf196aa` (`142,592 B`), `fw=9ae3f6137e6a` (`497,920 B`)
- `DC50_270.rgn` (`709,722 B`): `boot=ce59fe58af7a` (`142,848 B`), `fw=a728ebe5afce` (`498,176 B`)

### Garmin Astro 320 (`.gcd` -> region 701 `fw`)
- `Astro320_460.gcd`: `fw=962fd5ed33aa` (`7,049,472 B`)
- Earlier `2.70` - `4.50` images also archived locally from `astro_alpha.7z`.
