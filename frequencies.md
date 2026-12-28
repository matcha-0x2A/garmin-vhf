# Frequences Garmin VHF (France / Europe)

## Bandes et canaux connus

### France (versions "F")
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

## Mesure reelle au HackRF One (collier personnel)

Capture realisee le 2026-12-28 avec `hackrf_sweep` (150-172 MHz) puis `hackrf_transfer` (`-f 162150000 -s 2000000 -l 8 -g 8 -a 0`) :

- **Frequence centrale mesuree** : **162,250 MHz** (`162,2502 MHz`, soit ~+1,2 ppm)
- **Cadence** : 1 rafale toutes les **2,50 s** (`2,499 - 2,500 s` mesures)
- **Duree de rafale** : **67,93 ms** (~100-102 symboles)
- **Modulation observee** : **2-FSK / GFSK**
- **Debit symbole mesure** : **1 500 symbols/s**
- **Pics FSK mesures** : `162,2478 MHz` et `162,2523 MHz` (deviation d'environ **+/- 2,25 kHz**)
- **Structure observee** : preambule alterne (`010101...`, 24+ bits) + synchro candidate `0xB4` (suivie de ~65 bits)

## Commandes utiles (HackRF)

Balayage large bande (150 - 172 MHz, pas 12,5 kHz) :
```sh
timeout 10 hackrf_sweep -f 150:172 -w 12500 -l 24 -g 24 -a 0 > sweep.csv
```

Capture IQ ciblee autour de 162,250 MHz (decalage +100 kHz pour eviter le pic DC) :
```sh
hackrf_transfer -r collar_162m.cs8 -f 162150000 -s 2000000 -n 12000000 -l 8 -g 8 -a 0
```
