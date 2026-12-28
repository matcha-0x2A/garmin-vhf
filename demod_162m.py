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
) -> None:
    amp = np.abs(iq_filt)
    med_amp = float(np.median(amp))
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

    for i, (s, e) in enumerate(bursts):
        dur_ms = (e - s + 1) / fs_d * 1000.0
        # Ignore les rafales tronquees sur les bords en mode streaming
        if dur_ms < 55.0 or dur_ms > 85.0:
            continue
        t_abs = t_offset_s + s / fs_d
        if prev_state is not None and abs(t_abs - prev_state.get("last_t", -99.0)) < 0.5:
            continue
        if prev_state is not None:
            prev_state["last_t"] = t_abs

        b = iq_filt[s : e + 1]
        bits, dc_hz = demodulate_burst(b, fs_d, baud)
        pos = bits.find("10110100", 16)  # sync 0xB4
        if pos == -1:
            continue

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
    process_decimated_block(iq_filt, fs_d, baud, ref, t_offset_s=0.0, prev_state={})


def run_live(
    center_hz: float,
    target_hz: float,
    fs: int,
    baud: float,
    lna: int,
    vga: int,
    ref: Optional[Tuple[float, float]],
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
    keep_overlap = int(0.12 * fs_d)  # 120 ms overlap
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
            process_decimated_block(combined, fs_d, baud, ref, t_offset_s=max(0.0, t_off), prev_state=prev_state)
            overlap_d = combined[-keep_overlap:]
    except KeyboardInterrupt:
        pass
    finally:
        proc.terminate()
        proc.wait()
        print("\nEcoute live arretee.", flush=True)


def main() -> None:
    p = argparse.ArgumentParser(description="Demodulateur 2-FSK Garmin 162.250 MHz (.cs8 ou --live)")
    p.add_argument("iq_file", nargs="?", help="Fichier IQ .cs8 (omettre avec --live)")
    p.add_argument("--live", action="store_true", help="Ecoute temps reel via hackrf_transfer")
    p.add_argument("--center-hz", type=float, default=162_150_000)
    p.add_argument("--target-hz", type=float, default=162_250_000)
    p.add_argument("--sample-rate", type=int, default=2_000_000)
    p.add_argument("--baud", type=float, default=1500.0)
    p.add_argument("--lna", type=int, default=16, help="Gain LNA HackRF (live)")
    p.add_argument("--vga", type=int, default=16, help="Gain VGA HackRF (live)")
    p.add_argument("--ref", nargs=2, type=float, metavar=("LAT", "LON"), help="Position de reference pour resoudre lat/lon")
    args = p.parse_args()

    ref = (args.ref[0], args.ref[1]) if args.ref else None
    if args.live:
        run_live(args.center_hz, args.target_hz, args.sample_rate, args.baud, args.lna, args.vga, ref)
    elif args.iq_file:
        run_file(args.iq_file, args.center_hz, args.target_hz, args.sample_rate, args.baud, ref)
    else:
        p.error("Specifiez un fichier .cs8 ou --live")


if __name__ == "__main__":
    main()
