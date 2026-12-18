"""Reproducible build steps. Build tools are never imported by the application."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def icon(path):
    from PIL import Image, ImageDraw

    k = 24
    size = 64 * k
    im = Image.new("RGBA", (size, size))
    mask = Image.new("L", im.size)
    ImageDraw.Draw(mask).rounded_rectangle([2 * k, 2 * k, 62 * k, 62 * k], radius=15 * k, fill=255)
    draw = ImageDraw.Draw(im)
    for y in range(size):
        t = y / (size - 1)
        c = tuple(round(a + (b - a) * t) for a, b in ((69, 5), (157, 89), (255, 211)))
        draw.line((0, y, size, y), fill=c)
    im.putalpha(mask)
    layer = im.copy()
    draw = ImageDraw.Draw(im)
    draw.rounded_rectangle(
        [14 * k, 12 * k, 43 * k, 49 * k], radius=6 * k, outline="#c5e2ff", width=3 * k
    )
    cover = Image.new("L", im.size)
    ImageDraw.Draw(cover).rounded_rectangle(
        [21 * k, 17 * k, 50 * k, 54 * k], radius=6 * k, fill=255
    )
    im.paste(layer, (0, 0), cover)
    draw.rounded_rectangle(
        [21 * k, 17 * k, 50 * k, 54 * k], radius=6 * k, outline="white", width=3 * k
    )
    pts = [(30 * k, 35 * k), (34 * k, 39 * k), (42 * k, 30 * k)]
    draw.line(pts, fill="white", width=3 * k, joint="curve")
    for x, y in pts:
        draw.ellipse((x - 1.5 * k, y - 1.5 * k, x + 1.5 * k, y + 1.5 * k), fill="white")
    im.save(path, sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])


def main():
    parser = argparse.ArgumentParser(description="Build the single-file Windows application")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Build on a Windows machine.")
    root = Path(__file__).resolve().parents[1]
    out = args.out.resolve()
    exe = out / "PaperChoose.exe"
    if exe.exists():
        parser.error("Choose a new directory. Existing executables are preserved.")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pc-build-") as tmp:
        d = Path(tmp)
        icon(d / "pc.ico")
        data = []
        for name in ("app.css", "index.html", "app.js", "icon.svg"):
            data += ["--add-data", f"desktop/{name}:desktop"]
        data += ["--add-data", "scripts/paperchoose/choose.html:paperchoose"]
        subprocess.run(
            [
                sys.executable,
                "-m",
                "PyInstaller",
                "--onefile",
                "--windowed",
                "--noupx",
                "--specpath",
                str(d),
                "--workpath",
                str(d / "work"),
                "--distpath",
                str(out),
                "--paths",
                str(root / "scripts"),
                "--name",
                "PaperChoose",
                "--icon",
                str(d / "pc.ico"),
                "--log-level",
                "WARN",
                *[str(v) if v.startswith("--") else str(root / v) for v in data],
                str(root / "paper_choose_app.py"),
            ],
            check=True,
            cwd=root,
        )
    print(exe, exe.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
