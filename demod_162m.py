#!/usr/bin/env python3
"""Demodulateur 2-FSK / GFSK (fichier .cs8 et --live HackRF) pour colliers Garmin 162,250 MHz."""

import argparse
import datetime
import subprocess
import sys
from typing import Optional, Tuple

import numpy as np
from scipy import signal

STEP_DEG = 360.0 / (2**24)
DC50_CRC24_POLY = 0x15D6DCB
DC50_CRC24_SEED_13 = 0x243AF0


def _build_crc24_table() -> list[int]:
    """Construit la table CRC-24 reflechie (polynome FlexRay-A 0x15d6dcb)."""
    rev_poly = int(f"{DC50_CRC24_POLY & 0xFFFFFF:024b}"[::-1], 2)
    table = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = ((c >> 1) ^ rev_poly) if (c & 1) else (c >> 1)
        table.append(c & 0xFFFFFF)
    return table


DC50_CRC24_TABLE = _build_crc24_table()


def crc24_dc50(buf: list[int]) -> int:
    c = DC50_CRC24_SEED_13
    for b in buf:
        c = ((c >> 8) ^ DC50_CRC24_TABLE[(c ^ b) & 0xFF]) & 0xFFFFFF
    return c


def resolve_semicircle32(val: int, bits: int, ref_deg: float) -> float:
    ref_sc = round(ref_deg * (1 << 31) / 180.0)
    mask = ((1 << bits) - 1) << 8
    base = ref_sc & (~mask & 0xFFFFFFFF)
    cand = base | ((val << 8) & mask)
    span = 1 << (bits + 8)
    best = min((cand - span, cand, cand + span), key=lambda x: abs(x - ref_sc))
    return best * 180.0 / (1 << 31)


def decode_dc50_burst(b: np.ndarray, fs_d: int, ref: Optional[Tuple[float, float]]) -> Optional[Tuple[bytes, int, float, Optional[Tuple[float, float]]]]:
    """Demodule une rafale Garmin DC 50 (625 bps en 2-tons 625/1250 Hz @ 2500 sym/s, 13 octets, CRC-24)."""
    sos = signal.butter(4, 6000, btype="low", fs=fs_d, output="sos")
    filt = signal.sosfiltfilt(sos, b)
    inst_f = np.angle(filt[1:] * np.conj(filt[:-1])) * (fs_d / (2 * np.pi))
    sos2 = signal.butter(4, 3000, btype="low", fs=fs_d, output="sos")
    f_s = signal.sosfiltfilt(sos2, inst_f)
    pad = min(200, len(f_s) // 4)
    dc_hz = float(np.mean(f_s[pad:-pad])) if len(f_s) > 2 * pad else float(np.mean(f_s))
    f_s = f_s - dc_hz

    sps = fs_d / 2500.0
    step = int(round(sps))
    best_p = max(range(step), key=lambda ph: float(np.mean(np.abs(f_s[ph::step]))))
    syms = "".join("1" if x > 0 else "0" for x in f_s[best_p::step])

    i0 = syms.find("11001100")
    if i0 == -1:
        return None
    body_q = syms[i0:]
    quads = [body_q[k : k + 4] for k in range(0, len(body_q) - 3, 4)]
    bits_raw = "".join("1" if q == "1100" else "0" for q in quads if q in ("1100", "1010"))
    if len(bits_raw) < 101:
        return None

    # 3 bits de fin du preambule 1250 Hz ('1010' -> '0' -> '1' inverse) forment les 3 premiers bits de 0x07
    bits_inv = "111" + "".join("0" if c == "1" else "1" for c in bits_raw[:101])
    bs = [int(bits_inv[i : i + 8][::-1], 2) for i in range(0, 104, 8)]
    if crc24_dc50(bs) != 0:
        return None

    cid = bs[2] | (bs[1] << 8) | ((bs[0] & 0x0F) << 16)
    pos = None
    if ref is not None:
        r0 = bs[3] | (bs[4] << 8) | (bs[5] << 16) | (bs[6] << 24)
        lat = resolve_semicircle32((r0 >> 17) & 0x7FFF, 15, ref[0])
        lon = resolve_semicircle32(r0 & 0x1FFFF, 17, ref[1])
        pos = (lat, lon)
    return bytes(bs), cid, dc_hz, pos


def resolve_coord(val: int, width: int, ref: float) -> float:
    period = (2**width) * STEP_DEG
    k = round((ref - val * STEP_DEG) / period)
    return val * STEP_DEG + k * period


def decode_gps_from_body(body_bits: str, ref_lat: float, ref_lon: float) -> Optional[Tuple[float, float, int]]:
    """Extrait header (octet 0), latitude (bits 8..24) et longitude (bits 25..43)."""
    if len(body_bits) < 44:
        return None
    hdr = int(body_bits[0:8], 2)
    lat_raw = int(body_bits[8:25], 2)
    lon_raw = int(body_bits[25:44], 2)
    lat = resolve_coord(lat_raw, 17, ref_lat)
    lon = resolve_coord(lon_raw, 19, ref_lon)
    return lat, lon, hdr


def demodulate_burst(b: np.ndarray, fs_d: int, baud: float) -> Tuple[str, float]:
    inst_f = np.angle(b[1:] * np.conj(b[:-1])) * fs_d / (2 * np.pi)
    pre_len = min(int(0.02 * fs_d), len(inst_f))
    dc_hz = float(np.mean(inst_f[:pre_len]))
    inst_f_c = inst_f - dc_hz

    sps = fs_d / baud
    best_phase = 0.0
    best_score = -1.0
    for ph in np.linspace(0, sps, 100, endpoint=False):
        idxs = np.round(ph + np.arange(100) * sps).astype(int)
        idxs = idxs[idxs < len(inst_f_c)]
        score = float(np.sum(np.abs(inst_f_c[idxs])))
        if score > best_score:
            best_score = score
            best_phase = ph

    n_bits = int((len(inst_f_c) - best_phase) / sps)
    idxs = np.round(best_phase + np.arange(n_bits) * sps).astype(int)
    bits = "".join("1" if v > 0 else "0" for v in inst_f_c[idxs])
    return bits, dc_hz


def process_decimated_block(
    iq_filt: np.ndarray,
    fs_d: int,
    baud: float,
    ref: Optional[Tuple[float, float]],
    t_offset_s: float = 0.0,
    prev_state: Optional[dict] = None,
    dc50: bool = False,
) -> None:
    amp = np.abs(iq_filt)
    med_amp = float(np.median(amp))
    if dc50:
        # En mode DC 50, lissage 5 ms pour detecter meme des rafales faibles
        win = max(1, int(0.005 * fs_d))
        amp_s = np.convolve(amp, np.ones(win) / win, mode="same")
        med_amp = float(np.median(amp_s))
        thr = med_amp * 1.8
        if thr <= 0 or float(amp_s.max()) < med_amp * 1.9:
            return
        active = np.where(amp_s > thr)[0]
    else:
        thr = max(med_amp * 5.0, float(amp.max()) * 0.25)
        if thr <= 0 or float(amp.max()) < med_amp * 4.0:
            return
        active = np.where(amp > thr)[0]

    if len(active) == 0:
        return

    bursts = []
    start = active[0]
    prev = active[0]
    for idx in active[1:]:
        if idx - prev > 500:  # 5 ms @ 100 kHz
            bursts.append((start, prev))
            start = idx
        prev = idx
    bursts.append((start, prev))

    min_dur, max_dur = (140.0, 200.0) if dc50 else (55.0, 85.0)
    for i, (s, e) in enumerate(bursts):
        dur_ms = (e - s + 1) / fs_d * 1000.0
        # Ignore les rafales tronquees sur les bords en mode streaming
        if dur_ms < min_dur or dur_ms > max_dur:
            continue
        t_abs = t_offset_s + s / fs_d
        if prev_state is not None and abs(t_abs - prev_state.get("last_t", -99.0)) < 0.5:
            continue

        pad_s = max(0, s - int(0.003 * fs_d)) if dc50 else s
        pad_e = min(len(iq_filt), e + int(0.003 * fs_d) + 1) if dc50 else (e + 1)
        b = iq_filt[pad_s:pad_e]

        if dc50:
            res = decode_dc50_burst(b, fs_d, ref)
            if res is None:
                continue
            if prev_state is not None:
                prev_state["last_t"] = t_abs
            raw_bytes, cid, dc_hz, pos_ll = res
            hx = raw_bytes.hex(" ")
            gps_str = f" | cid=0x{cid:05x}"
            if pos_ll is not None:
                gps_str += f" | pos={pos_ll[0]:.6f}, {pos_ll[1]:.6f}"
        else:
            bits, dc_hz = demodulate_burst(b, fs_d, baud)
            pos = bits.find("10110100", 16)  # sync 0xB4
            if pos == -1:
                continue
            if prev_state is not None:
                prev_state["last_t"] = t_abs
            body = bits[pos + 8 :]
            nbytes = len(body) // 8
            hx = bytes(int(body[j * 8 : (j + 1) * 8], 2) for j in range(nbytes)).hex(" ")
            gps_str = ""
            if ref is not None:
                decoded = decode_gps_from_body(body, ref[0], ref[1])
                if decoded is not None:
                    lat, lon, hdr = decoded
                    gps_str = f" | hdr=0x{hdr:02x} | pos={lat:.6f}, {lon:.6f}"

        ts = datetime.datetime.now().strftime("%H:%M:%S")
        print(
            f"[{ts}] t={t_abs:6.3f}s | dur={dur_ms:.2f}ms | off={dc_hz:+.0f}Hz | {hx}{gps_str}",
            flush=True,
        )


def run_file(
    path: str,
    center_hz: float,
    target_hz: float,
    fs: int,
    baud: float,
    ref: Optional[Tuple[float, float]],
    dc50: bool = False,
) -> None:
    raw = np.fromfile(path, dtype=np.int8)
    iq = raw[0::2].astype(np.float32) + 1j * raw[1::2].astype(np.float32)
    offset_hz = target_hz - center_hz
    t = np.arange(len(iq), dtype=np.float64) / fs
    iq_shifted = iq * np.exp(-2j * np.pi * offset_hz * t)

    decim = 20
    fs_d = fs // decim
    taps = signal.firwin(201, 10_000, fs=fs)
    iq_filt = signal.lfilter(taps, 1.0, iq_shifted)[::decim]
    process_decimated_block(iq_filt, fs_d, baud, ref, t_offset_s=0.0, prev_state={}, dc50=dc50)


def run_live(
    center_hz: float,
    target_hz: float,
    fs: int,
    baud: float,
    lna: int,
    vga: int,
    ref: Optional[Tuple[float, float]],
    dc50: bool = False,
) -> None:
    cmd = [
        "hackrf_transfer",
        "-r", "-",
        "-f", str(int(center_hz)),
        "-s", str(int(fs)),
        "-l", str(lna),
        "-g", str(vga),
        "-a", "0",
    ]
    print(f"Demarrage ecoute live sur {target_hz/1e6:.4f} MHz (Ctrl+C pour arreter)...", flush=True)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    decim = 20
    fs_d = fs // decim  # 100 kHz
    taps = signal.firwin(201, 10_000, fs=fs)
    zi = signal.lfilter_zi(taps, 1.0) * 0.0

    chunk_samples = fs // 2  # 0.5 s = 1M samples = 2 MB
    chunk_bytes = chunk_samples * 2
    offset_hz = target_hz - center_hz
    phase_idx = 0
    overlap_d = np.zeros(0, dtype=np.complex64)
    keep_overlap = int((0.25 if dc50 else 0.12) * fs_d)
    prev_state: dict = {}

    try:
        while True:
            buf = proc.stdout.read(chunk_bytes)
            if not buf or len(buf) < 4:
                break
            n_even = (len(buf) // 2) * 2
            raw = np.frombuffer(buf[:n_even], dtype=np.int8)
            iq = raw[0::2].astype(np.float32) + 1j * raw[1::2].astype(np.float32)

            t = (np.arange(len(iq), dtype=np.float64) + phase_idx) / fs
            phase_idx += len(iq)
            iq_shifted = iq * np.exp(-2j * np.pi * offset_hz * t)

            iq_f, zi = signal.lfilter(taps, 1.0, iq_shifted, zi=zi)
            iq_d = iq_f[::decim]

            combined = np.concatenate([overlap_d, iq_d])
            t_off = (phase_idx - len(iq)) / fs - len(overlap_d) / fs_d
            process_decimated_block(combined, fs_d, baud, ref, t_offset_s=max(0.0, t_off), prev_state=prev_state, dc50=dc50)
            overlap_d = combined[-keep_overlap:]
    except KeyboardInterrupt:
        pass
    finally:
        proc.terminate()
        proc.wait()
        print("\nEcoute live arretee.", flush=True)


def main() -> None:
    p = argparse.ArgumentParser(description="Demodulateur 2-FSK Garmin 155/162 MHz (.cs8 ou --live)")
    p.add_argument("iq_file", nargs="?", help="Fichier IQ .cs8 (omettre avec --live)")
    p.add_argument("--live", action="store_true", help="Ecoute temps reel via hackrf_transfer")
    p.add_argument("--dc50", action="store_true", help="Mode Garmin DC 50 (155.125 MHz, 625 bps, 13 octets, CRC-24)")
    p.add_argument("--center-hz", type=float, default=None)
    p.add_argument("--target-hz", type=float, default=None)
    p.add_argument("--sample-rate", type=int, default=2_000_000)
    p.add_argument("--baud", type=float, default=1500.0)
    p.add_argument("--lna", type=int, default=16, help="Gain LNA HackRF (live)")
    p.add_argument("--vga", type=int, default=16, help="Gain VGA HackRF (live)")
    p.add_argument("--ref", nargs=2, type=float, metavar=("LAT", "LON"), help="Position de reference pour resoudre lat/lon")
    args = p.parse_args()

    center_hz = args.center_hz if args.center_hz is not None else (155_000_000.0 if args.dc50 else 162_150_000.0)
    target_hz = args.target_hz if args.target_hz is not None else (155_125_000.0 if args.dc50 else 162_250_000.0)
    ref = (args.ref[0], args.ref[1]) if args.ref else None
    if args.live:
        run_live(center_hz, target_hz, args.sample_rate, args.baud, args.lna, args.vga, ref, dc50=args.dc50)
    elif args.iq_file:
        run_file(args.iq_file, center_hz, target_hz, args.sample_rate, args.baud, ref, dc50=args.dc50)
    else:
        p.error("Specifiez un fichier .cs8 ou --live")


if __name__ == "__main__":
    main()
