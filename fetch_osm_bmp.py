#!/usr/bin/env python3
"""Telecharge des tuiles OpenStreetMap et les convertit en BMP 24-bit pour PortaPack Mayhem (/OSM/)."""

import argparse
import concurrent.futures
import io
import math
import os
import urllib.request
from PIL import Image


def deg2num(lat_deg: float, lon_deg: float, zoom: int):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return xtile, ytile


def fetch_tile(args_tuple) -> bool:
    z, x, y, out_dir, ua = args_tuple
    dst_dir = os.path.join(out_dir, str(z), str(x))
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, f"{y}.bmp")
    if os.path.exists(dst):
        return True
    url = f"https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
        img = Image.open(io.BytesIO(data)).convert("RGB")
        img.save(dst, format="BMP")
        return True
    except Exception as e:
        print(f"ERR {z}/{x}/{y}: {e}", flush=True)
        return False


def main() -> None:
    p = argparse.ArgumentParser(description="Download OSM tiles as 24-bit BMP for PortaPack Mayhem")
    p.add_argument("lat", type=float)
    p.add_argument("lon", type=float)
    p.add_argument("out_dir", help="Chemin du dossier /OSM sur la carte SD")
    args = p.parse_args()

    ua = "garmin-vhf-portapack-osm/1.0 (https://github.com/matcha-0x2A/garmin-vhf)"
    # /OSM/0/0/0.bmp requis par GeoMapBase::find_osm_file_tile()
    tasks = [(0, 0, 0, args.out_dir, ua)]
    grid = [
        (1, 0),
        (2, 0),
        (3, 0),
        (4, 0),
        (5, 0),
        (6, 0),
        (7, 1),
        (8, 1),
        (9, 1),
        (10, 2),
        (11, 3),
        (12, 4),
        (13, 6),
        (14, 8),
        (15, 11),
        (16, 12),
        (17, 12),
        (18, 12),
        (19, 11),
    ]
    for z, r in grid:
        cx, cy = deg2num(args.lat, args.lon, z)
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                tasks.append((z, cx + dx, cy + dy, args.out_dir, ua))

    print(f"Telechargement de {len(tasks)} tuiles vers {args.out_dir}...", flush=True)
    ok = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for i, res in enumerate(ex.map(fetch_tile, tasks), 1):
            if res:
                ok += 1
            if i % 100 == 0 or i == len(tasks):
                print(f"  {i}/{len(tasks)} ({ok} ok)", flush=True)
    print(f"Termine: {ok}/{len(tasks)} tuiles BMP pretes.", flush=True)


if __name__ == "__main__":
    main()
