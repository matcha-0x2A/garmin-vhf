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
- **Structure de trame (101 bits apres preambule `1 250 Hz` de ~8 ms)** :
  - `bits 0..15` : en-tete fixe (`11111111 01011111`)
  - `bits 16..27` : champ de position 1 (varie entre Pos 1, Pos 2 et Pos 3)
  - `bits 28..38` : bits fixes (`10110010101`)
  - `bits 39..44` : champ de position 2 (`+6` puis `+33` en LSB-first, coherent avec la variation de latitude)
  - `bits 45..55` : bits fixes (`000101110001`)
  - `bits 56..63` : statut / mouvement (`11011000` / `11101000` en mouvement, `10000000` a l'arret)
  - `bits 64..77` : bits fixes (`10000011001111`)
  - `bits 78..79` : compteur roulant 2 bits (`01`, `10`, `00`)
  - `bits 80..100` : CRC-16 + fin de trame
- **Note materielle** : le collier DC 50 dispose d'un **port USB** (utile pour diagnostic / mise a jour / analyse firmware).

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
