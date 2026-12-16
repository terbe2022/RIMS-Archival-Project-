"""Prepare the University Archives 004 comparison on a local computer.

Use --source with local fixtures or explicitly opt in to --download from GitHub.
No API key or Lumen call.
Run with the same Python environment as the Windows vision test (Pillow required).
Use only the images listed in inputs.csv as model inputs. Files under reference/
are separate, for scoring and provenance. Keep all files local.
"""
import argparse
import csv
import hashlib
import io
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import urlopen

from PIL import Image

REV = "86c27d69eadea5d7bb8a255a5a9ba74f67b25be1"
BASE = f"https://raw.githubusercontent.com/terbe2022/RIMS-Archival-Project-/{REV}/validation/synthetic-accessions/"
REFERENCES = {
    "labels/ACC-PD-2026-004/ground_truth.jsonl": "975f60f9e9f25191b650d085745f6da00b48487504f916ca109a9fd99280c3d2",
    "labels/LABEL_SCHEMA.md": "60f4491f9ba92a5f2a990fa9e73a15eafb2da233ab778ec634dd66a23a77deae",
    "corpus/PD_Image_Sensitivity_Set/SOURCES.md": "9d05f7a2990b6a3ef9fd2a57324f80874c3b1097695ec493f6036632c8db7e3b",
    "intake/ACC-PD-2026-004.json": "74accf712fc3340c317290ce40cfa338a4f82bdfd0967552a505945ce5842568",
}

def require(test, why):
    if not test:
        raise ValueError(why)

def load_verified(rel, dest, expected_hash, source, size=None):
    # Reuse only verified files. Never overwrite a file with different contents.
    if dest.exists():
        data = dest.read_bytes()
    elif source:
        data = (source / rel).read_bytes()
    else:
        for attempt in range(3):
            try:
                with urlopen(BASE + quote(rel, safe="/"), timeout=60) as response:
                    data = response.read((size or 1000000) + 1)
                break
            except (URLError, TimeoutError, ConnectionError) as exc:
                if attempt == 2:
                    raise RuntimeError(f"Download failed for {dest.name} ({type(exc).__name__}). Rerun to resume.") from None
                time.sleep(2 ** attempt)
    require(size is None or len(data) == size, f"Size mismatch for {dest.name}.")
    require(hashlib.sha256(data).hexdigest() == expected_hash, f"Checksum mismatch for {dest.name}.")
    return data

def save_once(dest, data):
    if dest.exists():
        require(dest.read_bytes() == data, f"{dest.name} differs. Nothing overwritten.")
    else:
        with dest.open("xb") as stream:
            stream.write(data)

def prepare(root, source=None):
    images = root / "images"
    refs = root / "reference"
    for d in (root, refs, images):
        require(not d.is_symlink(), f"Choose a regular directory for {d.name}.")
        d.mkdir(parents=True, exist_ok=True)
    print("Preparing ACC-PD-2026-004 from GitHub revision " + REV[:12], flush=True)
    for rel, digest in REFERENCES.items():
        dest = refs / Path(rel).name
        save_once(dest, load_verified(rel, dest, digest, source))
    records = [json.loads(line) for line in (refs / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    require(len(records) == len({r["sha256"] for r in records}) == len({r["path"] for r in records}) == 70, "Expected 70 unique images.")
    for r in records:
        require(r["path"].startswith("PD_Image_Sensitivity_Set/") and ".." not in r["path"] and r["path"].endswith(".jpg"), "Unexpected source path.")
        require(re.fullmatch("[a-f0-9]{64}", r["sha256"]), "Invalid image checksum.")
        require((r["sensitivity"] == ["none"]) == ("lookalike" in r["tags"]), "Unexpected label.")
    lookalikes = sum("lookalike" in r["tags"] for r in records)
    require(lookalikes == 24, "Unexpected number of lookalikes.")
    # Sort by hash to keep category order, labels and original names out of the input list.
    records.sort(key=lambda r: r["sha256"])
    def verify(r):
        uid = r["sha256"][:16]
        dest = images / (uid + ".jpg")
        data = load_verified("corpus/" + r["path"], dest, r["sha256"], source, r["size_bytes"])
        with Image.open(io.BytesIO(data)) as image:
            require(image.format == "JPEG", f"Unexpected format for {uid}")
            image.load()
            width, height = image.size
        save_once(dest, data)
        return [uid, "images/" + dest.name, r["sha256"], len(data), width, height]
    rows = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for count, row in enumerate(pool.map(verify, records), start=1):
            rows.append(row)
            if count % 10 == 0:
                print(f"Verified {count}/70 images", flush=True)
    require(len({r[0] for r in rows}) == 70, "Duplicate image identifier.")
    require({q.name for q in images.iterdir()} == {Path(r[1]).name for r in rows}, "Unexpected files in the images folder.")
    table = io.StringIO(newline="")
    writer = csv.writer(table)
    writer.writerow(["image_id", "file", "sha256", "bytes", "width", "height"])
    writer.writerows(rows)
    save_once(root / "inputs.csv", table.getvalue().encode("utf-8"))
    save_once(refs / "revision.txt", (REV + "\n").encode("ascii"))
    print("PASS: 70 unique JPEGs matched the answer key by size and SHA-256 and decoded successfully.")
    print(f"Answer key: {70-lookalikes} sensitive, {lookalikes} lookalikes. Labels kept separate.")
    print("Lumen calls: 0")
    print("Local input list:", root / "inputs.csv")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path.home() / "rims-004-comparison")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--source", type=Path, help="Local copy of validation/synthetic-accessions.")
    source.add_argument("--download", action="store_true", help="Fetch missing fixtures from the pinned GitHub revision.")
    args = parser.parse_args()
    try:
        prepare(args.out, args.source)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        sys.exit(f"STOP: {exc}")
