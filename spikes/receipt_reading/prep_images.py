"""Turn iPhone HEIC photos into upright PNGs the models can read. Mac only (uses the built-in `sips`).

Run:  python3 prep_images.py ~/kirani-receipts/originals/IMG_2250.HEIC ... --out ~/kirani-receipts/images

iPhones store photos sideways plus an EXIF "orientation" marker saying how to turn them.
Ollama ignores the marker, so we rotate the pixels ourselves and drop the marker.
"""

import argparse
import struct
import subprocess
from pathlib import Path

LONG_EDGE = 1600
# EXIF orientation value -> clockwise degrees to turn the stored pixels upright.
ROTATION = {1: 0, 3: 180, 6: 90, 8: 270}


def png_chunks(data: bytes):
    """Yield (kind, payload, whole chunk) for each chunk after the 8-byte PNG signature."""
    i = 8
    while i < len(data):
        length = struct.unpack(">I", data[i:i + 4])[0]
        yield data[i + 4:i + 8], data[i + 8:i + 8 + length], data[i:i + 12 + length]
        i += 12 + length


def exif_orientation(exif: bytes) -> int:
    order = "<" if exif[:2] == b"II" else ">"
    ifd = struct.unpack(order + "I", exif[4:8])[0]
    for k in range(struct.unpack(order + "H", exif[ifd:ifd + 2])[0]):
        entry = exif[ifd + 2 + 12 * k: ifd + 14 + 12 * k]
        if struct.unpack(order + "H", entry[:2])[0] == 0x0112:
            return struct.unpack(order + "H", entry[8:10])[0]
    return 1


def prepare(source: Path, out: Path) -> tuple[int, int]:
    subprocess.run(["sips", "-s", "format", "png", "-Z", str(LONG_EDGE), str(source), "--out", str(out)],
                   check=True, capture_output=True)
    data = out.read_bytes()
    orientation = next((exif_orientation(p) for kind, p, _ in png_chunks(data) if kind == b"eXIf"), 1)
    if ROTATION.get(orientation, 0):
        subprocess.run(["sips", "-r", str(ROTATION[orientation]), str(out)], check=True, capture_output=True)
        data = out.read_bytes()
    # Drop the marker so no viewer turns the (now upright) image a second time.
    out.write_bytes(data[:8] + b"".join(chunk for kind, _, chunk in png_chunks(data) if kind != b"eXIf"))
    width, height = struct.unpack(">II", out.read_bytes()[16:24])
    return orientation, width, height


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("photos", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for photo in args.photos:
        target = args.out / (photo.stem.lower() + ".png")
        orientation, width, height = prepare(photo, target)
        print(f"{photo.name} -> {target.name}  (marker {orientation}, now {width}x{height})")


if __name__ == "__main__":
    main()
