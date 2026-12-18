"""Install a pinned, offline grammar checker. No document arguments, no PATH edits."""

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

CACHE = Path.home() / ".cache" / "paper-choose"
LT_ROOT = "LanguageTool-6.6"
JAVA_ROOT = "jdk-17.0.21.1+2-jre"
LT = (
    "lt66.zip",
    LT_ROOT,
    "https://languagetool.org/download/LanguageTool-6.6.zip",
    "53600506b399bb5ffe1e4c8dec794fd378212f14aaf38ccef9b6f89314d11631",
)
JRE = (
    "jre17.zip",
    JAVA_ROOT,
    "https://github.com/adoptium/temurin17-binaries/releases/download/"
    "jdk-17.0.21.1%2B2/OpenJDK17U-jre_x64_windows_hotspot_17.0.21.1_2.zip",
    "739d8f2fd286dc2736d55cc8c9260980baefd275ad48cda242335bb0f08e0795",
)


def install(item, archives=None):
    name, root, url, expected = item
    dest = CACHE / root
    if dest.exists():
        if (dest / ".archive.sha256").is_file() and (
            dest / ".archive.sha256"
        ).read_text().strip() == expected:
            return
        raise ValueError(
            "Existing unverified installation. Choose another cache or inspect " + str(dest)
        )
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as raw:
        tmp = Path(raw)
        archive = (archives or tmp) / name
        if not archives:
            print("Downloading", name, flush=True)
            with urllib.request.urlopen(url, timeout=120) as resp, archive.open("xb") as out:
                shutil.copyfileobj(resp, out)
        digest = hashlib.sha256()
        with archive.open("rb") as src:
            for block in iter(lambda: src.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != expected:
            raise ValueError("Unexpected SHA-256 for " + name)
        with zipfile.ZipFile(archive) as bundle:
            for info in bundle.infolist():
                if (
                    not info.filename.startswith(root + "/")
                    or ".." in info.filename.split("/")
                    or "\\" in info.filename
                ):
                    raise ValueError("Unexpected archive member")
            bundle.extractall(tmp)
        (tmp / root / ".archive.sha256").write_text(expected, encoding="ascii")
        (tmp / root).rename(dest)
        print("Verified and installed", dest)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--archives", type=Path, help="Use pre-downloaded lt66.zip and jre17.zip")
    args = ap.parse_args()
    if os.name == "nt" and platform.machine().lower() in ("amd64", "x86_64"):
        install(JRE, args.archives)
        java = str(CACHE / JAVA_ROOT / "bin/java.exe")
    else:
        java = os.environ.get("PAPER_CHOOSE_JAVA") or shutil.which("java")
        if not java:
            raise ValueError("Install Java 17+ first or set PAPER_CHOOSE_JAVA.")
    install(LT, args.archives)
    jar = CACHE / LT_ROOT / "languagetool-commandline.jar"
    cmd = [java, "-Dfile.encoding=UTF-8", "-jar", str(jar), "--version"]
    subprocess.run(cmd, check=True, timeout=45, cwd=CACHE)
    print("Local grammar checker ready.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        sys.exit(str(exc))
