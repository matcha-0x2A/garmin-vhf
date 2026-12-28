# garmin-vhf

Outils PC (Python + HackRF) et application Android (GrapheneOS + HackRF USB OTG + carte OpenStreetMap) pour la reception et le decodage en temps reel des colliers GPS Garmin VHF (France / Europe).

## Reference et credits

Ce projet s'appuie sur les travaux de reverse engineering du depot original :
- **Projet original** : [spicemank/garmin-atemos](https://github.com/spicemank/garmin-atemos) (reverse engineering du protocole Garmin Atemos K5/KT15 sur la bande EU 169 MHz, a 2 500 sym/s, et decodage des coordonnees GPS en *semicircles* fenetres).

`garmin-vhf` etend ces travaux aux **canaux VHF France (`155,600 MHz` et `162,250 MHz`)** qui utilisent un profil radio a **1 500 sym/s** (`0xB4` comme mot de synchro) tout en conservant le meme encodage de coordonnees GPS.

## Caracteristiques mesurees (colliers France)

Mesures realisees au HackRF One sur deux colliers distincts :
- **Frequences** : **155,600 MHz** et **162,250 MHz**
- **Modulation** : 2-FSK / GFSK, deviation `+/- 2,25 kHz`
- **Debit symbole** : **1 500 symbols/s**
- **Duree de rafale** : `67,9 ms` (fenetre TDMA de `75 ms` dans un slot de `125 ms`)
- **Cadence** : `2,50 s` ou `5,00 s` selon la configuration du collier
- **Structure de trame** : preambule alterne (`010101...`, 24+ bits) + synchro `0xB4` + `hdr` (octet 0, ex. `0xa9` ou `0x8a`) + `lat` (17 bits) + `lon` (19 bits) + statut / controle

## Contenu du depot

- [frequencies.md](frequencies.md) : tableau des frequences Garmin France / EU, mesures RF et commandes `hackrf_sweep` / `hackrf_transfer`
- [demod_162m.py](demod_162m.py) : demodulateur Python (relecture `.cs8` et ecoute `--live` via `hackrf_transfer -r -`)
- [android/](android/) : application Android Kotlin (`minSdk 26`, cible `35`), pilote USB HackRF sans root, carte `osmdroid` sans Google Play Services

## Utilisation rapide (PC)

Ecoute en direct sur `162,250 MHz` (remplacer `--ref` par votre position approximative) :
```sh
python3 demod_162m.py --live --ref 45.0 4.0
```

Ecoute en direct sur `155,600 MHz` :
```sh
python3 demod_162m.py --live --center-hz 155500000 --target-hz 155600000 --ref 45.0 4.0
```

Relecture d'une capture `.cs8` :
```sh
python3 demod_162m.py capture.cs8 --ref 45.0 4.0
```

## Application Android (Obtainium / GrapheneOS)

1. Dans **Obtainium**, ajoutez ce depot : `https://github.com/matcha-0x2A/garmin-vhf`
2. Installez l'APK depuis la derniere [Release GitHub](https://github.com/matcha-0x2A/garmin-vhf/releases).
3. Passez votre PortaPack (si applicable) en **mode HackRF**, branchez-le en USB-C OTG sur le telephone, puis appuyez sur **Demarrer RX (HackRF USB)**.
