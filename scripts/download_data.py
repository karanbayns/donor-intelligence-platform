#!/usr/bin/env python3
"""Download the KDD Cup 1998 files into data/raw/.

Standard library only (Python 3.8 or later). The raw data is never committed.
Run from the repository root:  uv run scripts/download_data.py
"""

import argparse
import hashlib
import shutil
import zipfile
from pathlib import Path
from urllib.request import urlopen

DEFAULT_BASE_URL = "https://kdd.ics.uci.edu/databases/kddcup98/epsilon_mirror/"
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DEST = REPO_ROOT / "data" / "raw"

ARCHIVES = ["cup98lrn.zip", "cup98val.zip"]
PLAIN_DATA_FILES = ["valtargt.txt"]
REFERENCE_FILES = ["cup98dic.txt", "valtargt.readme", "instruct.txt"]

CHUNK_SIZE = 1024 * 1024


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url, target, force):
    """Download url to target through a temporary file; skip if target exists."""
    if target.exists() and not force:
        print(f"skip      {target.name} (already present)")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    print(f"download  {target.name}")
    try:
        with urlopen(url, timeout=60) as response, open(part, "wb") as out:
            shutil.copyfileobj(response, out, CHUNK_SIZE)
    except OSError as error:
        part.unlink(missing_ok=True)
        raise SystemExit(f"Download failed for {url}: {error}")
    if part.stat().st_size == 0:
        part.unlink()
        raise SystemExit(f"Downloaded file is empty: {url}")
    part.replace(target)


def extract(archive, dest, force):
    """Extract a zip archive into dest after checking every member path."""
    with zipfile.ZipFile(archive) as bundle:
        damaged = bundle.testzip()
        if damaged is not None:
            raise SystemExit(f"Corrupt member {damaged} in {archive.name}")
        root = dest.resolve()
        members = [m for m in bundle.infolist() if not m.is_dir()]
        for member in members:
            resolved = (dest / member.filename).resolve()
            if root not in resolved.parents:
                raise SystemExit(f"Unsafe path {member.filename} in {archive.name}")
        names = [m.filename for m in members]
        if not force and all((dest / name).exists() for name in names):
            print(f"skip      extract {archive.name} (members already present)")
            return names
        print(f"extract   {archive.name}")
        bundle.extractall(dest)
        return names


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="download and extract again")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="location of the dataset files")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="output directory")
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/") + "/"
    dest = args.dest
    docs = dest / "docs"
    data_paths = []

    for name in ARCHIVES + PLAIN_DATA_FILES:
        download(base_url + name, dest / name, args.force)
        data_paths.append(dest / name)
    for name in ARCHIVES:
        for member in extract(dest / name, dest, args.force):
            data_paths.append(dest / member)
    for name in REFERENCE_FILES:
        download(base_url + name, docs / name, args.force)

    lines = [f"{sha256_of(path)}  {path.relative_to(dest)}" for path in sorted(set(data_paths))]
    (dest / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nDone. Files are in {dest}")
    print("Checksums written to SHA256SUMS.txt")


if __name__ == "__main__":
    main()
