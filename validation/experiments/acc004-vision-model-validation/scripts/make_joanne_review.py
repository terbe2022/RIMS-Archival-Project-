"""Create a portable, independent blind review from the existing local HTML."""
import argparse
import base64
import re
import json
from pathlib import Path

def build(root):
    source = root / "description-review.html"
    target = root / "joanne-description-review.html"
    if target.exists():
        raise FileExistsError("Keep the existing independent review.")
    html = source.read_text(encoding="utf-8")
    marker = "const data="
    start = html.index(marker) + len(marker)
    rows, consumed = json.JSONDecoder().raw_decode(html[start:])
    if len(rows) != 70 or len({r["id"] for r in rows}) != 70:
        raise ValueError("Expected 70 unique items.")
    for r in rows:
        if set(r) != {"id", "image", "descriptions"} or not re.fullmatch(r"[0-9a-f]{16}", r["id"]):
            raise ValueError("Unexpected fields or image ID in private review.")
        if len(r["descriptions"]) != 2 or not all(r["descriptions"]):
            raise ValueError("Expected two descriptions.")
        path = root / "images" / (r["id"] + ".jpg")
        if path.is_symlink():
            raise ValueError("Use a regular image file.")
        raw = path.read_bytes()
        if not raw.startswith(b"\xff\xd8"):
            raise ValueError(f"Not a JPEG: {path}")
        r["image"] = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
    html = html[:start] + json.dumps(rows, ensure_ascii=True).replace("<", "\\u003c") + html[start+consumed:]
    html = html.replace("acc004-blind-review-v1-", "acc004-joanne-independent-v1-")
    html = html.replace("description-review-scores.csv", "joanne-review-scores.csv").replace("description-review-progress.json", "joanne-review-progress.json")
    html = html.replace("Click the image to open it at full size.", "Click the image to open it at full size. Notes are optional; please record important errors or uncertainties.")
    # Data URLs cannot reliably be opened by top-level browser navigation.
    old = "$('imageLink').href=d.image;"
    new = """$('imageLink').href='#';$('imageLink').onclick=e=>{e.preventDefault();const w=window.open('','_blank');if(w){const im=w.document.createElement('img');im.src=d.image;im.alt='Source image';w.document.body.style.margin='0';w.document.body.append(im)}else{alert('Allow pop-ups to view the full-size image.')}};"""
    if old not in html:
        raise ValueError("Unexpected review template.")
    html = html.replace(old, new)
    if "acc004-joanne-independent-v1-" not in html:
        raise ValueError("Independent progress storage is missing.")
    with target.open("x", encoding="utf-8") as stream:
        stream.write(html)
    print("Created:", target)
    print("Size: %.1f MB" % (target.stat().st_size / 1024**2))
    print("70 images embedded; no model key or previous review scores included.")
    print("Open this file and verify that the progress starts at 0/70.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path, help="Private local study folder outside the repository")
    root = parser.parse_args().root.resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[4]):
        parser.error("Keep private review files outside the repository.")
    build(root)
