#!/usr/bin/env python3
"""Serveur web Python + HackRF pour afficher en direct les colliers Garmin sur une carte."""

import argparse
import collections
import csv
import datetime
import json
import math
import os
import queue
import signal as py_signal
import subprocess
import sys
import threading
import time
from typing import Any, Optional

import numpy as np
from flask import Flask, Response, jsonify, render_template, request
from scipy import signal

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import demod_162m  # noqa: E402

ATEMOS_DIR = os.path.abspath(os.path.join(HERE, "..", "garmin-atemos"))
HAS_ATEMOS = os.path.isdir(os.path.join(ATEMOS_DIR, "atemos"))
if HAS_ATEMOS and ATEMOS_DIR not in sys.path:
    sys.path.insert(0, ATEMOS_DIR)

if HAS_ATEMOS:
    try:
        from atemos.receiver import StreamingDecoder as AtemosStreamingDecoder
    except Exception:
        HAS_ATEMOS = False


DB_PATH = os.path.join(HERE, "collars_db.json")
LOGS_DIR = os.path.join(HERE, "logs")

PROFILES: dict[str, dict[str, Any]] = {
    "fr_all": {
        "label": "France Multi-Canal (155.125 + 155.600 + 162.250 MHz)",
        "center_hz": 158_700_000,
        "sample_rate": 10_000_000,
        "channels": [
            {"name": "DC50 155.125", "freq_hz": 155_125_000, "mode": "dc50", "baud": 2500.0},
            {"name": "FR 155.600", "freq_hz": 155_600_000, "mode": "fsk1500", "baud": 1500.0},
            {"name": "FR 162.250", "freq_hz": 162_250_000, "mode": "fsk1500", "baud": 1500.0},
        ],
    },
    "fr_155": {
        "label": "155 MHz (155.125 DC50 + 155.600 MHz)",
        "center_hz": 155_350_000,
        "sample_rate": 2_000_000,
        "channels": [
            {"name": "DC50 155.125", "freq_hz": 155_125_000, "mode": "dc50", "baud": 2500.0},
            {"name": "FR 155.600", "freq_hz": 155_600_000, "mode": "fsk1500", "baud": 1500.0},
        ],
    },
    "dc50": {
        "label": "155.125 MHz (DC 50 seul)",
        "center_hz": 155_000_000,
        "sample_rate": 2_000_000,
        "channels": [
            {"name": "DC50 155.125", "freq_hz": 155_125_000, "mode": "dc50", "baud": 2500.0},
        ],
    },
    "fr_155_6": {
        "label": "155.600 MHz (Alpha/T5 seul)",
        "center_hz": 155_500_000,
        "sample_rate": 2_000_000,
        "channels": [
            {"name": "FR 155.600", "freq_hz": 155_600_000, "mode": "fsk1500", "baud": 1500.0},
        ],
    },
    "fr_162_25": {
        "label": "162.250 MHz (Alpha/T5 seul)",
        "center_hz": 162_150_000,
        "sample_rate": 2_000_000,
        "channels": [
            {"name": "FR 162.250", "freq_hz": 162_250_000, "mode": "fsk1500", "baud": 1500.0},
        ],
    },
}

if HAS_ATEMOS:
    PROFILES["eu_169"] = {
        "label": "Atemos EU 169 MHz (169.4125 - 169.4625 MHz)",
        "center_hz": 169_400_000,
        "sample_rate": 2_000_000,
        "channels": [
            {"name": "Atemos 169", "freq_hz": 169_437_500, "mode": "atemos", "baud": 2500.0},
        ],
    }

PALETTE = [
    "#ff4d4f",
    "#1890ff",
    "#52c41a",
    "#faad14",
    "#eb2f96",
    "#13c2c2",
    "#722ed1",
    "#fa8c16",
]


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance geodesique approximative en metres entre deux points WGS84."""
    r = 6_371_000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def read_exact(stream, size: int) -> bytes:
    """Lit exactement size octets depuis un flux binaire (ou moins a EOF)."""
    chunks = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


class CollarStore:
    """Stocke les colliers recus, filtre les sauts GPS, journalise sur disque et diffuse en SSE."""

    def __init__(self, ref_lat: float, ref_lon: float, max_jump_m: float = 350.0) -> None:
        self.lock = threading.Lock()
        self.ref_lat = ref_lat
        self.ref_lon = ref_lon
        self.max_jump_m = max_jump_m
        self.collars: dict[str, dict[str, Any]] = {}
        self.pending_jumps: dict[str, tuple[float, float, float]] = {}
        self.events_log: collections.deque[dict[str, Any]] = collections.deque(maxlen=150)
        self.subscribers: list[queue.Queue] = []
        self.rx_status: dict[str, Any] = {
            "running": False,
            "mode": "idle",
            "profile": "fr_all",
            "lna": 16,
            "vga": 16,
            "amp": 0,
            "error": None,
            "packets_total": 0,
            "last_rx_ts": None,
            "dbfs": None,
            "rate_mbps": 0.0,
            "chunks": 0,
            "ch_snr": {},
        }
        os.makedirs(LOGS_DIR, exist_ok=True)
        self._load_db()

    def _load_db(self) -> None:
        if not os.path.isfile(DB_PATH):
            return
        try:
            with open(DB_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if not isinstance(saved, dict):
                return
            for cid, meta in saved.items():
                if not isinstance(meta, dict):
                    continue
                self.collars[cid] = {
                    "id": cid,
                    "label": meta.get("label", cid),
                    "channel": meta.get("channel", ""),
                    "freq_mhz": meta.get("freq_mhz", 0),
                    "mode": meta.get("mode", ""),
                    "color": meta.get("color", PALETTE[len(self.collars) % len(PALETTE)]),
                    "count": 0,
                    "rejected_count": 0,
                    "track": [],
                    "last": None,
                }
        except Exception:
            pass

    def _save_db_locked(self) -> None:
        data = {
            cid: {
                "id": c["id"],
                "label": c["label"],
                "channel": c["channel"],
                "freq_mhz": c["freq_mhz"],
                "mode": c["mode"],
                "color": c["color"],
            }
            for cid, c in self.collars.items()
        }
        tmp_path = DB_PATH + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp_path, DB_PATH)
        except Exception:
            pass

    def _append_track_log(self, fix: dict[str, Any], label: str) -> None:
        day_str = datetime.datetime.now().strftime("%Y-%m-%d")
        csv_path = os.path.join(LOGS_DIR, f"tracks_{day_str}.csv")
        is_new = not os.path.isfile(csv_path)
        try:
            with open(csv_path, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                if is_new:
                    writer.writerow([
                        "timestamp",
                        "collar_id",
                        "label",
                        "channel",
                        "freq_mhz",
                        "lat",
                        "lon",
                        "valid",
                        "jump_m",
                        "offset_hz",
                        "dur_ms",
                        "hex",
                    ])
                writer.writerow([
                    fix["ts_iso"],
                    fix["id"],
                    label,
                    fix["channel"],
                    fix["freq_mhz"],
                    f"{fix['lat']:.6f}" if fix.get("lat") is not None else "",
                    f"{fix['lon']:.6f}" if fix.get("lon") is not None else "",
                    "1" if fix.get("valid", True) else "0",
                    fix.get("jump_m", 0.0),
                    fix.get("offset_hz", 0),
                    fix.get("dur_ms", 0),
                    fix.get("hex", ""),
                ])
        except Exception:
            pass

    def get_ref(self) -> tuple[float, float]:
        with self.lock:
            return self.ref_lat, self.ref_lon

    def set_ref(self, lat: float, lon: float) -> None:
        with self.lock:
            self.ref_lat = float(lat)
            self.ref_lon = float(lon)
        self._broadcast("ref", {"lat": self.ref_lat, "lon": self.ref_lon})

    def set_status(self, **kwargs: Any) -> None:
        with self.lock:
            self.rx_status.update(kwargs)
            snap = dict(self.rx_status)
        self._broadcast("status", snap)

    def update_collar(self, collar_id: str, label: Optional[str] = None, color: Optional[str] = None) -> Optional[dict[str, Any]]:
        with self.lock:
            c = self.collars.get(collar_id)
            if c is None:
                return None
            if label is not None and label.strip():
                c["label"] = label.strip()[:40]
            if color is not None and color.strip():
                c["color"] = color.strip()
            self._save_db_locked()
            snap = dict(c)
        self._broadcast("collar_update", snap)
        return snap

    def add_fix(self, fix: dict[str, Any]) -> None:
        collar_id = fix["id"]
        now_iso = datetime.datetime.now().isoformat(timespec="seconds")
        now_epoch = time.time()
        fix["ts_iso"] = now_iso
        fix["ts_epoch"] = now_epoch

        with self.lock:
            self.rx_status["packets_total"] += 1
            self.rx_status["last_rx_ts"] = now_iso

            is_new_collar = collar_id not in self.collars
            if is_new_collar:
                color = PALETTE[len(self.collars) % len(PALETTE)]
                self.collars[collar_id] = {
                    "id": collar_id,
                    "label": fix.get("label", collar_id),
                    "channel": fix["channel"],
                    "freq_mhz": fix["freq_mhz"],
                    "mode": fix["mode"],
                    "color": color,
                    "count": 0,
                    "rejected_count": 0,
                    "track": [],
                    "last": None,
                }
            else:
                # Met a jour les infos radio si le collier vient d'etre charge depuis la DB
                c_existing = self.collars[collar_id]
                if not c_existing.get("channel"):
                    c_existing["channel"] = fix["channel"]
                if not c_existing.get("freq_mhz"):
                    c_existing["freq_mhz"] = fix["freq_mhz"]
                if not c_existing.get("mode"):
                    c_existing["mode"] = fix["mode"]

            c = self.collars[collar_id]
            lat = fix.get("lat")
            lon = fix.get("lon")
            valid = True
            jump_m = 0.0

            if lat is not None and lon is not None:
                prev_last = c.get("last")
                if prev_last is not None and prev_last.get("lat") is not None and prev_last.get("lon") is not None:
                    dist_m = haversine_m(prev_last["lat"], prev_last["lon"], lat, lon)
                    dt_s = max(0.5, now_epoch - prev_last.get("ts_epoch", now_epoch))
                    limit_m = min(3000.0, max(self.max_jump_m, 30.0 * dt_s))
                    jump_m = round(dist_m, 1)

                    if dist_m > limit_m:
                        pend = self.pending_jumps.get(collar_id)
                        if pend is not None and haversine_m(pend[0], pend[1], lat, lon) <= self.max_jump_m:
                            # Deux trames consecutives coherentes a la nouvelle position -> deplacement reel
                            self.pending_jumps.pop(collar_id, None)
                            valid = True
                        else:
                            self.pending_jumps[collar_id] = (lat, lon, now_epoch)
                            valid = False
                    else:
                        self.pending_jumps.pop(collar_id, None)
            else:
                valid = False

            fix["valid"] = valid
            fix["jump_m"] = jump_m

            if valid:
                c["count"] += 1
                c["last"] = fix
                pt = [round(lat, 6), round(lon, 6), now_iso]
                if not c["track"] or c["track"][-1][0] != pt[0] or c["track"][-1][1] != pt[1]:
                    c["track"].append(pt)
                    if len(c["track"]) > 1000:
                        c["track"] = c["track"][-1000:]
            else:
                c["rejected_count"] = c.get("rejected_count", 0) + 1

            if is_new_collar:
                self._save_db_locked()

            self.events_log.appendleft(fix)
            collar_snap = dict(c)
            label_for_log = c["label"]

        self._append_track_log(fix, label_for_log)
        self._broadcast("fix", {"fix": fix, "collar": collar_snap})

    def clear_tracks(self) -> None:
        """Efface les traces et le journal de session tout en memorisant les ID/noms/couleurs."""
        with self.lock:
            for c in self.collars.values():
                c["count"] = 0
                c["rejected_count"] = 0
                c["track"] = []
                c["last"] = None
            self.pending_jumps.clear()
            self.events_log.clear()
            self.rx_status["packets_total"] = 0
        self._broadcast("clear", {"collars": self.snapshot()["collars"]})

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {
                "ref": {"lat": self.ref_lat, "lon": self.ref_lon},
                "status": dict(self.rx_status),
                "collars": dict(self.collars),
                "log": list(self.events_log),
                "profiles": {k: v["label"] for k, v in PROFILES.items()},
            }

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=100)
        with self.lock:
            self.subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.subscribers:
                self.subscribers.remove(q)

    def _broadcast(self, event_type: str, data: Any) -> None:
        msg = f"event: {event_type}\ndata: {json.dumps(data)}\n\n"
        with self.lock:
            dead = []
            for q in self.subscribers:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self.subscribers.remove(q)


def decode_channel_block(
    iq_filt: np.ndarray,
    fs_d: int,
    ch: dict[str, Any],
    t_offset_s: float,
    prev_state: dict[str, Any],
    store: CollarStore,
) -> None:
    """Detecte et decode les rafales d'un canal decime a 100 kHz."""
    dc50 = ch["mode"] == "dc50"
    baud = float(ch["baud"])
    amp = np.abs(iq_filt)

    if dc50:
        win = max(1, int(0.005 * fs_d))
        amp_s = np.convolve(amp, np.ones(win) / win, mode="same")
        med_amp = float(np.median(amp_s))
        thr = med_amp * 1.8
        if thr <= 0 or float(amp_s.max()) < med_amp * 1.9:
            return
        active = np.where(amp_s > thr)[0]
    else:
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
        if idx - prev > 500:
            bursts.append((start, prev))
            start = idx
        prev = idx
    bursts.append((start, prev))

    min_dur, max_dur = (140.0, 200.0) if dc50 else (55.0, 85.0)
    ref_lat, ref_lon = store.get_ref()

    for s, e in bursts:
        dur_ms = (e - s + 1) / fs_d * 1000.0
        if dur_ms < min_dur or dur_ms > max_dur:
            continue
        t_abs = t_offset_s + s / fs_d
        if abs(t_abs - prev_state.get("last_t", -99.0)) < 0.5:
            continue

        pad_s = max(0, s - int(0.003 * fs_d)) if dc50 else s
        pad_e = min(len(iq_filt), e + int(0.003 * fs_d) + 1) if dc50 else (e + 1)
        b = iq_filt[pad_s:pad_e]

        if dc50:
            res = demod_162m.decode_dc50_burst(b, fs_d, (ref_lat, ref_lon))
            if res is None:
                continue
            prev_state["last_t"] = t_abs
            raw_bytes, cid, dc_hz, pos_ll = res
            lat, lon = pos_ll if pos_ll is not None else (None, None)
            collar_id = f"DC50-{cid:05X}"
            fix = {
                "id": collar_id,
                "label": collar_id,
                "channel": ch["name"],
                "freq_mhz": round(ch["freq_hz"] / 1e6, 4),
                "mode": "DC50",
                "lat": lat,
                "lon": lon,
                "offset_hz": round(dc_hz),
                "dur_ms": round(dur_ms, 1),
                "hex": raw_bytes.hex(" "),
                "status_hex": raw_bytes[7:10].hex(),
            }
            store.add_fix(fix)
        else:
            bits, dc_hz = demod_162m.demodulate_burst(b, fs_d, baud)
            pos = bits.find("10110100", 16)
            if pos == -1:
                continue
            prev_state["last_t"] = t_abs
            body = bits[pos + 8 :]
            nbytes = len(body) // 8
            raw_bytes = bytes(int(body[j * 8 : (j + 1) * 8], 2) for j in range(nbytes))
            decoded = demod_162m.decode_gps_from_body(body, ref_lat, ref_lon)
            if decoded is None:
                continue
            lat, lon, hdr = decoded
            freq_mhz = round(ch["freq_hz"] / 1e6, 3)
            collar_id = f"{freq_mhz:.3f}#{hdr:02X}"
            fix = {
                "id": collar_id,
                "label": f"Collier {hdr:02X} ({freq_mhz:.3f})",
                "channel": ch["name"],
                "freq_mhz": freq_mhz,
                "mode": "FSK-1500",
                "lat": lat,
                "lon": lon,
                "offset_hz": round(dc_hz),
                "dur_ms": round(dur_ms, 1),
                "hex": raw_bytes.hex(" "),
                "hdr": f"0x{hdr:02x}",
            }
            store.add_fix(fix)


class RadioWorker:
    """Gere le thread d'acquisition HackRF (ou replay .cs8) et le decodage multi-canal."""

    def __init__(self, store: CollarStore) -> None:
        self.store = store
        self.stop_event = threading.Event()
        self.thread: Optional[threading.Thread] = None
        self.proc: Optional[subprocess.Popen] = None
        self.lock = threading.Lock()
        self.profile_key = "fr_all"
        self.lna = 16
        self.vga = 16
        self.amp = 0
        self.replay_path: Optional[str] = None
        self.replay_realtime = True

    def start_live(self, profile_key: str, lna: int, vga: int, amp: int) -> None:
        self.stop()
        with self.lock:
            self.profile_key = profile_key if profile_key in PROFILES else "fr_all"
            self.lna = int(lna)
            self.vga = int(vga)
            self.amp = int(amp)
            self.replay_path = None
            self.stop_event.clear()
            self.thread = threading.Thread(target=self._run_live, daemon=True)
            self.thread.start()

    def start_replay(self, path: str, profile_key: str, realtime: bool = True) -> None:
        self.stop()
        with self.lock:
            self.profile_key = profile_key if profile_key in PROFILES else "fr_all"
            self.replay_path = path
            self.replay_realtime = realtime
            self.stop_event.clear()
            self.thread = threading.Thread(target=self._run_replay, daemon=True)
            self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=3)
        self.store.set_status(running=False)

    def _setup_dsp(self, prof: dict[str, Any], chunk_samples: int) -> dict[str, Any]:
        fs = int(prof["sample_rate"])
        center_hz = float(prof["center_hz"])
        fs_d = 100_000
        decim = fs // fs_d
        taps = signal.firwin(61, 10_000, fs=fs_d)

        channels_ctx = []
        for ch in prof["channels"]:
            if ch["mode"] == "atemos":
                continue
            off = float(ch["freq_hz"]) - center_hz
            g = math.gcd(int(abs(off)), fs)
            period = fs // g if g > 0 else chunk_samples
            if period <= 50_000 and chunk_samples % period == 0:
                t_p = np.arange(period, dtype=np.float64) / fs
                osc_p = np.exp(-2j * np.pi * off * t_p).astype(np.complex64)
                osc = np.tile(osc_p, chunk_samples // period)
            else:
                osc = None

            channels_ctx.append(
                {
                    "ch": ch,
                    "off": off,
                    "osc": osc,
                    "zi": signal.lfilter_zi(taps, 1.0) * 0.0,
                    "overlap": np.zeros(0, dtype=np.complex64),
                    "prev_state": {},
                    "keep_overlap": int((0.25 if ch["mode"] == "dc50" else 0.12) * fs_d),
                }
            )

        atemos_dec = None
        if any(ch["mode"] == "atemos" for ch in prof["channels"]) and HAS_ATEMOS:
            ref_lat, ref_lon = self.store.get_ref()
            atemos_dec = AtemosStreamingDecoder(
                center_hz=int(center_hz),
                sample_rate=fs,
                reference=(ref_lat, ref_lon),
            )

        return {
            "fs": fs,
            "fs_d": fs_d,
            "decim": decim,
            "taps": taps,
            "channels_ctx": channels_ctx,
            "atemos_dec": atemos_dec,
        }

    def _process_iq_chunk(self, iq: np.ndarray, phase_idx: int, dsp: dict[str, Any]) -> dict[str, float]:
        fs = dsp["fs"]
        fs_d = dsp["fs_d"]
        decim = dsp["decim"]
        taps = dsp["taps"]
        ch_snr: dict[str, float] = {}

        if dsp["atemos_dec"] is not None:
            ref_lat, ref_lon = self.store.get_ref()
            dsp["atemos_dec"].reference = (ref_lat, ref_lon)
            reports = dsp["atemos_dec"].feed(iq)
            for rep in reports:
                lat = rep.get("latitude")
                lon = rep.get("longitude")
                ch_hz = rep.get("channel_hz", 169437500)
                cid = f"ATEMOS-{ch_hz/1e6:.4f}"
                self.store.add_fix(
                    {
                        "id": cid,
                        "label": f"Atemos {ch_hz/1e6:.4f}",
                        "channel": "Atemos 169",
                        "freq_mhz": round(ch_hz / 1e6, 4),
                        "mode": "ATEMOS",
                        "lat": lat,
                        "lon": lon,
                        "offset_hz": round(rep.get("freq_offset_hz", 0)),
                        "dur_ms": 41.6,
                        "hex": rep.get("payload_hex", ""),
                        "battery": rep.get("battery_percent_range"),
                    }
                )

        for ctx in dsp["channels_ctx"]:
            if ctx["osc"] is not None and len(iq) == len(ctx["osc"]):
                shifted = iq * ctx["osc"]
            else:
                t = (np.arange(len(iq), dtype=np.float64) + phase_idx) / fs
                shifted = iq * np.exp((-2j * np.pi * ctx["off"]) * t).astype(np.complex64)

            n_blocks = len(shifted) // decim
            if n_blocks == 0:
                continue
            d1 = shifted[: n_blocks * decim].reshape(n_blocks, decim).mean(axis=1)
            iq_d, ctx["zi"] = signal.lfilter(taps, 1.0, d1, zi=ctx["zi"])

            combined = np.concatenate([ctx["overlap"], iq_d])
            t_off = phase_idx / fs - len(ctx["overlap"]) / fs_d

            amp_d = np.abs(iq_d)
            med_d = float(np.median(amp_d))
            max_d = float(amp_d.max()) if len(amp_d) else 0.0
            if med_d > 0 and max_d > 0:
                ch_snr[ctx["ch"]["name"]] = round(20.0 * math.log10(max_d / med_d), 1)

            decode_channel_block(
                combined,
                fs_d,
                ctx["ch"],
                t_offset_s=max(0.0, t_off),
                prev_state=ctx["prev_state"],
                store=self.store,
            )
            ctx["overlap"] = combined[-ctx["keep_overlap"] :]

        return ch_snr

    def _run_live(self) -> None:
        prof = PROFILES[self.profile_key]
        fs = int(prof["sample_rate"])
        center_hz = int(prof["center_hz"])
        chunk_samples = fs // 2
        chunk_bytes = chunk_samples * 2
        dsp = self._setup_dsp(prof, chunk_samples)

        cmd = [
            "hackrf_transfer",
            "-r",
            "-",
            "-f",
            str(center_hz),
            "-s",
            str(fs),
            "-l",
            str(self.lna),
            "-g",
            str(self.vga),
            "-a",
            str(self.amp),
        ]

        self.store.set_status(
            running=True,
            mode="live",
            profile=self.profile_key,
            lna=self.lna,
            vga=self.vga,
            amp=self.amp,
            error=None,
        )

        try:
            self.proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=chunk_bytes,
            )
        except Exception as exc:
            self.store.set_status(running=False, error=f"Impossible de lancer hackrf_transfer: {exc}")
            return

        phase_idx = 0
        chunks = 0
        t_last_telem = time.perf_counter()
        bytes_since_telem = 0
        try:
            while not self.stop_event.is_set():
                buf = read_exact(self.proc.stdout, chunk_bytes)
                if len(buf) < 4:
                    err_msg = ""
                    if self.proc.stderr:
                        err_msg = self.proc.stderr.read().decode("utf-8", errors="ignore").strip()
                    if not self.stop_event.is_set():
                        self.store.set_status(
                            running=False,
                            error=f"Flux HackRF interrompu. {err_msg[-200:] if err_msg else ''}".strip(),
                        )
                    break

                n_even = (len(buf) // 2) * 2
                raw = np.frombuffer(buf[:n_even], dtype=np.int8)
                iq = raw[0::2].astype(np.float32) + 1j * raw[1::2].astype(np.float32)
                ch_snr = self._process_iq_chunk(iq, phase_idx, dsp)
                phase_idx += len(iq)
                chunks += 1
                bytes_since_telem += len(buf)

                now_t = time.perf_counter()
                if now_t - t_last_telem >= 1.0:
                    dt = now_t - t_last_telem
                    rate_mbps = round(bytes_since_telem / (1024 * 1024) / dt, 1)
                    pwr = float(np.mean(np.abs(iq) ** 2))
                    dbfs = round(10.0 * math.log10(max(pwr, 1e-12) / (128.0**2)), 1)
                    self.store.set_status(
                        dbfs=dbfs,
                        rate_mbps=rate_mbps,
                        chunks=chunks,
                        ch_snr=ch_snr,
                    )
                    t_last_telem = now_t
                    bytes_since_telem = 0
        finally:
            if self.proc is not None:
                try:
                    self.proc.terminate()
                    self.proc.wait(timeout=2)
                except Exception:
                    pass
                self.proc = None
            self.store.set_status(running=False)

    def _run_replay(self) -> None:
        prof = PROFILES[self.profile_key]
        fs = int(prof["sample_rate"])
        chunk_samples = fs // 2
        chunk_bytes = chunk_samples * 2
        dsp = self._setup_dsp(prof, chunk_samples)

        self.store.set_status(
            running=True,
            mode=f"replay: {os.path.basename(self.replay_path or '')}",
            profile=self.profile_key,
            error=None,
        )

        phase_idx = 0
        try:
            with open(self.replay_path, "rb") as f:
                while not self.stop_event.is_set():
                    t0 = time.perf_counter()
                    buf = f.read(chunk_bytes)
                    if not buf or len(buf) < 4:
                        break
                    n_even = (len(buf) // 2) * 2
                    raw = np.frombuffer(buf[:n_even], dtype=np.int8)
                    iq = raw[0::2].astype(np.float32) + 1j * raw[1::2].astype(np.float32)
                    self._process_iq_chunk(iq, phase_idx, dsp)
                    phase_idx += len(iq)
                    if self.replay_realtime:
                        dt = time.perf_counter() - t0
                        sleep_s = (len(iq) / fs) - dt
                        if sleep_s > 0:
                            time.sleep(sleep_s)
        except Exception as exc:
            self.store.set_status(running=False, error=f"Erreur replay: {exc}")
            return

        self.store.set_status(running=False)


def create_app(store: CollarStore, worker: RadioWorker) -> Flask:
    app = Flask(__name__, template_folder=os.path.join(HERE, "templates"))

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/state")
    def api_state():
        return jsonify(store.snapshot())

    @app.route("/api/events")
    def api_events():
        q = store.subscribe()

        def gen():
            try:
                yield f"event: init\ndata: {json.dumps(store.snapshot())}\n\n"
                while True:
                    try:
                        msg = q.get(timeout=15)
                        yield msg
                    except queue.Empty:
                        yield ": keepalive\n\n"
            finally:
                store.unsubscribe(q)

        return Response(gen(), mimetype="text/event-stream")

    @app.route("/api/config", methods=["POST"])
    def api_config():
        data = request.get_json(force=True, silent=True) or {}
        if "ref_lat" in data and "ref_lon" in data:
            store.set_ref(float(data["ref_lat"]), float(data["ref_lon"]))

        action = data.get("action")
        if action == "stop":
            worker.stop()
        elif action == "start" or any(k in data for k in ("profile", "lna", "vga", "amp")):
            profile = data.get("profile", worker.profile_key)
            lna = int(data.get("lna", worker.lna))
            vga = int(data.get("vga", worker.vga))
            amp = int(data.get("amp", worker.amp))
            worker.start_live(profile, lna, vga, amp)

        return jsonify({"ok": True, "state": store.snapshot()})

    @app.route("/api/collar/<collar_id>", methods=["POST"])
    def api_collar_update(collar_id: str):
        data = request.get_json(force=True, silent=True) or {}
        updated = store.update_collar(
            collar_id,
            label=data.get("label"),
            color=data.get("color"),
        )
        if updated is None:
            return jsonify({"ok": False, "error": "Collier inconnu"}), 404
        return jsonify({"ok": True, "collar": updated})

    @app.route("/api/clear", methods=["POST"])
    def api_clear():
        store.clear_tracks()
        return jsonify({"ok": True})

    return app


def main() -> None:
    p = argparse.ArgumentParser(description="Serveur carte temps reel pour colliers Garmin VHF + HackRF")
    p.add_argument("--host", default="0.0.0.0", help="Adresse d'ecoute HTTP (defaut 0.0.0.0)")
    p.add_argument("--port", type=int, default=8080, help="Port HTTP (defaut 8080)")
    p.add_argument("--profile", default="fr_all", choices=list(PROFILES.keys()), help="Profil radio initial")
    p.add_argument("--ref", nargs=2, type=float, default=[44.680583, 4.709361], metavar=("LAT", "LON"), help="Position de reference GPS")
    p.add_argument("--lna", type=int, default=16, help="Gain LNA HackRF (0-40, pas 8)")
    p.add_argument("--vga", type=int, default=16, help="Gain VGA HackRF (0-62, pas 2)")
    p.add_argument("--amp", type=int, default=0, choices=[0, 1], help="Ampli RF HackRF (0 ou 1)")
    p.add_argument("--max-jump-m", type=float, default=350.0, help="Distance max avant rejet d'un saut GPS (m)")
    p.add_argument("--replay", help="Rejouer un fichier .cs8 au lieu du HackRF live")
    p.add_argument("--no-rx", action="store_true", help="Demarrer le serveur sans lancer HackRF immediatement")
    args = p.parse_args()

    store = CollarStore(args.ref[0], args.ref[1], max_jump_m=args.max_jump_m)
    worker = RadioWorker(store)

    if args.replay:
        worker.start_replay(args.replay, args.profile, realtime=True)
    elif not args.no_rx:
        worker.start_live(args.profile, args.lna, args.vga, args.amp)

    app = create_app(store, worker)
    print(f"Serveur Garmin VHF Map pret sur http://localhost:{args.port}", flush=True)

    def handle_sig(_sig, _frame):
        worker.stop()
        sys.exit(0)

    py_signal.signal(py_signal.SIGINT, handle_sig)
    py_signal.signal(py_signal.SIGTERM, handle_sig)

    app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
