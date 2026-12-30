# Frequences Garmin VHF (France / Europe)

## Bandes et canaux connus

### France (versions "F")
- **155,125 MHz** : ancien canal VHF France (Garmin Astro 320 / DC 50 avant firmware v4.40)
- **155,600 MHz** : canal VHF France (T5 / TT15 / Alpha selon version)
- **162,250 MHz** : canal VHF France (confirme par mesure directe au HackRF ci-dessous)
- **169,4125 - 169,4625 MHz** : bande 169 MHz (egalement utilisee par les versions EU / Atemos)

> Note : les manuels Garmin Alpha T 20 / TT 25 mentionnent les plages VHF `154,40 - 162,25 MHz` et `169,40 - 169,475 MHz` selon les profils regionaux.

### Europe (versions "EU" / Atemos K5, KT15)
5 canaux espaces de 12,5 kHz (profil Atemos 2500, documente dans `garmin-atemos/docs/radio.md`) :
- **169,4125 MHz**
- **169,4250 MHz**
- **169,4375 MHz**
- **169,4500 MHz**
- **169,4625 MHz**

Parametres radio du profil Atemos 169 MHz (`garmin-atemos`) :
- Modulation : 2-GFSK
- Debit : 2 500 symbols/s
- Deviation nominale : +/- 1 116 Hz
- Duree de trame ordinaire : ~41,6 ms (104 symboles), cycle de 2,5 s

---

## Mesures reelles au HackRF One (colliers personnels)

### Collier 1 - 162,250 MHz
Capture realisee le 2026-12-28 avec `hackrf_sweep` (150-172 MHz) puis `hackrf_transfer` (`-f 162150000 -s 2000000 -l 8 -g 8 -a 0`) :

- **Frequence centrale mesuree** : **162,250 MHz** (`162,2502 MHz`, soit ~+1,2 ppm)
- **Cadence** : 1 rafale toutes les **2,50 s** (`2,499 - 2,500 s` mesures)
- **Duree de rafale** : **67,93 ms** (~100-102 symboles)
- **Modulation observee** : **2-FSK / GFSK**
- **Debit symbole mesure** : **1 500 symbols/s**
- **Pics FSK mesures** : `162,2478 MHz` et `162,2523 MHz` (deviation d'environ **+/- 2,25 kHz**)
- **Structure observee** : preambule alterne (`010101...`, 24+ bits) + synchro `0xB4` + `hdr=0xa9`

### Collier 2 - 155,600 MHz
Capture realisee le 2026-12-28 avec `hackrf_sweep` puis `hackrf_transfer` (`-f 155500000 -s 2000000 -l 8 -g 8 -a 0`) :

- **Frequence centrale mesuree** : **155,600 MHz** (`155,5985 MHz` au sweep, `-2 Hz` d'offset residuel)
- **Cadence** : 1 rafale toutes les **5,00 s**
- **Duree de rafale** : **67,91 ms**
- **Modulation / debit** : identique (**2-FSK / GFSK**, **1 500 symbols/s**, synchro `0xB4`, `hdr=0x8a`)

### Collier 3 - Garmin DC 50 (155,125 MHz)
Captures realisees le 2026-12-30 sur 3 positions GPS connues (`dc50_155m*.cs8`, `-f 155000000 -s 2000000`) :

- **Frequence centrale mesuree** : **155,125 MHz** (`155,1248 MHz`, pics FSK a `155,1211` et `155,1286 MHz`, soit **+/- 3,75 kHz**)
- **Cadence** : 1 rafale toutes les **5,00 s**
- **Duree de rafale** : **172 - 173 ms**
- **Modulation / debit** : **2-FSK**, sous-symboles a `2 500 sym/s` formant deux tons `625 Hz` (`1100`) / `1 250 Hz` (`1010`), soit **625 bits/s** utiles
- **Structure de trame (13 octets / 104 bits, LSB-first inverses, verifiee sur `Astro320_460.gcd`)** :
  - `bytes[0..2]` : type de trame (`frame[0] & 0x1f = 0x07`) + ID collier 20 bits (les 3 premiers bits de `0x07` proviennent des 3 derniers `1010` du preambule `1 250 Hz`)
  - `bytes[3..6]` (`r0` little-endian 32 bits) :
    - Latitude (`15 bits`) : `(r0 >> 17) & 0x7FFF` (resolution `360° / 2^24`, fenetree autour de `--ref`)
    - Longitude (`17 bits`) : `r0 & 0x1FFFF` (resolution `360° / 2^24`, fenetree autour de `--ref`)
  - `bytes[7..9]` : statut / mouvement / batterie
  - `bytes[10..12]` : **CRC-24/FlexRay-A** (`0x15d6dcb`, graine `0x243af0` pour 13 octets)
- **Note materielle** : FCC ID `IPH-02228`, HWID `1696` (`DC50v5`), transceiver **`Si4461`**, port USB (`091e:0003`).
- **Sources firmware de reference** :
  - Astro 320 v4.60 : `https://download.garmin.com/software/Astro320_460.gcd` (image ARM `VA 0x00050000`, decodeur 13 octets `VA 0x000fbef8`, CRC-24 `VA 0x001f87bc`)

## Commandes utiles (HackRF)

Balayage large bande (150 - 172 MHz, pas 12,5 kHz) :
```sh
timeout 10 hackrf_sweep -f 150:172 -w 12500 -l 24 -g 24 -a 0 > sweep.csv
```

Capture IQ ciblee autour de 162,250 MHz (decalage +100 kHz pour eviter le pic DC) :
```sh
hackrf_transfer -r collar_162m.cs8 -f 162150000 -s 2000000 -n 12000000 -l 8 -g 8 -a 0
```

## Notes materielles (PortaPack H4M + XIAO nRF52840)

- **Port d'extension PortaPack H4M (`JP3`)** : logique **3,3 V** uniquement (`3V3`, `GND`, `SDA`, `SCL`).
- **Cablage vers Seeed XIAO nRF52840** :
  - `H4M 3V3` <-> `XIAO 3V3`
  - `H4M GND` <-> `XIAO GND`
  - `H4M SDA` <-> `XIAO D4 (P0.04 / SDA)`
  - `H4M SCL` <-> `XIAO D5 (P0.05 / SCL)`
- **Antennes VHF** : connecteur **SMA male** cote antenne (pour se visser sur les embases SMA femelle des centrales/pigtails RG316), accorde sur `150 - 170 MHz` (ex. antennes souples Garmin Alpha/Astro ou `Nagoya NA-771 SMA-Male`).
