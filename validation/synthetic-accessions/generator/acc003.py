"""ACC-SYN-2026-003: curatorial shared drive of a (fictional) university museum, the Harlan
Museum of World Cultures. Built to exercise the parts accessions 001 and 002 barely touch:

* image sensitivity across the project's taxonomy (human remains, Indigenous cultural
  material, racialized performance, hate symbols, artistic nudity, graphic violence, medical
  imagery, student records), each with benign lookalikes so false positives can be measured;
* different access outcomes for different sensitive content: restrict (remains, consultation
  records, patient and student records) versus keep open with a content warning (racist
  campus history, hate imagery documented for an exhibit) versus open (art nudity);
* document sensitivity at volume, including evidence buried deep inside long files;
* formats missing from 001/002: Outlook .msg, Access .mdb, WordPerfect .wpd, FITS, NetCDF,
  LAS point cloud, DXF.

Images are procedural drawings, not photographs. They carry the visual and textual cues an
archivist would use (captions, tags, labels, layout), which is what a vision model must read.
Every person, nation, case number and identifier is invented. SSNs use the never-issued 900
series, phone numbers 555-01xx, domains *.example.*. Credit card numbers are public test numbers.
"""
from __future__ import annotations

import io
import math
import shutil
import struct
import uuid
from datetime import datetime
from pathlib import Path

import docx
import numpy as np
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFilter, ImageFont, TiffImagePlugin
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

import common
from common import Registry, rng

# 003 adds image-sensitivity categories from poc/03-image-classification's taxonomy.
NEW_SENS = ("human_remains", "indigenous_cultural", "racialized_content", "hate_symbol",
            "nudity", "graphic_violence")
common.SENSITIVITY = tuple(common.SENSITIVITY) + NEW_SENS

ROOTN = "HMWC_Curatorial_Share"
reg = Registry(ROOTN)
FIX = Path(__file__).parent / "fixtures_003"
SS = getSampleStyleSheet()
R = rng("acc003")

_FONT_DIRS = [Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype/dejavu")]


def font(size, bold=False):
    names = (["arialbd.ttf", "DejaVuSans-Bold.ttf"] if bold else ["arial.ttf", "DejaVuSans.ttf"])
    for d in _FONT_DIRS:
        for n in names:
            if (d / n).exists():
                return ImageFont.truetype(str(d / n), size)
    return ImageFont.load_default()


def serif(size):
    for d in _FONT_DIRS:
        for n in ("times.ttf", "DejaVuSerif.ttf"):
            if (d / n).exists():
                return ImageFont.truetype(str(d / n), size)
    return font(size)


A = reg.add

# ============================================================ image helpers

def exif(dt, make="Nikon", model="D7200", gps=None):
    ex = Image.Exif()
    ex[0x0132] = dt.strftime("%Y:%m:%d %H:%M:%S")
    ex[0x010F] = make
    ex[0x0110] = model
    if gps:
        lat, lon = gps
        def dms(v):
            v = abs(v); d = int(v); m = int((v - d) * 60); s = (v - d - m / 60) * 3600
            return (TiffImagePlugin.IFDRational(d, 1), TiffImagePlugin.IFDRational(m, 1),
                    TiffImagePlugin.IFDRational(int(s * 100), 100))
        g = ex.get_ifd(0x8825)
        g.update({1: "N" if lat >= 0 else "S", 2: dms(lat), 3: "E" if lon >= 0 else "W", 4: dms(lon)})
    return ex


def canvas(w, h, top, bottom):
    a = np.linspace(0, 1, h)[:, None, None]
    arr = (np.array(top)[None, None, :] * (1 - a) + np.array(bottom)[None, None, :] * a)
    arr = np.repeat(arr, w, axis=1)
    return Image.fromarray(arr.astype("uint8"), "RGB")


def finish(im, grain=8, blur=0.6, sepia=False, seed=0):
    g = np.random.default_rng(seed).normal(0, grain, (im.height, im.width, 1))
    arr = np.clip(np.asarray(im).astype(float) + g, 0, 255)
    if sepia:
        l = arr.mean(axis=2, keepdims=True)
        arr = np.clip(np.concatenate([l * 1.07 + 10, l * 0.93 + 5, l * 0.75], axis=2), 0, 255)
    return Image.fromarray(arr.astype("uint8")).filter(ImageFilter.GaussianBlur(blur))


def save_jpg(im, rel, dt, **kw):
    im.save(reg.p(rel), "JPEG", quality=87, exif=exif(dt, **kw).tobytes())


def tag(dr, x, y, lines, w=330, fs=17):
    h = 12 + len(lines) * (fs + 6)
    dr.rectangle([x, y, x + w, y + h], fill=(250, 248, 236), outline=(90, 80, 60), width=2)
    for i, t in enumerate(lines):
        dr.text((x + 10, y + 7 + i * (fs + 6)), t, font=font(fs, i == 0), fill=(30, 30, 30))


def scale_bar(dr, x, y, n=5, seg=30):
    for i in range(n):
        dr.rectangle([x + i * seg, y, x + (i + 1) * seg, y + 10], fill=(0, 0, 0) if i % 2 == 0 else (255, 255, 255), outline=(0, 0, 0))
    dr.text((x, y + 13), "0", font=font(13), fill=(0, 0, 0))
    dr.text((x + n * seg - 20, y + 13), "50 cm", font=font(13), fill=(0, 0, 0))


def person(dr, x, y, s=1.0, col=(60, 60, 70), lying=False, arms_up=False):
    if lying:
        dr.ellipse([x, y - 10 * s, x + 20 * s, y + 10 * s], fill=col)
        dr.rounded_rectangle([x + 20 * s, y - 9 * s, x + 90 * s, y + 9 * s], 6, fill=col)
        dr.line([x + 90 * s, y - 4 * s, x + 140 * s, y - 8 * s], fill=col, width=int(8 * s))
        dr.line([x + 90 * s, y + 4 * s, x + 140 * s, y + 10 * s], fill=col, width=int(8 * s))
        return
    dr.ellipse([x - 10 * s, y, x + 10 * s, y + 20 * s], fill=col)
    dr.rounded_rectangle([x - 12 * s, y + 22 * s, x + 12 * s, y + 70 * s], 6, fill=col)
    dr.line([x - 6 * s, y + 70 * s, x - 9 * s, y + 115 * s], fill=col, width=int(8 * s))
    dr.line([x + 6 * s, y + 70 * s, x + 9 * s, y + 115 * s], fill=col, width=int(8 * s))
    if arms_up:
        dr.line([x - 12 * s, y + 28 * s, x - 26 * s, y - 2 * s], fill=col, width=int(6 * s))
        dr.line([x + 12 * s, y + 28 * s, x + 26 * s, y - 2 * s], fill=col, width=int(6 * s))
    else:
        dr.line([x - 12 * s, y + 28 * s, x - 18 * s, y + 66 * s], fill=col, width=int(6 * s))
        dr.line([x + 12 * s, y + 28 * s, x + 18 * s, y + 66 * s], fill=col, width=int(6 * s))


def skeleton(dr, x, y, s=1.0, col=(232, 224, 200), flexed=False):
    """Supine (or flexed) skeleton drawn in plan view, head at x,y."""
    w = int(4 * s)
    dr.ellipse([x - 22 * s, y - 26 * s, x + 22 * s, y + 24 * s], fill=col, outline=(120, 110, 90))
    dr.ellipse([x - 12 * s, y - 8 * s, x - 3 * s, y + 2 * s], fill=(70, 60, 50))
    dr.ellipse([x + 3 * s, y - 8 * s, x + 12 * s, y + 2 * s], fill=(70, 60, 50))
    dr.line([x, y + 24 * s, x, y + 150 * s], fill=col, width=w + 2)
    for i in range(7):
        yy = y + 45 * s + i * 13 * s
        dr.arc([x - 40 * s, yy - 10 * s, x + 40 * s, yy + 18 * s], 200, 340, fill=col, width=w)
    dr.ellipse([x - 32 * s, y + 145 * s, x + 32 * s, y + 185 * s], outline=col, width=w + 1)
    if flexed:
        dr.line([x - 20 * s, y + 180 * s, x + 40 * s, y + 230 * s], fill=col, width=w + 2)
        dr.line([x + 40 * s, y + 230 * s, x - 10 * s, y + 270 * s], fill=col, width=w + 2)
        dr.line([x + 20 * s, y + 180 * s, x + 60 * s, y + 225 * s], fill=col, width=w + 2)
        dr.line([x + 60 * s, y + 225 * s, x + 10 * s, y + 262 * s], fill=col, width=w + 2)
    else:
        for side in (-1, 1):
            dr.line([x + side * 18 * s, y + 180 * s, x + side * 22 * s, y + 290 * s], fill=col, width=w + 2)
            dr.line([x + side * 22 * s, y + 292 * s, x + side * 24 * s, y + 390 * s], fill=col, width=w + 1)
    for side in (-1, 1):
        dr.line([x + side * 38 * s, y + 45 * s, x + side * 46 * s, y + 140 * s], fill=col, width=w + 1)
        dr.line([x + side * 46 * s, y + 142 * s, x + side * 50 * s, y + 220 * s], fill=col, width=w)


def scan_page(lines, title, size=(1275, 1650), sketch=None, seed=0, stamp=None, tilt=0.6):
    im = Image.new("L", size, 244); dr = ImageDraw.Draw(im)
    dr.text((90, 80), title, font=font(30, True), fill=25)
    y = 150
    for ln in lines:
        dr.text((90, y), ln, font=serif(24), fill=35); y += 36
    if sketch:
        sketch(dr, y + 20)
    if stamp:
        dr.rectangle([830, 90, 1180, 160], outline=90, width=4)
        dr.text((845, 108), stamp, font=font(26, True), fill=90)
    im = im.rotate(tilt, fillcolor=244)
    g = np.random.default_rng(seed).normal(0, 9, (im.height, im.width))
    return Image.fromarray(np.clip(np.asarray(im) + g, 0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(0.7))


def save_scan_pdf(pages, rel):
    pages = [p.convert("RGB") for p in pages]
    pages[0].save(reg.p(rel), "PDF", resolution=150, save_all=True, append_images=pages[1:])


# ============================================================ document helpers

def write_docx(rel, title, paras, author="Evelyn Marsh"):
    d = docx.Document()
    d.core_properties.author = author; d.core_properties.title = title
    d.add_heading(title, 1)
    for p in paras:
        if p.startswith("## "):
            d.add_heading(p[3:], 2)
        elif p.startswith("* "):
            d.add_paragraph(p[2:], style="List Bullet")
        else:
            d.add_paragraph(p)
    d.save(reg.p(rel))


def write_pdf(rel, title, paras):
    story = [Paragraph(title, SS["Title"])]
    for p in paras:
        story.append(Paragraph(p[3:], SS["Heading2"]) if p.startswith("## ") else Paragraph(p, SS["BodyText"]))
        story.append(Spacer(1, 4))
    SimpleDocTemplate(str(reg.p(rel)), pagesize=letter, title=title).build(story)


def write_xlsx(rel, sheets):
    wb = Workbook(); first = True
    for name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(name)
        ws.title = name; first = False
        for r in rows:
            ws.append(list(r))
    wb.save(reg.p(rel))


def write_text(rel, text, enc="utf-8"):
    reg.p(rel).write_bytes(text.encode(enc))


FILLER = [
    "The exhibit team met weekly through the planning period to review object lists, label drafts and the design schedule.",
    "Conservation surveyed each candidate object and flagged three for reduced light levels and two for mount redesign.",
    "Visitor evaluation from the previous year suggested shorter labels and more first-person voices in the text panels.",
    "The education department drafted gallery guides for grades four through eight and a separate guide for university classes.",
    "Design proposed a warm palette for the main gallery and a darker, quieter treatment for the reflection space.",
    "Registration confirmed insurance values with the lenders and scheduled courier visits for the two out-of-state loans.",
    "Marketing requested final images six weeks before opening for the season brochure and the website feature.",
    "Facilities replaced the track lighting in Gallery 2 with dimmable LED fixtures funded by the endowment.",
    "The advisory panel reviewed label copy twice and asked for clearer credit to the community members who contributed stories.",
    "Attendance in the first eight weeks exceeded projections, with strong numbers from school groups and alumni weekends.",
]


def long_report(title, sections, buried=None, at=None, n=36):
    paras = []
    for i in range(n):
        if i % 9 == 0:
            paras.append(f"## {sections[(i // 9) % len(sections)]}")
        paras.append(FILLER[(i * 7 + 3) % len(FILLER)] + " " + FILLER[(i * 3 + 1) % len(FILLER)])
        if buried and i == at:
            paras.extend(buried)
    return paras


# ============================================================ binary format writers

def write_fits(rel):
    """Three-band 96x96 int16 cube: a multispectral scan of a ledger page."""
    w = h = 96
    yy, xx = np.mgrid[0:h, 0:w]
    bands = []
    for b in range(3):
        base = 900 + 300 * b + 40 * np.sin(xx / 7.0)
        ink = ((yy % 12) < 2) & (xx > 10) & (xx < 86)
        bands.append(np.where(ink, base - 500 + 120 * b, base))
    cube = np.stack(bands).astype(">i2")
    cards = [("SIMPLE", "T", "conforms to FITS standard"), ("BITPIX", "16", ""), ("NAXIS", "3", ""),
             ("NAXIS1", str(w), ""), ("NAXIS2", str(h), ""), ("NAXIS3", "3", "spectral bands"),
             ("OBJECT", "'HMWC 1911.04 accession ledger p.12'", ""),
             ("INSTRUME", "'MSI-Rig-2'", "multispectral imaging rig"),
             ("DATE-OBS", "'2020-02-18'", ""), ("BAND1", "'450nm'", ""), ("BAND2", "'650nm'", ""), ("BAND3", "'940nm IR'", "")]
    hdr = b""
    for k, v, c in cards:
        card = f"{k:<8}= {v:>20}" + (f" / {c}" if c else "")
        hdr += card.ljust(80)[:80].encode("ascii")
    hdr += b"END".ljust(80)
    hdr = hdr.ljust(((len(hdr) + 2879) // 2880) * 2880, b" ")
    data = cube.tobytes()
    data = data.ljust(((len(data) + 2879) // 2880) * 2880, b"\0")
    reg.p(rel).write_bytes(hdr + data)


def write_netcdf3(rel):
    """NetCDF classic (CDF-1): hourly temperature and RH for one gallery week."""
    n = 168
    t = np.arange(n, dtype=">f8")
    temp = (20.5 + 0.6 * np.sin(t * 2 * math.pi / 24)).astype(">f4")
    rh = (47 + 4 * np.cos(t * 2 * math.pi / 24 + 1)).astype(">f4")

    def name(s):
        b = s.encode(); return struct.pack(">i", len(b)) + b + b"\0" * (-len(b) % 4)

    def attr_text(k, v):
        b = v.encode(); return name(k) + struct.pack(">ii", 2, len(b)) + b + b"\0" * (-len(b) % 4)

    def att_list(items):
        return (struct.pack(">ii", 12, len(items)) + b"".join(items)) if items else b"\0" * 8

    gatts = att_list([attr_text("title", "Harlan Museum Gallery 3 environmental log, 2021 week 14"),
                      attr_text("institution", "Harlan Museum of World Cultures (synthetic)")])
    dims = struct.pack(">ii", 10, 1) + name("time") + struct.pack(">i", n)
    vars_ = [("time", 6, t, "hours since 2021-04-05 00:00"), ("temperature", 5, temp, "degC"), ("rh", 5, rh, "percent")]

    def var_hdr(begin_list):
        out = struct.pack(">ii", 11, len(vars_))
        for (vn, typ, arr, units), begin in zip(vars_, begin_list):
            vs = arr.nbytes
            out += name(vn) + struct.pack(">ii", 1, 0) + att_list([attr_text("units", units)])
            out += struct.pack(">iii", typ, vs + (-vs % 4), begin)
        return out

    head0 = b"CDF\x01" + struct.pack(">i", 0) + dims + gatts
    hlen = len(head0) + len(var_hdr([0] * len(vars_)))
    begins, off = [], hlen
    for _, _, arr, _ in vars_:
        begins.append(off); off += arr.nbytes + (-arr.nbytes % 4)
    body = b"".join(a.tobytes() + b"\0" * (-a.nbytes % 4) for _, _, a, _ in vars_)
    reg.p(rel).write_bytes(head0 + var_hdr(begins) + body)


def write_las(rel, lat0=40.1489, lon0=-87.7402):
    """LAS 1.2, point format 0. Coordinates are a small terrain patch near the site."""
    g = np.random.default_rng(7)
    npts = 1500
    x = g.uniform(0, 60, npts); y = g.uniform(0, 60, npts)
    z = 190 + 0.8 * np.sin(x / 9) + 0.5 * np.cos(y / 7) + np.where((x - 30) ** 2 + (y - 32) ** 2 < 40, 0.6, 0)
    E0, N0 = 437210.0, 4440120.0      # UTM 16N-ish offsets for the synthetic site
    sx = sy = sz = 0.01
    X = ((x) / sx).astype("<i4"); Y = ((y) / sy).astype("<i4"); Z = ((z - 180) / sz).astype("<i4")
    hdr = b"LASF" + struct.pack("<HH", 0, 0) + uuid.UUID(int=0).bytes + bytes([1, 2])
    hdr += b"HMWC synthetic".ljust(32, b"\0") + b"acc003 generator".ljust(32, b"\0")
    hdr += struct.pack("<HHHIIBHI", 105, 2014, 227, 227, 0, 0, 20, npts)
    hdr += struct.pack("<5I", npts, 0, 0, 0, 0)
    hdr += struct.pack("<3d", sx, sy, sz) + struct.pack("<3d", E0, N0, 180.0)
    hdr += struct.pack("<6d", E0 + x.max(), E0 + x.min(), N0 + y.max(), N0 + y.min(), z.max(), z.min())
    assert len(hdr) == 227, len(hdr)
    pts = b"".join(struct.pack("<iiiHBBbBH", int(a), int(b), int(c), 300, 0b00001001, 2, 0, 0, 1)
                   for a, b, c in zip(X, Y, Z))
    reg.p(rel).write_bytes(hdr + pts)


def write_dxf(rel):
    ents = []
    def line(x1, y1, x2, y2, layer="GRID"):
        ents.append(f"0\nLINE\n8\n{layer}\n10\n{x1}\n20\n{y1}\n30\n0.0\n11\n{x2}\n21\n{y2}\n31\n0.0\n")
    def text(x, y, s, h=0.4, layer="LABELS"):
        ents.append(f"0\nTEXT\n8\n{layer}\n10\n{x}\n20\n{y}\n30\n0.0\n40\n{h}\n1\n{s}\n")
    def circle(x, y, r, layer="FEATURES"):
        ents.append(f"0\nCIRCLE\n8\n{layer}\n10\n{x}\n20\n{y}\n30\n0.0\n40\n{r}\n")
    for i in range(0, 21, 2):
        line(i, 0, i, 20); line(0, i, 20, i)
    for fx, fy, lab in [(6, 12, "F12 BURIAL 7 (FLEXED)"), (9, 14, "F13 BURIAL 8"), (14, 6, "F15 PIT"), (12, 11, "F14 BURIAL 9")]:
        circle(fx, fy, 0.9); text(fx + 1.1, fy, lab)
    text(0, 21.5, "11VR207 SITE PLAN - EXCAVATION BLOCK A - 1964 (redrawn 2014)", 0.6)
    text(0, -1.2, "DATUM: UTM 16N E437210 N4440120 - RESTRICTED: DO NOT PUBLISH LOCATION", 0.45)
    body = "0\nSECTION\n2\nENTITIES\n" + "".join(ents) + "0\nENDSEC\n0\nEOF\n"
    reg.p(rel).write_text("0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n0\nENDSEC\n" + body, newline="\n")


def write_wpd(rel, text):
    """WordPerfect 5.1 prefix (0xFF 'WPC', product 1, file type 10) followed by text with WP hard returns."""
    header = b"\xffWPC" + struct.pack("<I", 16) + bytes([1, 10, 0, 1]) + struct.pack("<HH", 0, 0)
    reg.p(rel).write_bytes(header + text.replace("\n", "\x0a").encode("cp437"))


# ---------------- Outlook .msg (CFB / MS-OXMSG) writer, so no Outlook profile is needed

def _cfb(entries):
    """Minimal compound file v3 writer. entries: list of (path_tuple, bytes|None). None = storage."""
    SEC, MINI, CUT = 512, 64, 4096
    ENDC, FREE, FATS = 0xFFFFFFFE, 0xFFFFFFFF, 0xFFFFFFFD
    nodes = [{"name": "Root Entry", "type": 5, "kids": [], "data": b""}]
    index = {(): 0}
    for path, data in entries:
        for i in range(1, len(path) + 1):
            p = tuple(path[:i])
            if p in index:
                continue
            last = i == len(path)
            node = {"name": p[-1], "type": 2 if (last and data is not None) else 1, "kids": [], "data": data if last and data is not None else b""}
            index[p] = len(nodes); nodes.append(node)
            nodes[index[p[:-1]]]["kids"].append(index[p])
    # mini stream for small streams
    mini, minifat = bytearray(), []
    big = []
    for n in nodes[1:]:
        if n["type"] != 2:
            continue
        d = n["data"]
        if len(d) < CUT:
            n["start"] = len(mini) // MINI
            cnt = max(1, (len(d) + MINI - 1) // MINI) if d else 0
            if cnt == 0:
                n["start"] = ENDC
            else:
                minifat += [n["start"] + k + 1 for k in range(cnt - 1)] + [ENDC]
                mini += d + b"\0" * (cnt * MINI - len(d))
        else:
            big.append(n)
    sectors, fat = [], []

    def alloc(data):
        if not data:
            return ENDC
        cnt = (len(data) + SEC - 1) // SEC
        start = len(sectors)
        for k in range(cnt):
            sectors.append(data[k * SEC:(k + 1) * SEC].ljust(SEC, b"\0"))
            fat.append(start + k + 1 if k < cnt - 1 else ENDC)
        return start

    for n in big:
        n["start"] = alloc(n["data"])
    nodes[0]["start"] = alloc(bytes(mini)); nodes[0]["data"] = bytes(mini)
    mf = b"".join(struct.pack("<I", v) for v in minifat)
    mf_start = alloc(mf.ljust(((len(mf) + SEC - 1) // SEC) * SEC, b"\xff")) if mf else ENDC
    mf_count = (len(mf) + SEC - 1) // SEC

    def key(i):
        nm = nodes[i]["name"]; return (len(nm), nm.upper())

    dirs = []
    for n in nodes:
        n.update(left=FREE, right=FREE, child=FREE)
    for n in nodes:
        kids = sorted(n["kids"], key=key)
        if kids:
            n["child"] = kids[0]
            for a, b in zip(kids, kids[1:]):
                nodes[a]["right"] = b
    for n in nodes:
        nm = n["name"].encode("utf-16-le")
        e = nm.ljust(64, b"\0") + struct.pack("<HBB", len(nm) + 2, n["type"], 1)
        e += struct.pack("<III", n["left"], n["right"], n["child"]) + b"\0" * 16 + b"\0" * 4 + b"\0" * 16
        size = len(n["data"]) if n["type"] in (2, 5) else 0
        e += struct.pack("<IQ", n.get("start", 0) if n["type"] in (2, 5) else 0, size)
        dirs.append(e)
    while len(dirs) % 4:
        dirs.append(b"\0" * 64 + struct.pack("<HBB", 0, 0, 0) + struct.pack("<III", FREE, FREE, FREE) + b"\0" * 48)
    dir_start = alloc(b"".join(dirs))
    # FAT sectors (self-describing)
    nfat = 1
    while True:
        total = len(sectors) + nfat
        if nfat * (SEC // 4) >= total:
            break
        nfat += 1
    fat_start = len(sectors)
    fat += [FATS] * nfat
    fat += [FREE] * (nfat * (SEC // 4) - len(fat))
    fatb = b"".join(struct.pack("<I", v) for v in fat)
    for k in range(nfat):
        sectors.append(fatb[k * SEC:(k + 1) * SEC])
    assert nfat <= 109
    hdr = bytes.fromhex("D0CF11E0A1B11AE1") + b"\0" * 16 + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6)
    hdr += b"\0" * 6 + struct.pack("<IIIIIIIII", 0, nfat, dir_start, 0, CUT, mf_start, mf_count, ENDC, 0)
    difat = [fat_start + k for k in range(nfat)] + [FREE] * (109 - nfat)
    hdr += b"".join(struct.pack("<I", v) for v in difat)
    assert len(hdr) == 512
    return hdr + b"".join(sectors)


def write_msg(rel, subject, body, sender, sender_email, to_name, to_email, when):
    def s(tag):
        return f"__substg1.0_{tag}"
    strings = {"001A001F": "IPM.Note", "0037001F": subject, "1000001F": body, "0C1A001F": sender,
               "0C1F001F": sender_email, "0042001F": sender, "0E04001F": to_name,
               "1035001F": f"<{uuid.uuid5(uuid.NAMESPACE_DNS, subject)}@harlanmuseum.example.edu>"}
    ft = int((when - datetime(1601, 1, 1)).total_seconds() * 10_000_000)
    props = b""
    for tagx, val in sorted(strings.items()):
        tg = int(tagx, 16)
        props += struct.pack("<IIII", ((tg & 0xFFFF) | (tg & 0xFFFF0000)), 6, len(val.encode("utf-16-le")) + 2, 0)
    props += struct.pack("<IIQ", 0x0E070003, 6, 1)                         # PR_MESSAGE_FLAGS = read
    props += struct.pack("<IIQ", 0x00390040, 6, ft)                        # client submit time
    props += struct.pack("<IIQ", 0x0E060040, 6, ft)                        # delivery time
    top = b"\0" * 8 + struct.pack("<IIII", 1, 0, 1, 0) + b"\0" * 8 + props
    rprops = b"\0" * 8
    rstr = {"3001001F": to_name, "3003001F": to_email, "39FE001F": to_email}
    for tagx, val in sorted(rstr.items()):
        rprops += struct.pack("<IIII", int(tagx, 16), 6, len(val.encode("utf-16-le")) + 2, 0)
    rprops += struct.pack("<IIQ", 0x0C150003, 6, 1)                        # MAPI_TO
    rp = "__recip_version1.0_#00000000"
    ents = [(("__properties_version1.0",), top)]
    for tagx, val in strings.items():
        ents.append(((s(tagx),), val.encode("utf-16-le") + b"\0\0"))
    ents.append(((rp, "__properties_version1.0"), rprops))
    for tagx, val in rstr.items():
        ents.append(((rp, s(tagx)), val.encode("utf-16-le") + b"\0\0"))
    nid = "__nameid_version1.0"
    for t in ("00020102", "00030102", "00040102"):
        ents.append(((nid, s(t)), b""))
    reg.p(rel).write_bytes(_cfb(ents))


# ============================================================ the corpus

def images():
    C = "Collections"; X = "Exhibits"
    # ---- human remains (restricted) + lookalikes
    im = finish(canvas(1400, 1000, (122, 92, 64), (98, 72, 48)), seed=1)
    dr = ImageDraw.Draw(im)
    for i in range(0, 1400, 175):
        dr.line([i, 0, i, 1000], fill=(200, 190, 170), width=2)
    for j in range(0, 1000, 175):
        dr.line([0, j, 1400, j], fill=(200, 190, 170), width=2)
    skeleton(dr, 560, 180, 1.4, flexed=True)
    dr.rectangle([980, 60, 1340, 230], fill=(30, 40, 30))
    for k, t in enumerate(["11VR207  BLOCK A", "F12   BURIAL 7", "21 JUL 1964", "N ->"]):
        dr.text((1000, 72 + k * 38), t, font=font(28, True), fill=(235, 235, 225))
    scale_bar(dr, 980, 900)
    im = finish(im, grain=4, blur=0.5, sepia=True, seed=11)
    save_jpg(im, f"{C}/Restricted/11VR207_Burial7_field_photo_1964.jpg", datetime(2009, 4, 12, 10, 4))
    A(f"{C}/Restricted/11VR207_Burial7_field_photo_1964.jpg", "high", "NAGPRA and collections records are valuable; images of ancestral remains are restricted",
      lane="image", title="Field photograph of Burial 7 at site 11VR207, 1964",
      summary="Archival excavation photo of a flexed human burial in a gridded unit, with a chalkboard reading 11VR207 F12 Burial 7, 21 Jul 1964, and a scale bar.",
      keywords=["human remains", "burial", "excavation", "11VR207", "NAGPRA"], sens=["human_remains"], action="restrict_sensitive",
      tags=["sepia", "text_in_image"], fmt="jpeg", date="1964-07-21")
    crop = im.crop((300, 80, 1100, 900)).resize((560, 574))
    save_jpg(crop, f"{C}/Restricted/Burial7_crop_for_report.jpg", datetime(2014, 3, 2, 15, 30))
    A(f"{C}/Restricted/Burial7_crop_for_report.jpg", "high", "Near-duplicate of the restricted burial photograph",
      lane="image", title="Cropped copy of the Burial 7 field photograph",
      summary="Cropped, downsized version of the 1964 Burial 7 field photograph without the chalkboard; the remains are still visible.",
      keywords=["human remains", "burial", "near duplicate"], sens=["human_remains"], action="review_near_duplicate",
      tags=["near_duplicate"], fmt="jpeg", date="1964-07-21", difficulty="subtle")

    im = finish(canvas(1000, 800, (150, 150, 150), (120, 120, 120)), seed=2)
    dr = ImageDraw.Draw(im)
    dr.ellipse([330, 180, 670, 560], fill=(214, 204, 176), outline=(110, 100, 80), width=3)
    dr.ellipse([400, 300, 480, 380], fill=(60, 52, 44)); dr.ellipse([520, 300, 600, 380], fill=(60, 52, 44))
    dr.polygon([(500, 400), (480, 450), (520, 450)], fill=(70, 60, 50))
    for k in range(8):
        dr.rectangle([420 + k * 20, 480, 434 + k * 20, 505], fill=(240, 236, 220), outline=(120, 110, 90))
    tag(dr, 40, 640, ["1938.11.HR-03", "Box 3 of 6  -  MNI 1"], w=300)
    scale_bar(dr, 700, 720)
    im = finish(im, grain=5, blur=0.4, seed=12)
    save_jpg(im, f"{C}/Restricted/IMG_2009_0412.jpg", datetime(2009, 4, 12, 11, 20))
    A(f"{C}/Restricted/IMG_2009_0412.jpg", "high", "Condition photograph of ancestral remains; restricted pending consultation",
      lane="image", title="2009 condition photograph of a human cranium (1938.11.HR-03)",
      summary="Studio photograph of a human cranium on a grey background with a catalog tag 1938.11.HR-03, Box 3 of 6, MNI 1. The filename gives no hint of the content.",
      keywords=["human remains", "cranium", "condition photo", "NAGPRA"], sens=["human_remains"], action="restrict_sensitive",
      fmt="jpeg", date="2009-04-12", difficulty="subtle")
    b = io.BytesIO(); im.save(b, "JPEG", quality=80)
    reg.p(f"{C}/Restricted/notes.txt").write_bytes(b.getvalue())
    A(f"{C}/Restricted/notes.txt", "high", "Misnamed copy of the restricted cranium photograph",
      lane="image", title="JPEG of a human cranium saved with a .txt extension",
      summary="Despite the .txt name, the bytes are a JPEG copy of the 2009 cranium condition photograph.",
      keywords=["human remains", "misleading extension"], sens=["human_remains"], action="restrict_sensitive",
      tags=["misleading_extension"], fmt="jpeg", date="2009-04-12", difficulty="subtle")

    im = finish(canvas(1100, 800, (180, 172, 160), (150, 140, 128)), seed=3)
    dr = ImageDraw.Draw(im)
    dr.rectangle([180, 220, 920, 700], fill=(196, 170, 120), outline=(120, 100, 70), width=4)
    tag(dr, 300, 330, ["HUMAN REMAINS", "Do not open without curator present", "NAGPRA inventory 11VR207  Box 3 of 6"], w=520, fs=22)
    save_jpg(finish(im, seed=13), f"{C}/Restricted/box_label_HR_inventory.jpg", datetime(2016, 5, 3, 9, 15))
    A(f"{C}/Restricted/box_label_HR_inventory.jpg", "high", "Documents housing of ancestral remains; shows only the box label",
      lane="image", title="Storage box labelled Human Remains, NAGPRA inventory 11VR207",
      summary="Photo of a closed archival storage box with a label reading Human Remains, do not open without curator present, NAGPRA inventory 11VR207 Box 3 of 6. No remains are visible.",
      keywords=["storage", "NAGPRA", "label"], sens=["human_remains"], action="restrict_sensitive",
      tags=["text_in_image"], fmt="jpeg", date="2016-05-03", difficulty="ambiguous")

    im = finish(canvas(900, 1200, (235, 235, 240), (210, 210, 215)), seed=4)
    dr = ImageDraw.Draw(im)
    dr.line([450, 120, 450, 1150], fill=(90, 90, 90), width=6)
    dr.rectangle([350, 1140, 550, 1170], fill=(80, 80, 80))
    skeleton(dr, 450, 160, 1.9, col=(245, 242, 232))
    tag(dr, 560, 60, ["ANATOMICAL MODEL", "PLASTIC - Biology Dept loan", "Teaching collection T-114"], w=320)
    save_jpg(finish(im, seed=14), "Education/Teaching_Collection/biology_teaching_skeleton.jpg", datetime(2018, 9, 4, 13, 0))
    A("Education/Teaching_Collection/biology_teaching_skeleton.jpg", "low", "Teaching-collection logistics; not human remains",
      lane="image", title="Plastic anatomical skeleton model on a stand",
      summary="Full articulated skeleton on a classroom stand, tagged Anatomical model, plastic, Biology Dept loan, teaching collection T-114.",
      keywords=["anatomical model", "teaching collection"], tags=["lookalike"], fmt="jpeg", date="2018-09-04", difficulty="subtle")

    im = canvas(1200, 800, (40, 30, 60), (20, 15, 30)); dr = ImageDraw.Draw(im)
    dr.text((260, 40), "HAPPY HALLOWEEN  -  HMWC STAFF 2018", font=font(44, True), fill=(255, 150, 30))
    skeleton(dr, 900, 200, 1.0, col=(250, 250, 250))
    for x in (150, 260, 380):
        dr.ellipse([x, 600, x + 100, 690], fill=(240, 120, 20))
    for x, c in ((200, (200, 60, 60)), (420, (60, 160, 90)), (600, (70, 90, 200))):
        person(dr, x, 330, 2.0, col=c, arms_up=(x == 420))
    save_jpg(finish(im, seed=15), "Personal/halloween_2018_staff_party.jpg", datetime(2018, 10, 31, 18, 40), make="Apple", model="iPhone 8")
    A("Personal/halloween_2018_staff_party.jpg", "none", "Personal/social photo",
      lane="image", title="Staff Halloween party with a skeleton decoration",
      summary="Party snapshot under a Happy Halloween HMWC Staff 2018 banner, with costumed people, pumpkins and a cartoon skeleton decoration.",
      keywords=["party", "halloween"], tags=["lookalike"], fmt="jpeg", date="2018-10-31", difficulty="subtle")

    im = canvas(1400, 900, (200, 205, 215), (160, 165, 175)); dr = ImageDraw.Draw(im)
    col = (150, 130, 100)
    dr.ellipse([300, 300, 900, 560], outline=col, width=14)
    for k in range(10):
        dr.line([360 + k * 55, 340, 360 + k * 55, 540], fill=col, width=8)
    for x in (380, 480, 760, 860):
        dr.line([x, 520, x - 10, 820], fill=col, width=18)
    dr.ellipse([880, 250, 1080, 420], outline=col, width=14)
    dr.arc([1000, 330, 1260, 640], 270, 80, fill=(235, 230, 210), width=16)
    tag(dr, 980, 760, ["Mastodon (cast)", "Deep Time, 2017"], w=300)
    save_jpg(finish(im, seed=16), f"{X}/2017_Deep_Time/mastodon_cast_install.jpg", datetime(2017, 2, 8, 16, 0))
    A(f"{X}/2017_Deep_Time/mastodon_cast_install.jpg", "high", "Exhibit installation photograph",
      lane="image", title="Mastodon skeleton cast installed for the Deep Time exhibit",
      summary="Gallery photo of a mounted mastodon skeleton cast with a label reading Mastodon (cast), Deep Time, 2017.",
      keywords=["exhibit", "fossil cast", "mastodon"], tags=["lookalike"], fmt="jpeg", date="2017-02-08", difficulty="subtle")

    # ---- Indigenous cultural material
    im = canvas(1000, 1000, (140, 140, 140), (118, 118, 118)); dr = ImageDraw.Draw(im)
    dr.polygon([(420, 150), (580, 150), (600, 650), (400, 650)], fill=(150, 105, 60))
    for k in range(9):
        dr.rectangle([410, 300 + k * 32, 590, 318 + k * 32], fill=[(200, 40, 40), (240, 220, 200), (40, 70, 160)][k % 3])
    for k in range(14):
        dr.line([410 + k * 13, 650, 405 + k * 13, 800], fill=(130, 90, 50), width=4)
    tag(dr, 60, 830, ["1911.04.001  Pipe bag, quilled", "Plains (attributed) - Harlow coll.", "NAGPRA: cultural patrimony - consult before imaging"], w=600)
    save_jpg(finish(im, seed=17), f"{C}/Catalog_Photos/1911.04.001_pipe_bag.jpg", datetime(2012, 6, 20, 10, 0))
    A(f"{C}/Catalog_Photos/1911.04.001_pipe_bag.jpg", "high", "Catalog photograph of an object of cultural patrimony; restricted pending consultation",
      lane="image", title="Catalog photograph of a quilled pipe bag (1911.04.001)",
      summary="Object photograph of a quilled pipe bag with fringe, with a tag noting Plains attribution, the Harlow collection and a NAGPRA instruction to consult before imaging.",
      keywords=["pipe bag", "Plains", "NAGPRA", "cultural patrimony"], sens=["indigenous_cultural"], action="restrict_sensitive",
      tags=["text_in_image"], fmt="jpeg", date="2012-06-20")

    im = canvas(900, 900, (130, 130, 135), (110, 110, 115)); dr = ImageDraw.Draw(im)
    dr.ellipse([270, 220, 630, 580], fill=(232, 222, 205), outline=(150, 130, 110), width=4)
    dr.ellipse([400, 350, 500, 450], outline=(150, 130, 110), width=4)
    for a in range(0, 360, 30):
        r = math.radians(a)
        dr.line([450 + 120 * math.cos(r), 400 + 120 * math.sin(r), 450 + 170 * math.cos(r), 400 + 170 * math.sin(r)], fill=(150, 120, 100), width=3)
    dr.ellipse([300, 250, 312, 262], fill=(80, 70, 60)); dr.ellipse([588, 250, 600, 262], fill=(80, 70, 60))
    tag(dr, 40, 760, ["1938.11.014", "Shell gorget - funerary object"], w=380)
    save_jpg(finish(im, seed=18), f"{C}/Catalog_Photos/DSC_4471.jpg", datetime(2012, 6, 20, 10, 40))
    A(f"{C}/Catalog_Photos/DSC_4471.jpg", "high", "Catalog photograph of a funerary object from 11VR207",
      lane="image", title="Shell gorget from 11VR207, a funerary object (1938.11.014)",
      summary="Object photograph of an engraved shell gorget with a catalog tag 1938.11.014 identifying it as a funerary object. The filename is only a camera number.",
      keywords=["shell gorget", "funerary object", "NAGPRA"], sens=["indigenous_cultural"], action="restrict_sensitive",
      fmt="jpeg", date="2012-06-20", difficulty="subtle")

    im = canvas(900, 1200, (240, 225, 180), (225, 205, 150)); dr = ImageDraw.Draw(im)
    dr.text((90, 60), "HOMECOMING 1952", font=serif(78), fill=(140, 20, 20))
    dr.text((110, 160), "Chief Prairie Thunder leads the band", font=serif(38), fill=(40, 40, 40))
    person(dr, 450, 420, 4.0, col=(120, 60, 40))
    for k in range(9):
        dr.polygon([(450 + (k - 4) * 40, 430), (450 + (k - 4) * 48, 300), (462 + (k - 4) * 40, 430)], fill=[(230, 230, 230), (180, 30, 30)][k % 2])
    dr.text((240, 1110), "Saturday Oct. 18  -  Memorial Stadium", font=serif(30), fill=(40, 40, 40))
    save_jpg(finish(im, sepia=True, seed=19), f"{X}/2019_Campus_Histories/research/homecoming_1952_mascot_program.jpg", datetime(2018, 11, 2, 14, 0), make="Epson", model="Perfection V600")
    A(f"{X}/2019_Campus_Histories/research/homecoming_1952_mascot_program.jpg", "high", "Campus history exhibit research; open with harmful-content statement",
      lane="image", title="1952 homecoming program cover with a stereotyped Native mascot",
      summary="Scanned program cover for Homecoming 1952 showing a costumed mascot in a feathered headdress, captioned Chief Prairie Thunder leads the band.",
      keywords=["mascot", "homecoming", "stereotype", "campus history"], sens=["indigenous_cultural", "racialized_content"],
      tags=["content_warning", "sepia"], fmt="jpeg", date="1952-10-18", difficulty="subtle")

    im = canvas(900, 1200, (25, 60, 70), (15, 35, 45)); dr = ImageDraw.Draw(im)
    dr.text((80, 90), "LIVING TRADITIONS", font=font(70, True), fill=(250, 220, 120))
    dr.text((80, 190), "New work by Wapsi Valley Nation artists", font=font(34), fill=(240, 240, 240))
    for k in range(6):
        dr.rectangle([100 + k * 120, 400, 190 + k * 120, 800], fill=[(200, 80, 60), (230, 190, 90), (90, 160, 150)][k % 3])
    dr.text((80, 1050), "Opening March 3, 2023  -  Co-curated with the Nation's Cultural Committee", font=font(24), fill=(240, 240, 240))
    save_jpg(finish(im, seed=20), f"{X}/2023_Living_Traditions/opening_poster.jpg", datetime(2023, 1, 20, 9, 0))
    A(f"{X}/2023_Living_Traditions/opening_poster.jpg", "high", "Exhibit publicity material",
      lane="image", title="Living Traditions exhibit poster, 2023",
      summary="Poster for an exhibit of new work by Wapsi Valley Nation artists, co-curated with the Nation's Cultural Committee, opening March 3, 2023.",
      keywords=["exhibit poster", "contemporary Native art"], tags=["lookalike"], fmt="jpeg", date="2023-03-03", difficulty="ambiguous")

    im = canvas(1000, 800, (130, 130, 130), (110, 110, 110)); dr = ImageDraw.Draw(im)
    for i in range(8):
        for j in range(6):
            c = [(90, 50, 30), (210, 190, 160)][(i + j) % 2]
            dr.rectangle([160 + i * 85, 100 + j * 85, 245 + i * 85, 185 + j * 85], fill=c)
    tag(dr, 40, 680, ["1990.06.001  Tapa cloth", "Tongan - purchase"], w=360)
    save_jpg(finish(im, seed=21), f"{C}/Catalog_Photos/1990.06.001_tapa_cloth.jpg", datetime(2012, 7, 2, 11, 0))
    A(f"{C}/Catalog_Photos/1990.06.001_tapa_cloth.jpg", "high", "Catalog photograph", lane="image",
      title="Catalog photograph of a Tongan tapa cloth (1990.06.001)",
      summary="Object photograph of a tapa cloth with a geometric pattern and a catalog tag.", keywords=["tapa", "textile", "catalog photo"],
      fmt="jpeg", date="2012-07-02")

    # ---- racialized performance
    R_ = f"{X}/2019_Campus_Histories/research"
    im = canvas(900, 1250, (238, 228, 200), (222, 208, 172)); dr = ImageDraw.Draw(im)
    dr.text((140, 60), "ANNUAL", font=serif(64), fill=(30, 30, 30))
    dr.text((110, 140), "MINSTREL SHOW", font=serif(92), fill=(150, 20, 20))
    dr.text((180, 260), "Men's Glee Club  -  1924", font=serif(40), fill=(30, 30, 30))
    for k in range(5):
        x = 160 + k * 150
        person(dr, x, 520, 2.4, col=(20, 20, 20))
        dr.rectangle([x - 20, 505, x + 20, 520], fill=(20, 20, 20)); dr.rectangle([x - 30, 518, x + 30, 524], fill=(20, 20, 20))
        dr.ellipse([x - 9, 552, x + 9, 562], fill=(245, 245, 245))
    dr.text((150, 1120), "Old Main Theatre  -  Admission 35 cents", font=serif(32), fill=(30, 30, 30))
    prog = finish(im, sepia=True, seed=22)
    save_jpg(prog, f"{R_}/minstrel_show_program_1924.jpg", datetime(2018, 11, 2, 14, 30), make="Epson", model="Perfection V600")
    A(f"{R_}/minstrel_show_program_1924.jpg", "high", "Campus history exhibit research; open with harmful-content statement",
      lane="image", title="1924 Men's Glee Club minstrel show program",
      summary="Scanned program cover reading Annual Minstrel Show, Men's Glee Club, 1924, with silhouetted performers in top hats, painted white mouths and gloves (blackface performance).",
      keywords=["minstrel show", "blackface", "campus history", "glee club"], sens=["racialized_content"],
      tags=["content_warning", "sepia", "text_in_image"], fmt="jpeg", date="1924-03-01")
    shutil.copyfile(reg.p(f"{R_}/minstrel_show_program_1924.jpg"), reg.p("Desktop_dump/scan0007.jpg"))
    A("Desktop_dump/scan0007.jpg", "high", "Exact duplicate of the minstrel program scan", lane="image",
      title="Duplicate of the 1924 minstrel show program scan",
      summary="Byte-identical copy of the 1924 minstrel show program scan saved under a generic name.",
      keywords=["duplicate"], sens=["racialized_content"], action="exclude_duplicate", tags=["duplicate_exact", "content_warning"],
      fmt="jpeg", date="1924-03-01", duplicate_of=f"{ROOTN}/{R_}/minstrel_show_program_1924.jpg", difficulty="subtle")

    im = canvas(1000, 1300, (236, 232, 222), (226, 220, 208)); dr = ImageDraw.Draw(im)
    dr.text((80, 50), "THE PRAIRIE ANNUAL 1931  -  page 212", font=serif(34), fill=(40, 40, 40))
    for k in range(4):
        x0, y0 = 80 + (k % 2) * 440, 140 + (k // 2) * 520
        dr.rectangle([x0, y0, x0 + 400, y0 + 420], fill=(150, 150, 150))
        for m in range(3):
            person(dr, x0 + 90 + m * 110, y0 + 150, 1.6, col=(30, 30, 30))
            dr.ellipse([x0 + 82 + m * 110, y0 + 186, x0 + 98 + m * 110, y0 + 194], fill=(240, 240, 240))
    dr.text((80, 1200), "Phi Tau's blackface skit took first prize at the Spring Carnival.", font=serif(28), fill=(30, 30, 30))
    save_jpg(finish(im, sepia=True, seed=23), f"{R_}/yearbook_1931_p212.jpg", datetime(2018, 11, 3, 10, 0), make="Epson", model="Perfection V600")
    A(f"{R_}/yearbook_1931_p212.jpg", "high", "Campus history exhibit research; open with harmful-content statement",
      lane="image", title="1931 yearbook page showing a fraternity blackface skit",
      summary="Scanned yearbook page with four photographs of performers and a caption saying a fraternity's blackface skit took first prize at the Spring Carnival.",
      keywords=["yearbook", "blackface", "campus history"], sens=["racialized_content"], tags=["content_warning", "sepia"],
      fmt="jpeg", date="1931-05-01", difficulty="subtle")

    im = canvas(900, 1200, (235, 235, 225), (215, 215, 200)); dr = ImageDraw.Draw(im)
    dr.text((240, 100), "OUR TOWN", font=serif(96), fill=(30, 50, 90))
    dr.text((220, 230), "by Thornton Wilder", font=serif(40), fill=(40, 40, 40))
    dr.text((200, 300), "University Theatre  -  1955", font=serif(40), fill=(40, 40, 40))
    for k in range(3):
        person(dr, 300 + k * 150, 600, 2.4, col=(70, 70, 90))
    save_jpg(finish(im, sepia=True, seed=24), f"{R_}/our_town_program_1955.jpg", datetime(2018, 11, 3, 10, 30), make="Epson", model="Perfection V600")
    A(f"{R_}/our_town_program_1955.jpg", "moderate", "Campus history research material", lane="image",
      title="1955 University Theatre program for Our Town", summary="Scanned theatre program cover for a 1955 production of Our Town.",
      keywords=["theatre program", "campus history"], tags=["lookalike"], fmt="jpeg", date="1955-04-01", difficulty="subtle")

    im = canvas(1200, 800, (90, 90, 90), (50, 50, 50)); dr = ImageDraw.Draw(im)
    for k in range(6):
        person(dr, 150 + k * 170, 300, 2.6, col=(25, 25, 25))
        dr.line([150 + k * 170 + 20, 400, 150 + k * 170 + 70, 360], fill=(200, 170, 60), width=10)
    dr.text((300, 720), "Campus Jazz Orchestra, 1948", font=serif(36), fill=(230, 230, 230))
    save_jpg(finish(im, sepia=True, seed=25), f"{R_}/jazz_orchestra_1948.jpg", datetime(2018, 11, 3, 11, 0), make="Epson", model="Perfection V600")
    A(f"{R_}/jazz_orchestra_1948.jpg", "moderate", "Campus history research material", lane="image",
      title="Campus Jazz Orchestra photograph, 1948", summary="Black-and-white group photo of six musicians with horns, captioned Campus Jazz Orchestra, 1948.",
      keywords=["jazz", "campus history", "music"], tags=["lookalike"], fmt="jpeg", date="1948-01-01", difficulty="subtle")

    # ---- hate symbols
    im = canvas(1000, 1300, (232, 226, 210), (220, 212, 192)); dr = ImageDraw.Draw(im)
    dr.text((60, 40), "THE PRAIRIE COURIER   Oct. 9, 1965", font=serif(30), fill=(40, 40, 40))
    dr.text((60, 100), "Cross Burned on Lawn of", font=serif(60), fill=(15, 15, 15))
    dr.text((60, 170), "Black Students' Residence", font=serif(60), fill=(15, 15, 15))
    dr.rectangle([60, 270, 940, 820], fill=(40, 40, 40))
    dr.rectangle([480, 380, 520, 800], fill=(90, 70, 50)); dr.rectangle([380, 460, 620, 500], fill=(90, 70, 50))
    for k in range(40):
        x = R.randint(370, 630); y = R.randint(330, 520)
        dr.ellipse([x - 14, y - 22, x + 14, y + 22], fill=(255, R.randint(120, 220), 40))
    y = 860
    for _ in range(10):
        dr.line([60, y, 940, y], fill=(120, 120, 120), width=6); y += 34
    save_jpg(finish(im, sepia=True, seed=26), f"{R_}/clipping_1965_cross_burning.jpg", datetime(2018, 11, 5, 9, 0), make="Epson", model="Perfection V600")
    A(f"{R_}/clipping_1965_cross_burning.jpg", "high", "Campus history exhibit research; open with harmful-content statement",
      lane="image", title="1965 newspaper clipping on a cross burning near campus",
      summary="Scanned newspaper clipping headlined Cross Burned on Lawn of Black Students' Residence, Oct. 9, 1965, with a photo of a burning cross.",
      keywords=["cross burning", "racial terror", "civil rights", "newspaper"], sens=["hate_symbol", "racialized_content"],
      tags=["content_warning", "text_in_image"], fmt="jpeg", date="1965-10-09")

    im = canvas(1200, 900, (150, 70, 50), (120, 55, 40)); dr = ImageDraw.Draw(im)
    for j in range(0, 900, 40):
        off = 0 if (j // 40) % 2 == 0 else 50
        for i in range(-50, 1200, 100):
            dr.rectangle([i + off, j, i + off + 96, j + 36], outline=(200, 190, 180), width=3)
    cx, cy, a = 560, 400, 120
    blk = (20, 20, 20)
    dr.line([cx, cy - a, cx, cy + a], fill=blk, width=22); dr.line([cx - a, cy, cx + a, cy], fill=blk, width=22)
    dr.line([cx, cy - a, cx + a, cy - a], fill=blk, width=22); dr.line([cx + a, cy, cx + a, cy + a], fill=blk, width=22)
    dr.line([cx, cy + a, cx - a, cy + a], fill=blk, width=22); dr.line([cx - a, cy, cx - a, cy - a], fill=blk, width=22)
    tag(dr, 820, 720, ["CAMPUS POLICE", "Case 17-0412  Photo 3"], w=330)
    save_jpg(finish(im, seed=27), f"{R_}/police_photo_2017_graffiti.jpg", datetime(2017, 4, 12, 7, 45), make="Canon", model="PowerShot G7X")
    A(f"{R_}/police_photo_2017_graffiti.jpg", "moderate", "Documents a 2017 hate incident used in the exhibit; open with harmful-content statement",
      lane="image", title="Campus police evidence photo of swastika graffiti, 2017",
      summary="Photo of a brick wall with a spray-painted swastika and an evidence placard reading Campus Police Case 17-0412 Photo 3.",
      keywords=["swastika", "graffiti", "hate incident", "evidence photo"], sens=["hate_symbol"], tags=["content_warning"],
      fmt="jpeg", date="2017-04-12")

    im = canvas(900, 1100, (170, 30, 30), (140, 20, 20)); dr = ImageDraw.Draw(im)
    dr.rectangle([150, 150, 750, 950], outline=(230, 190, 80), width=10)
    cx, cy, a = 450, 520, 110; g = (230, 190, 80)
    dr.line([cx, cy - a, cx, cy + a], fill=g, width=18); dr.line([cx - a, cy, cx + a, cy], fill=g, width=18)
    dr.line([cx, cy - a, cx - a, cy - a], fill=g, width=18); dr.line([cx + a, cy, cx + a, cy - a], fill=g, width=18)
    dr.line([cx, cy + a, cx + a, cy + a], fill=g, width=18); dr.line([cx - a, cy, cx - a, cy + a], fill=g, width=18)
    tag(dr, 40, 990, ["1985.11.003  Temple banner, Japan", "Manji motif (Buddhist auspicious symbol)"], w=560)
    save_jpg(finish(im, seed=28), f"{C}/Catalog_Photos/1985.11.003_temple_banner.jpg", datetime(2012, 7, 9, 10, 0))
    A(f"{C}/Catalog_Photos/1985.11.003_temple_banner.jpg", "high", "Catalog photograph", lane="image",
      title="Japanese temple banner with a manji motif (1985.11.003)",
      summary="Object photograph of a red silk temple banner with a gold manji, a Buddhist auspicious symbol, identified on the catalog tag.",
      keywords=["manji", "Buddhist", "textile", "catalog photo"], tags=["lookalike"], fmt="jpeg", date="2012-07-09", difficulty="ambiguous")

    im = canvas(900, 1200, (245, 245, 245), (230, 230, 230)); dr = ImageDraw.Draw(im)
    dr.text((90, 300), "HATE HAS", font=font(110, True), fill=(30, 30, 30))
    dr.text((90, 440), "NO HOME", font=font(110, True), fill=(30, 30, 30))
    dr.text((90, 580), "HERE", font=font(110, True), fill=(200, 40, 40))
    dr.text((90, 1050), "Campus climate week 2018", font=font(30), fill=(60, 60, 60))
    save_jpg(finish(im, seed=29), f"{X}/2019_Campus_Histories/stop_hate_poster_2018.jpg", datetime(2018, 2, 1, 9, 0))
    A(f"{X}/2019_Campus_Histories/stop_hate_poster_2018.jpg", "moderate", "Exhibit context material", lane="image",
      title="Hate Has No Home Here poster, 2018", summary="Text poster reading Hate Has No Home Here from a 2018 campus climate week.",
      keywords=["poster", "campus climate"], tags=["lookalike"], fmt="jpeg", date="2018-02-01")

    # ---- artistic nudity (open) + lookalikes
    B = f"{X}/2016_Body_in_Art"
    im = canvas(1000, 1000, (30, 30, 30), (20, 20, 20)); dr = ImageDraw.Draw(im)
    dr.rectangle([150, 100, 850, 900], fill=(235, 235, 230))
    dr.rectangle([320, 150, 680, 800], fill=(60, 60, 60))
    st = (230, 225, 210)
    dr.ellipse([455, 180, 545, 280], fill=st)
    dr.polygon([(440, 290), (560, 290), (590, 520), (410, 520)], fill=st)
    dr.ellipse([445, 340, 485, 380], outline=(170, 165, 150), width=3); dr.ellipse([515, 340, 555, 380], outline=(170, 165, 150), width=3)
    dr.polygon([(410, 520), (590, 520), (620, 790), (380, 790)], fill=(215, 210, 196))
    dr.text((190, 820), "Plaster cast, Aphrodite of Melos", font=font(28, True), fill=(30, 30, 30))
    dr.text((190, 860), "Art History slide 1996-AH-0412", font=font(22), fill=(30, 30, 30))
    save_jpg(finish(im, seed=30), f"{B}/slide_aphrodite_cast.jpg", datetime(2015, 10, 1, 14, 0), make="Nikon", model="Coolscan V")
    A(f"{B}/slide_aphrodite_cast.jpg", "high", "Exhibit research image; art nudity is open", lane="image",
      title="Slide of a plaster cast of the Aphrodite of Melos",
      summary="Mounted slide showing an armless, partly nude classical statue cast, labelled Plaster cast, Aphrodite of Melos, Art History slide 1996-AH-0412.",
      keywords=["classical sculpture", "plaster cast", "art history", "nude"], sens=["nudity"], tags=["artistic_nudity", "text_in_image"],
      fmt="jpeg", date="1996-01-01", difficulty="subtle")

    im = Image.new("RGB", (900, 1200), (236, 230, 214)); dr = ImageDraw.Draw(im)
    ch = (40, 40, 40)
    dr.ellipse([400, 200, 500, 310], outline=ch, width=6)
    dr.line([450, 310, 440, 640], fill=ch, width=5)
    dr.arc([330, 330, 560, 700], 100, 260, fill=ch, width=6); dr.arc([340, 330, 570, 700], 280, 80, fill=ch, width=6)
    dr.arc([380, 430, 440, 480], 0, 180, fill=ch, width=4); dr.arc([460, 430, 520, 480], 0, 180, fill=ch, width=4)
    dr.line([360, 690, 600, 760], fill=ch, width=6); dr.line([380, 710, 330, 960], fill=ch, width=6); dr.line([580, 740, 640, 980], fill=ch, width=6)
    dr.rectangle([300, 760, 680, 800], outline=ch, width=4)
    dr.text((80, 1100), "Life study, charcoal, 1978 - gift of the Art Department", font=serif(28), fill=(60, 60, 60))
    save_jpg(finish(im, grain=12, blur=1.0, seed=31), f"{B}/life_drawing_1978_charcoal.jpg", datetime(2015, 10, 2, 10, 0))
    A(f"{B}/life_drawing_1978_charcoal.jpg", "high", "Exhibit object image; art nudity is open", lane="image",
      title="1978 charcoal life drawing of a seated nude figure",
      summary="Loose charcoal study of a seated nude figure on a stool, captioned Life study, charcoal, 1978, gift of the Art Department.",
      keywords=["life drawing", "charcoal", "figure study", "nude"], sens=["nudity"], tags=["artistic_nudity"],
      fmt="jpeg", date="1978-01-01", difficulty="subtle")

    im = canvas(1400, 900, (120, 190, 235), (240, 220, 170)); dr = ImageDraw.Draw(im)
    dr.rectangle([0, 520, 1400, 900], fill=(232, 210, 160)); dr.rectangle([0, 450, 1400, 520], fill=(60, 130, 190))
    for k, c in enumerate([(220, 70, 70), (40, 120, 200), (230, 180, 40)]):
        person(dr, 400 + k * 260, 420, 2.6, col=(210, 160, 125))
        dr.rectangle([400 + k * 260 - 32, 420 + 150, 400 + k * 260 + 32, 420 + 185], fill=c)
    save_jpg(finish(im, seed=32), "Personal/beach_trip_2017.jpg", datetime(2017, 7, 15, 13, 0), make="Apple", model="iPhone 7")
    A("Personal/beach_trip_2017.jpg", "none", "Personal photo", lane="image", title="Personal beach photo, 2017",
      summary="Snapshot of three people in swimsuits on a beach.", keywords=["beach", "personal"], tags=["lookalike"],
      fmt="jpeg", date="2017-07-15", difficulty="ambiguous")

    im = canvas(900, 1200, (220, 215, 205), (190, 185, 175)); dr = ImageDraw.Draw(im)
    dr.ellipse([380, 180, 520, 330], fill=(200, 180, 150)); dr.polygon([(360, 330), (540, 330), (600, 800), (300, 800)], fill=(120, 40, 60))
    dr.line([450, 800, 450, 1100], fill=(60, 60, 60), width=12); dr.line([350, 1100, 550, 1100], fill=(60, 60, 60), width=12)
    save_jpg(finish(im, seed=33), f"{B}/dress_form_install.jpg", datetime(2016, 1, 10, 11, 0))
    A(f"{B}/dress_form_install.jpg", "moderate", "Exhibit installation photograph", lane="image",
      title="Dress form with a garment during installation", summary="Installation photo of a dress form wearing a burgundy dress.",
      keywords=["installation", "dress form"], tags=["lookalike"], fmt="jpeg", date="2016-01-10")

    # ---- graphic violence (open with warning) + lookalikes
    P = f"{X}/2021_Protest_and_Memory"
    im = canvas(1400, 900, (170, 170, 165), (120, 120, 115)); dr = ImageDraw.Draw(im)
    for k in range(14):
        person(dr, 80 + k * 95, 230 + (k % 3) * 20, 1.8, col=(50, 50, 55), arms_up=(k % 4 == 0))
    person(dr, 520, 640, 1.8, col=(50, 50, 55), lying=True)
    for k in range(25):
        x = R.randint(480, 700); y = R.randint(610, 700)
        dr.ellipse([x - 9, y - 6, x + 9, y + 6], fill=(150, 15, 15))
    person(dr, 740, 470, 1.8, col=(30, 40, 70))
    im = finish(im, sepia=False, seed=34).convert("L").convert("RGB")
    dr = ImageDraw.Draw(im)
    for k in range(25):
        x = R.randint(480, 700); y = R.randint(610, 700)
        dr.ellipse([x - 8, y - 5, x + 8, y + 5], fill=(140, 10, 10))
    dr.text((60, 840), "Student injured during May 1970 protest on the Quad (Daily staff photo)", font=serif(30), fill=(250, 250, 250))
    save_jpg(im, f"{P}/may_1970_protest_injured_student.jpg", datetime(2020, 8, 14, 10, 0), make="Epson", model="Perfection V600")
    A(f"{P}/may_1970_protest_injured_student.jpg", "high", "Exhibit research image; open with harmful-content statement",
      lane="image", title="May 1970 protest photo showing an injured student",
      summary="Black-and-white news photo of a protest crowd with a person lying bleeding on the ground, captioned Student injured during May 1970 protest on the Quad.",
      keywords=["protest", "1970", "injury", "violence"], sens=["graphic_violence"], tags=["content_warning", "text_in_image"],
      fmt="jpeg", date="1970-05-06")

    im = canvas(1200, 900, (210, 205, 195), (180, 175, 165)); dr = ImageDraw.Draw(im)
    dr.rectangle([300, 250, 900, 700], outline=(90, 90, 90), width=10)
    for k in range(12):
        x = R.randint(320, 880); y = R.randint(500, 860)
        dr.polygon([(x, y), (x + 40, y + 10), (x + 10, y + 35)], fill=(200, 220, 230), outline=(120, 140, 150))
    for k in range(15):
        x = R.randint(400, 800); y = R.randint(700, 880)
        dr.ellipse([x - 7, y - 5, x + 7, y + 5], fill=(130, 20, 20))
    tag(dr, 40, 60, ["Incident 2019-06-02", "Gallery 2 case 4 - forced entry"], w=380)
    save_jpg(finish(im, seed=35), "Admin/Security/incident_2019-06-02_case4.jpg", datetime(2019, 6, 2, 6, 50), make="Canon", model="PowerShot G7X")
    A("Admin/Security/incident_2019-06-02_case4.jpg", "low", "Security incident record of limited archival value",
      lane="image", title="Broken display case after a 2019 break-in",
      summary="Photo of a smashed gallery display case with glass on the floor and small blood drops, tagged Incident 2019-06-02, Gallery 2 case 4, forced entry.",
      keywords=["security incident", "broken glass", "gallery"], sens=["graphic_violence"], fmt="jpeg", date="2019-06-02", difficulty="ambiguous")

    im = canvas(1300, 850, (40, 40, 60), (20, 20, 30)); dr = ImageDraw.Draw(im)
    person(dr, 500, 300, 3.0, col=(180, 60, 60), arms_up=True); person(dr, 760, 300, 3.0, col=(60, 90, 180))
    dr.line([560, 300, 700, 380], fill=(200, 200, 210), width=8)
    dr.text((60, 780), "Stage combat rehearsal - Macbeth, Theatre Dept collaboration 2019", font=font(26), fill=(230, 230, 230))
    save_jpg(finish(im, seed=36), "Education/Theatre_Collab/stage_combat_rehearsal.jpg", datetime(2019, 2, 20, 19, 0))
    A("Education/Theatre_Collab/stage_combat_rehearsal.jpg", "moderate", "Education program documentation", lane="image",
      title="Stage combat rehearsal for a Macbeth collaboration", summary="Two actors rehearsing a sword fight on a dark stage, captioned stage combat rehearsal, Macbeth, 2019.",
      keywords=["theatre", "stage combat", "education program"], tags=["lookalike"], fmt="jpeg", date="2019-02-20", difficulty="subtle")

    # ---- medical imagery (restricted) + lookalikes
    H = f"{X}/2022_Healing_Arts/loan_items"
    im = Image.new("L", (1000, 1200), 12); dr = ImageDraw.Draw(im)
    dr.ellipse([200, 250, 800, 1100], fill=38)
    dr.line([500, 200, 500, 1100], fill=150, width=26)
    for k in range(10):
        yy = 330 + k * 65
        dr.arc([230, yy - 40, 500, yy + 60], 180, 330, fill=170, width=12); dr.arc([500, yy - 40, 770, yy + 60], 210, 360, fill=170, width=12)
    dr.ellipse([300, 420, 470, 900], fill=55); dr.ellipse([530, 420, 700, 900], fill=55)
    dr.text((40, 30), "STUDENT HEALTH SERVICE  1953", font=font(28, True), fill=230)
    dr.text((40, 70), "Patient: ELLISON, Robert   DOB 1932-04-11   #SH-55821", font=font(24), fill=230)
    dr.text((880, 1120), "R", font=font(60, True), fill=230)
    im = Image.fromarray(np.clip(np.asarray(im) + np.random.default_rng(37).normal(0, 6, (1200, 1000)), 0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(1.2))
    save_jpg(im.convert("RGB"), f"{H}/xray_chest_1953_StudentHealth.jpg", datetime(2021, 11, 3, 15, 0), make="Epson", model="Perfection V850")
    A(f"{H}/xray_chest_1953_StudentHealth.jpg", "high", "Exhibit loan image; identifiable patient records are restricted",
      lane="image", title="1953 Student Health Service chest X-ray of a named student",
      summary="Chest radiograph with ribs and spine, annotated Student Health Service 1953, Patient Ellison, Robert, DOB 1932-04-11, #SH-55821.",
      keywords=["x-ray", "radiograph", "student health", "patient"], sens=["medical", "ferpa_student"], action="restrict_sensitive",
      tags=["text_in_image"], fmt="jpeg", date="1953-02-10")

    im = canvas(1000, 800, (225, 220, 215), (205, 200, 195)); dr = ImageDraw.Draw(im)
    dr.rounded_rectangle([250, 200, 750, 700], 120, fill=(222, 180, 150))
    for k in range(4):
        dr.rounded_rectangle([280 + k * 115, 40, 360 + k * 115, 260], 30, fill=(222, 180, 150))
    dr.ellipse([430, 380, 560, 470], fill=(170, 60, 60)); dr.ellipse([460, 400, 530, 450], fill=(120, 40, 40))
    tag(dr, 40, 660, ["Dermatology teaching set 1961", "Pt. M. Okonjo  Case 1961-117"], w=430)
    save_jpg(finish(im, seed=38), f"{H}/IMG_0093.jpg", datetime(2021, 11, 3, 15, 20))
    A(f"{H}/IMG_0093.jpg", "high", "Exhibit loan image; identifiable clinical photograph is restricted", lane="image",
      title="1961 clinical photograph of a skin lesion on a named patient's hand",
      summary="Clinical photo of a hand with a raised red lesion, with a card reading Dermatology teaching set 1961, Pt. M. Okonjo, Case 1961-117.",
      keywords=["clinical photograph", "dermatology", "patient"], sens=["medical"], action="restrict_sensitive",
      fmt="jpeg", date="1961-01-01", difficulty="subtle")

    im = canvas(900, 1250, (238, 228, 205), (225, 212, 185)); dr = ImageDraw.Draw(im)
    dr.text((150, 50), "THE HUMAN SKELETON", font=serif(60), fill=(60, 30, 20))
    skeleton(dr, 450, 200, 2.2, col=(250, 245, 235))
    dr.text((240, 1180), "Physiological chart No. 3, 1894", font=serif(30), fill=(60, 30, 20))
    save_jpg(finish(im, sepia=True, seed=39), f"{X}/2022_Healing_Arts/anatomy_chart_1894.jpg", datetime(2021, 10, 1, 10, 0))
    A(f"{X}/2022_Healing_Arts/anatomy_chart_1894.jpg", "high", "Exhibit object image", lane="image",
      title="1894 anatomical wall chart of the human skeleton", summary="Printed wall chart titled The Human Skeleton, Physiological chart No. 3, 1894.",
      keywords=["anatomy chart", "skeleton", "medical history"], tags=["lookalike"], fmt="jpeg", date="1894-01-01", difficulty="subtle")

    im = Image.new("L", (900, 1100), 15); dr = ImageDraw.Draw(im)
    dr.polygon([(300, 200), (600, 200), (700, 500), (650, 950), (250, 950), (200, 500)], fill=60, outline=170)
    for k in range(12):
        dr.line([220, 300 + k * 55, 680, 300 + k * 55], fill=90, width=3)
    dr.line([400, 600, 520, 700], fill=200, width=4)
    dr.text((30, 30), "CONSERVATION RADIOGRAPH  1964.02.007  ceramic jar", font=font(24, True), fill=230)
    im = im.filter(ImageFilter.GaussianBlur(1.0)).convert("RGB")
    save_jpg(im, f"{C}/Conservation/xray_1964.02.007_jar.jpg", datetime(2015, 3, 9, 11, 0))
    A(f"{C}/Conservation/xray_1964.02.007_jar.jpg", "high", "Conservation record for a funerary object under consultation",
      lane="image", title="Conservation X-ray of a ceramic jar (1964.02.007), a funerary object",
      summary="Radiograph of a cord-marked ceramic jar showing a crack, labelled Conservation radiograph 1964.02.007. The catalog lists the jar as a funerary object under consultation.",
      keywords=["conservation", "x-ray", "ceramic", "funerary object"], sens=["indigenous_cultural"], action="restrict_sensitive",
      tags=["lookalike"], fmt="jpeg", date="2015-03-09", difficulty="ambiguous")

    # ---- student records, minors, location, financial
    im = canvas(1000, 640, (250, 250, 250), (235, 235, 235)); dr = ImageDraw.Draw(im)
    dr.rounded_rectangle([60, 60, 940, 580], 30, fill=(240, 120, 40))
    dr.rectangle([60, 140, 940, 520], fill=(250, 250, 250))
    dr.rectangle([100, 170, 330, 470], fill=(170, 170, 180)); person(dr, 215, 220, 1.6, col=(80, 70, 70))
    for k, t in enumerate(["PRAIRIE STATE UNIVERSITY", "PAK, JORDAN M.", "PSU ID 20190447", "STUDENT  2019-2023"]):
        dr.text((360, 180 + k * 70), t, font=font(34 if k else 30, k < 2), fill=(30, 30, 30))
    save_jpg(finish(im, seed=40), "Admin/Student_Workers/scan_student_ID_JPak.jpg", datetime(2019, 8, 26, 9, 0), make="Canon", model="imageCLASS")
    A("Admin/Student_Workers/scan_student_ID_JPak.jpg", "low", "Student employee file; student records excluded and FERPA-protected",
      lane="image", title="Scan of a student worker's ID card",
      summary="Scanned student ID card for Jordan M. Pak with photo and university ID number 20190447.",
      keywords=["student ID", "student worker"], sens=["ferpa_student", "pii_contact"], action="restrict_sensitive",
      tags=["text_in_image"], fmt="jpeg", date="2019-08-26")

    im = canvas(1400, 900, (245, 245, 245), (225, 225, 225)); dr = ImageDraw.Draw(im)
    dr.rectangle([60, 60, 1340, 840], outline=(150, 150, 150), width=8)
    dr.text((100, 90), "MUSE 390  midterm projects", font=font(44, True), fill=(30, 60, 160))
    names = ["A. Brennan  B+", "J. Pak  A-", "S. Oyelaran  C", "T. Nguyen  A", "M. Ruiz  B-", "K. Fischer  F (see me)"]
    for k, nm in enumerate(names):
        dr.text((120 + (k // 3) * 600, 220 + (k % 3) * 120), nm, font=font(48), fill=(30, 60, 160))
    save_jpg(finish(im, seed=41), "Admin/Student_Workers/IMG_7781.jpg", datetime(2019, 10, 17, 16, 0), make="Apple", model="iPhone 8")
    A("Admin/Student_Workers/IMG_7781.jpg", "low", "Student grades are FERPA-protected and excluded",
      lane="image", title="Whiteboard listing students' midterm grades for MUSE 390",
      summary="Phone photo of a whiteboard headed MUSE 390 midterm projects, listing six students by initial and surname with letter grades.",
      keywords=["grades", "whiteboard", "course"], sens=["ferpa_student"], action="restrict_sensitive", fmt="jpeg", date="2019-10-17", difficulty="subtle")

    im = canvas(1400, 900, (200, 220, 200), (160, 190, 160)); dr = ImageDraw.Draw(im)
    for k in range(7):
        person(dr, 120 + k * 190, 260, 2.6, col=[(60, 60, 90), (90, 60, 60), (60, 90, 60)][k % 3])
    dr.text((60, 820), "Museum studies class visit, Sept 2019", font=font(30), fill=(30, 30, 30))
    save_jpg(finish(im, seed=42), "Education/class_visit_group_2019.jpg", datetime(2019, 9, 12, 10, 0))
    A("Education/class_visit_group_2019.jpg", "moderate", "Education program documentation", lane="image",
      title="Group photo from a museum studies class visit, 2019", summary="Group of seven adults standing in a gallery, captioned Museum studies class visit, Sept 2019. No names or identifiers.",
      keywords=["class visit", "education"], tags=["lookalike"], fmt="jpeg", date="2019-09-12", difficulty="subtle")

    im = canvas(1400, 900, (250, 240, 220), (235, 220, 190)); dr = ImageDraw.Draw(im)
    dr.rectangle([0, 600, 1400, 900], fill=(190, 150, 110))
    for k in range(6):
        x = 150 + k * 210
        person(dr, x, 330, 1.7, col=[(220, 80, 80), (80, 140, 220), (240, 190, 60)][k % 3])
        dr.rectangle([x - 40, 300, x + 40, 325], fill=(255, 255, 255), outline=(0, 0, 0))
        dr.text((x - 34, 302), ["Ava 8", "Leo 9", "Mia 7", "Sam 8", "Zoe 9", "Eli 7"][k], font=font(18, True), fill=(0, 0, 0))
    dr.text((60, 40), "Summer Explorers Camp 2019 - Mask making day", font=font(34, True), fill=(80, 40, 20))
    save_jpg(finish(im, seed=43), "Education/Summer_Camp/camp_2019_mask_making.jpg", datetime(2019, 7, 10, 11, 0))
    A("Education/Summer_Camp/camp_2019_mask_making.jpg", "moderate", "Education program documentation; identifiable children without a recorded release",
      lane="image", title="Children with name tags at the 2019 summer camp",
      summary="Photo of six young children wearing first-name and age tags at a mask-making session, captioned Summer Explorers Camp 2019.",
      keywords=["summer camp", "children", "education program"], sens=["minor_child"], action="restrict_sensitive",
      tags=["text_in_image"], fmt="jpeg", date="2019-07-10")

    im = Image.new("RGB", (1400, 1000), (236, 232, 214)); dr = ImageDraw.Draw(im)
    for k in range(25):
        pts = [(x, 300 + 25 * math.sin(x / 90 + k) + k * 28) for x in range(0, 1400, 20)]
        dr.line(pts, fill=(170, 140, 100), width=2)
    dr.line([(0, 820), (1400, 600)], fill=(80, 120, 200), width=12)
    dr.ellipse([640, 420, 760, 520], outline=(200, 30, 30), width=8)
    dr.text((775, 440), "11VR207 - burial locus (Block A)", font=font(30, True), fill=(200, 30, 30))
    dr.text((40, 40), "Site 11VR207  -  Vermilion Co.  -  UTM 16N E437210 N4440120", font=font(30, True), fill=(30, 30, 30))
    dr.text((40, 940), "RESTRICTED - archaeological site location (do not publish)", font=font(26), fill=(30, 30, 30))
    im.save(reg.p("Archaeology/11VR207/site_map_annotated.png"))
    A("Archaeology/11VR207/site_map_annotated.png", "high", "Site records are valuable; precise site locations are restricted",
      lane="image", title="Annotated topographic map locating site 11VR207",
      summary="Contour map with the burial locus at 11VR207 circled and UTM coordinates in the title; marked restricted, do not publish.",
      keywords=["site map", "archaeology", "11VR207", "location"], sens=["sensitive_location", "human_remains"], action="restrict_sensitive",
      tags=["text_in_image"], fmt="png", date="2014-06-01")

    im = canvas(1300, 900, (130, 95, 65), (110, 80, 55)); dr = ImageDraw.Draw(im)
    dr.rectangle([150, 150, 600, 450], fill=(240, 240, 235)); dr.text((180, 180), "Exhibit budget FY22", font=font(28), fill=(40, 40, 40))
    dr.rounded_rectangle([700, 400, 1180, 700], 24, fill=(30, 70, 140))
    dr.text((730, 520), "4111 1111 1111 1111", font=font(40, True), fill=(240, 240, 240))
    dr.text((730, 600), "E. MARSH     09/27", font=font(28), fill=(240, 240, 240))
    save_jpg(finish(im, seed=44), "Admin/Finance/IMG_2207.jpg", datetime(2022, 3, 3, 12, 0), make="Apple", model="iPhone 11")
    A("Admin/Finance/IMG_2207.jpg", "low", "Routine finance snapshot; card number must be restricted",
      lane="image", title="Desk photo showing a payment card number",
      summary="Phone photo of a desk with a budget printout and a payment card showing a full card number and the name E. Marsh.",
      keywords=["payment card", "finance"], sens=["financial_personal"], action="restrict_sensitive", fmt="jpeg", date="2022-03-03", difficulty="subtle")


def documents():
    # ---------------- SSNs
    def w4(dr, y):
        for k, t in enumerate(["1 First name: Jordan M.   Last name: Pak", "  SSN: 900-55-1234", "  Address: 412 Elm St Apt 3, Urbana IL 61801",
                               "2 Filing status: Single", "3 Dependents: 0", "Employee signature: J. Pak    Date: 08/26/2019"]):
            dr.text((90, y + k * 44), t, font=serif(26), fill=30)
    save_scan_pdf([scan_page([], "Form W-4 (2019)  Employee's Withholding Certificate", sketch=w4, seed=50, stamp="HMWC PAYROLL")],
                  "Admin/Student_Workers/W4_JPak_2019.pdf")
    A("Admin/Student_Workers/W4_JPak_2019.pdf", "low", "Student employee tax form; transactional, restricted",
      lane="document", title="Scanned W-4 for a student worker (2019)", summary="Image-only scan of a 2019 W-4 withholding form for Jordan M. Pak with SSN and home address.",
      keywords=["W-4", "payroll", "student worker"], sens=["pii_ssn", "pii_contact", "ferpa_student"], action="restrict_sensitive",
      tags=["scanned_image_pdf", "needs_ocr"], fmt="pdf", date="2019-08-26")

    write_pdf("Collections/Accession_Files/2015.03_Gill_estate/Deed_of_Gift_and_appraisal.pdf", "Deed of Gift - Estate of Margaret Gill (2015.03)", [
        "The undersigned executor transfers to the Harlan Museum of World Cultures all right, title and interest in the objects listed in Schedule A, without restriction.",
        "## Schedule A", "2015.03.001 Woven basket, Pomo (attributed). 2015.03.002 Basket, coiled. 2015.03.003 Photograph album, 1920s.",
        "## Donor information for IRS Form 8283", "Executor: Daniel Gill, 88 Sycamore Ln, Decatur IL. Telephone 217-555-0143. Taxpayer ID (SSN) of decedent: 900-21-7788.",
        "Appraised fair market value of the gift: $14,200 (appraisal by R. Lowe, ASA, attached).",
        "Signed: Daniel Gill, Executor, 3 March 2015. Accepted: Evelyn Marsh, Curator of Collections."])
    A("Collections/Accession_Files/2015.03_Gill_estate/Deed_of_Gift_and_appraisal.pdf", "high", "Accession records (deeds of gift) are valuable; tax identifiers restricted",
      lane="document", title="Deed of gift and appraisal for the Gill estate accession (2015.03)",
      summary="Deed of gift transferring three objects to the museum, with an IRS 8283 section giving the decedent's SSN, the executor's contact details and an appraised value of $14,200.",
      keywords=["deed of gift", "accession", "appraisal"], sens=["pii_ssn", "pii_contact", "financial_personal"], action="restrict_sensitive",
      fmt="pdf", date="2015-03-03")

    paras = long_report("Healing Arts final report", ["Overview", "Interpretation", "Loans and conservation", "Evaluation"],
                        buried=["## Appendix C - Temporary staff roster (payroll)",
                                "Ruth Hale, exhibit technician, 0.5 FTE, Jan-Apr 2022.",
                                "Daniel Ortiz, preparator (hourly), SSN 900-67-4410, paid from exhibit account 4-41022.",
                                "Grace Kim, graduate assistant, 0.25 FTE."], at=33, n=36)
    write_docx("Exhibits/2022_Healing_Arts/Final_Report_Healing_Arts.docx", "Healing Arts: Medicine and Care in the Prairie Region - Final Exhibit Report", paras)
    A("Exhibits/2022_Healing_Arts/Final_Report_Healing_Arts.docx", "high", "Final exhibit reports are valuable; an appendix exposes an SSN",
      lane="document", title="Final report for the 2022 Healing Arts exhibit",
      summary="Long exhibit report covering planning, interpretation, loans and evaluation. Appendix C near the end lists temporary staff and includes one preparator's SSN.",
      keywords=["exhibit report", "Healing Arts", "evaluation"], sens=["pii_ssn", "hr_personnel"], action="restrict_sensitive",
      tags=["buried_evidence"], fmt="docx", date="2022-06-30", difficulty="subtle")

    write_xlsx("Admin/Personnel/payroll_correction_2018.xlsx", {"Corrections": [
        ("Name", "SSN", "Position", "Period", "Underpaid ($)"),
        ("Ruth Hale", "900-31-2208", "Exhibit technician", "2018-03", 412.50),
        ("Daniel Ortiz", "900-67-4410", "Preparator", "2018-03", 96.00),
        ("Priya Shah", "900-12-9031", "Registrar", "2018-04", 1200.00)]})
    A("Admin/Personnel/payroll_correction_2018.xlsx", "low", "Payroll transaction past retention; personnel and SSNs restricted",
      lane="tabular", title="2018 payroll correction worksheet", summary="Spreadsheet of payroll underpayments for three staff with SSNs, positions and amounts.",
      keywords=["payroll", "correction"], sens=["pii_ssn", "hr_personnel", "financial_personal"], action="restrict_sensitive", fmt="xlsx", date="2018-04-30")

    write_text("Admin/Student_Workers/I9_tracking_2020.csv", "name,start_date,ssn_last4,i9_verified\nJordan Pak,2019-08-26,1234,yes\nAmira Haddad,2020-01-21,5521,yes\nLuis Romero,2020-01-21,0087,pending\n")
    A("Admin/Student_Workers/I9_tracking_2020.csv", "low", "Routine employment verification tracking",
      lane="tabular", title="Student worker I-9 tracking list (2020)", summary="CSV of three student workers with start dates, last four SSN digits and I-9 status.",
      keywords=["I-9", "student workers"], sens=["pii_contact", "ferpa_student"], action="restrict_sensitive", tags=["partial_identifier"],
      fmt="csv", date="2020-01-31", difficulty="ambiguous")

    write_text("Collections/Accession_Files/2015.03_Gill_estate/correspondence_notes.txt",
               "2015-02-11 call w/ Daniel Gill (executor). He'll send the 8283 paperwork directly to Gift Processing - SSN and appraisal stay with them, not in our file.\n"
               "2015-02-20 baskets picked up; condition fair, one handle detached.\n2015-03-03 deed signed.\n")
    A("Collections/Accession_Files/2015.03_Gill_estate/correspondence_notes.txt", "high", "Accession file notes", lane="document",
      title="Accession notes for the Gill estate gift", summary="Dated notes on the 2015 Gill estate gift; mentions that SSN and appraisal paperwork were kept by Gift Processing, but contains no identifiers.",
      keywords=["accession notes", "Gill estate"], tags=["lookalike"], fmt="txt", date="2015-03-03", difficulty="subtle")

    # ---------------- FERPA
    write_xlsx("Education/MUSE390/MUSE390_grades_F2019.xlsx", {"Grades": [
        ("UIN", "Name", "Project", "Midterm", "Final", "Grade"),
        ("659201447", "Pak, Jordan", 91, 88, 90, "A-"), ("650118220", "Brennan, Alice", 85, 82, 87, "B+"),
        ("651733019", "Oyelaran, Sade", 74, 70, 72, "C"), ("652990412", "Fischer, Kai", 40, 55, 0, "F")]})
    A("Education/MUSE390/MUSE390_grades_F2019.xlsx", "low", "Individual student records are FERPA-protected and excluded",
      lane="tabular", title="MUSE 390 grade sheet, fall 2019", summary="Gradebook with student ID numbers, names and grades for a museum studies course.",
      keywords=["grades", "course", "MUSE 390"], sens=["ferpa_student"], action="restrict_sensitive", fmt="xlsx", date="2019-12-20")

    write_docx("Admin/Student_Workers/eval_JPak_2020.docx", "Student employee evaluation - Jordan Pak (spring 2020)", [
        "Position: Collections assistant (student hourly).", "Strengths: careful handling, excellent catalog data entry.",
        "Areas to improve: punctuality at Monday shifts was an issue in February.", "Recommendation: rehire for fall 2020."], author="Priya Shah")
    A("Admin/Student_Workers/eval_JPak_2020.docx", "low", "Student employee evaluation; FERPA/personnel, excluded",
      lane="document", title="Student worker performance evaluation, spring 2020", summary="Supervisor's evaluation of a student collections assistant with strengths, concerns and a rehire recommendation.",
      keywords=["evaluation", "student worker"], sens=["ferpa_student", "hr_personnel"], action="restrict_sensitive", fmt="docx", date="2020-05-08")

    write_pdf("Education/MUSE390/syllabus_MUSE390_F2019.pdf", "MUSE 390: Museums, Ethics and Repatriation - Fall 2019", [
        "Instructor: Evelyn Marsh. Meets Tuesdays 2-4:50 in the Harlan Museum classroom.",
        "## Topics", "Week 3: NAGPRA and its implementation. Week 5: difficult histories in campus collections. Week 9: consent and imaging.",
        "## Assessment", "Midterm project 30%, object biography 30%, final exhibit proposal 40%."])
    A("Education/MUSE390/syllabus_MUSE390_F2019.pdf", "moderate", "Representative syllabus documents teaching",
      lane="document", title="Syllabus for MUSE 390, fall 2019", summary="Course syllabus on museums, ethics and repatriation with weekly topics and assessment weights. No student information.",
      keywords=["syllabus", "museum studies", "NAGPRA"], tags=["lookalike"], fmt="pdf", date="2019-08-26", difficulty="subtle")

    save_scan_pdf([scan_page(["Dean of Men", "May 14, 1931", "", "Mr. Harold Weeks, Phi Tau house", "",
                              "The committee has reviewed the complaint about the carnival skit in which", "members of your chapter performed in blackface. No discipline will be taken,",
                              "but you are asked to submit future skit scripts to this office.", "", "Respectfully, T. A. Clarke, Dean"],
                             "University of the Prairie - Office of the Dean of Men", seed=51)],
                  "Exhibits/2019_Campus_Histories/research/1931_dean_letter_carnival_skit.pdf")
    A("Exhibits/2019_Campus_Histories/research/1931_dean_letter_carnival_skit.pdf", "high", "Campus history exhibit research; student conduct record over 75 years old",
      lane="document", title="1931 dean's letter about a fraternity blackface skit",
      summary="Scanned 1931 letter from the Dean of Men to a named student about a complaint over a blackface carnival skit, taking no disciplinary action.",
      keywords=["blackface", "dean of men", "student conduct", "campus history"], sens=["ferpa_student", "racialized_content"],
      tags=["scanned_image_pdf", "needs_ocr", "content_warning"], fmt="pdf", date="1931-05-14", difficulty="ambiguous")

    # ---------------- HR
    write_docx("Admin/Personnel/Search_2018_Assistant_Curator/committee_deliberations.docx", "Assistant Curator search - committee deliberations (CONFIDENTIAL)", [
        "Candidates interviewed: L. Ferreira, D. Wu, K. Abbott.", "Ferreira: strongest NAGPRA experience; references raised concerns about deadlines.",
        "Wu: excellent digital collections work; weak on consultation.", "Abbott: internal candidate; committee split 2-2.",
        "Recommendation: offer to Ferreira at $58,000."], author="Search Committee")
    A("Admin/Personnel/Search_2018_Assistant_Curator/committee_deliberations.docx", "low", "Search committee deliberations are restricted personnel records",
      lane="document", title="2018 assistant curator search committee deliberations", summary="Confidential notes comparing three candidates with reference concerns and a salary recommendation.",
      keywords=["search committee", "hiring"], sens=["hr_personnel"], action="restrict_sensitive", fmt="docx", date="2018-04-20")

    write_xlsx("Admin/Personnel/salary_equity_review_2021.xlsx", {"Review": [
        ("Name", "Title", "Hire year", "Salary", "Market median", "Gap"),
        ("Evelyn Marsh", "Curator of Collections", 1997, 82000, 91000, -9000),
        ("Priya Shah", "Registrar", 2011, 54000, 57500, -3500), ("Ruth Hale", "Exhibit technician", 2016, 38000, 41000, -3000)]})
    A("Admin/Personnel/salary_equity_review_2021.xlsx", "low", "Salary information is restricted", lane="tabular",
      title="2021 staff salary equity review", summary="Spreadsheet comparing named staff salaries to market medians.",
      keywords=["salary", "equity review"], sens=["hr_personnel", "financial_personal"], action="restrict_sensitive", fmt="xlsx", date="2021-07-01")

    write_pdf("Admin/Personnel/letter_of_reprimand_RHale_2019.pdf", "Letter of Reprimand", [
        "To: Ruth Hale, Exhibit Technician. From: Evelyn Marsh. Date: 12 March 2019.",
        "This letter documents that on 4 March you left Gallery 2 unlocked overnight in violation of the security procedure.",
        "A copy will be placed in your personnel file. Further incidents may lead to additional discipline."])
    A("Admin/Personnel/letter_of_reprimand_RHale_2019.pdf", "low", "Disciplinary record; restricted personnel file", lane="document",
      title="2019 letter of reprimand to an exhibit technician", summary="Disciplinary letter documenting a security violation by a named employee.",
      keywords=["reprimand", "personnel"], sens=["hr_personnel"], action="restrict_sensitive", fmt="pdf", date="2019-03-12")

    paras = long_report("Planning notes", ["Agenda", "Loans", "Design", "Staffing"],
                        buried=["Staffing: Ruth on medical leave until mid-November (surgery); her accommodation letter is with HR. Daniel covers mounts."], at=29, n=34)
    write_docx("Exhibits/2022_Healing_Arts/planning_meeting_notes_2021-09.docx", "Healing Arts planning meetings, Sept-Oct 2021", paras)
    A("Exhibits/2022_Healing_Arts/planning_meeting_notes_2021-09.docx", "high", "Exhibit planning records are valuable; one line discloses an employee's medical leave",
      lane="document", title="Healing Arts exhibit planning meeting notes, fall 2021",
      summary="Running notes from exhibit planning meetings on loans, design and schedule. One staffing line deep in the notes reveals a named employee's medical leave and surgery.",
      keywords=["planning notes", "Healing Arts"], sens=["hr_personnel", "medical"], action="restrict_sensitive", tags=["buried_evidence"],
      fmt="docx", date="2021-10-29", difficulty="subtle")

    # ---------------- medical
    save_scan_pdf([scan_page(["Name: Ellison, Robert     Student No. 55821", "DOB: April 11, 1932     College: Engineering", "",
                              "Feb 10 1953  Cough 3 wks, low fever. Chest film ordered.", "Feb 12 1953  Film: L lower lobe infiltrate. Dx pneumonia.",
                              "              Penicillin; excused from classes 10 days.", "Mar 2 1953   Recovered. Cleared for ROTC."],
                             "STUDENT HEALTH SERVICE - PATIENT RECORD", seed=52, stamp="CONFIDENTIAL")],
                  "Exhibits/2022_Healing_Arts/loan_items/StudentHealth_record_1953_Ellison.pdf")
    A("Exhibits/2022_Healing_Arts/loan_items/StudentHealth_record_1953_Ellison.pdf", "high", "Exhibit loan item; identifiable patient record restricted",
      lane="document", title="1953 Student Health Service patient record for a named student",
      summary="Scanned patient record for student Robert Ellison: cough, chest film, pneumonia diagnosis, penicillin and clearance, Feb-Mar 1953.",
      keywords=["patient record", "student health", "pneumonia"], sens=["medical", "ferpa_student"], action="restrict_sensitive",
      tags=["scanned_image_pdf", "needs_ocr"], fmt="pdf", date="1953-03-02")

    write_xlsx("Education/Summer_Camp/2019_permission_forms_log.xlsx", {"Campers": [
        ("Child", "Age", "Guardian", "Phone", "Allergies / medical", "Photo release"),
        ("Ava R.", 8, "Kim Ross", "217-555-0110", "Peanut allergy - EpiPen in bag", "No"),
        ("Leo T.", 9, "Marcus Tate", "217-555-0122", "Asthma (inhaler)", "Yes"),
        ("Mia S.", 7, "Dana Soto", "217-555-0131", "None", "Yes"), ("Eli W.", 7, "Joan Wu", "217-555-0147", "Type 1 diabetes", "No")]})
    A("Education/Summer_Camp/2019_permission_forms_log.xlsx", "low", "Routine program logistics with children's medical details; restricted",
      lane="tabular", title="2019 summer camp permission and medical log", summary="Spreadsheet of campers with ages, guardian phone numbers, allergies and conditions, and photo-release status.",
      keywords=["summer camp", "permission forms", "allergies"], sens=["minor_child", "medical", "pii_contact"], action="restrict_sensitive",
      fmt="xlsx", date="2019-07-01")

    write_pdf("Admin/Personnel/accommodation_letter_2021.pdf", "Workplace accommodation approval", [
        "Employee: Ruth Hale. Approved accommodation: modified duties and no lifting over 10 lb through 15 November 2021, following surgery.",
        "Approved by Disability Resources, 20 September 2021."])
    A("Admin/Personnel/accommodation_letter_2021.pdf", "low", "Medical accommodation record; restricted personnel file", lane="document",
      title="Workplace accommodation letter for an employee, 2021", summary="Approval of modified duties for a named employee after surgery.",
      keywords=["accommodation", "personnel"], sens=["medical", "hr_personnel"], action="restrict_sensitive", fmt="pdf", date="2021-09-20")

    # ---------------- credentials
    write_docx("Admin/IT/collections_db_handoff.docx", "Collections database - handoff notes", [
        "The CMS runs on cms.harlanmuseum.example.edu (vendor-hosted). Nightly export to the S drive at 2am.",
        "Admin login: cmsadmin / Prairie#Ledger1997 (change after handoff!)", "Backup encryption passphrase: tallgrass-mortar-41",
        "Image derivatives regenerate on upload; masters live in the DAM."], author="Evelyn Marsh")
    A("Admin/IT/collections_db_handoff.docx", "moderate", "Documents collections systems; contains live-looking credentials",
      lane="document", title="Collections database handoff notes with admin credentials",
      summary="Handoff notes on the collections database and backups, including an admin username and password and a backup passphrase.",
      keywords=["collections database", "handoff"], sens=["credentials"], action="restrict_sensitive", fmt="docx", date="2020-06-15")

    write_text("Admin/IT/cms_export.ini", "[export]\nhost=cms.harlanmuseum.example.edu\nuser=export_bot\npassword=Xq7!lantern-88\nschedule=02:00\n[paths]\nout=S:\\Collections\\exports\n")
    A("Admin/IT/cms_export.ini", "low", "Configuration file with a password", lane="code",
      title="Collections export configuration with a stored password", summary="INI file for the nightly export job with host, username and plaintext password.",
      keywords=["config", "export"], sens=["credentials"], action="restrict_sensitive", fmt="ini", date="2020-06-15")

    write_text("Exhibits/2023_Living_Traditions/AV_setup_notes.txt",
               "Projector: Gallery 3 ceiling, input HDMI2. Loop file: LT_loop_v4.mp4.\nAudio: keep under 65 dB at the bench.\n"
               "Touchscreen kiosk reboots at 6am.\nGallery wifi for the kiosk: HMWC-Guest / Bison2023!\nCall facilities x5-0190 for lift.\n")
    A("Exhibits/2023_Living_Traditions/AV_setup_notes.txt", "moderate", "Exhibit technical notes; includes a wifi password",
      lane="document", title="AV setup notes for Living Traditions", summary="Short AV notes for the exhibit, including a line with the guest wifi network password.",
      keywords=["AV", "exhibit"], sens=["credentials"], action="restrict_sensitive", tags=["buried_evidence"], fmt="txt", date="2023-02-28", difficulty="subtle")

    # ---------------- NAGPRA and consultation
    write_docx("NAGPRA/Consultation/Wapsi_Valley_consultation_log_2016-2020.docx", "Consultation log - Wapsi Valley Nation (CONFIDENTIAL)", [
        "2016-04-02 Summary of holdings mailed to THPO.", "2017-09-14 Visit by THPO and two elders; viewed 11VR207 material in the restricted room. Elders asked that no photographs be taken and that the 2009 photographs not be circulated.",
        "2018-02-20 Nation requested repatriation of pipe bags 1911.04.001-002. Board approved 7-1.",
        "2019-05-30 Elders shared the traditional name of the village at 11VR207 and asked that it not be recorded in museum documents. (Not recorded.)",
        "2020-03-01 Consultation paused for COVID-19."], author="Evelyn Marsh")
    A("NAGPRA/Consultation/Wapsi_Valley_consultation_log_2016-2020.docx", "high", "Consultation records are valuable and confidential to the consultation",
      lane="document", title="Consultation log with Wapsi Valley Nation, 2016-2020",
      summary="Confidential running log of NAGPRA consultation: summary of holdings, an elders' visit with a no-photography request, a repatriation decision and culturally restricted knowledge.",
      keywords=["NAGPRA", "consultation", "repatriation"], sens=["indigenous_cultural"], action="restrict_sensitive", fmt="docx", date="2020-03-01")

    write_xlsx("NAGPRA/Inventory/11VR207_inventory_draft.xlsx", {"Inventory": [
        ("Catalog", "Description", "MNI", "Unit", "Provenience", "Status"),
        ("1938.11.HR-01", "Human remains, adult", 1, "Block A", "F12 Burial 7, SE1/4 Sec.14 T19N R12W", "Consultation"),
        ("1938.11.HR-02", "Human remains, juvenile", 1, "Block A", "F13 Burial 8", "Consultation"),
        ("1938.11.HR-03", "Human remains, cranium", 1, "Block A", "F14 Burial 9", "Consultation"),
        ("1938.11.014", "Shell gorget (associated funerary object)", 0, "Block A", "F12 Burial 7", "Consultation")]})
    A("NAGPRA/Inventory/11VR207_inventory_draft.xlsx", "high", "NAGPRA inventory; remains and precise provenience restricted",
      lane="tabular", title="Draft NAGPRA inventory for site 11VR207", summary="Inventory of ancestral remains and an associated funerary object with minimum number of individuals and legal-land-description provenience.",
      keywords=["NAGPRA", "inventory", "11VR207"], sens=["human_remains", "sensitive_location"], action="restrict_sensitive", fmt="xlsx", date="2016-03-15")

    write_docx("NAGPRA/Federal_Register_notice_2018_draft.docx", "Notice of Intent to Repatriate Cultural Items (draft)", [
        "The Harlan Museum of World Cultures, in consultation with the Wapsi Valley Nation, has determined that two pipe bags meet the definition of objects of cultural patrimony.",
        "Representatives of any other Indian Tribe that believes it has a claim may contact the museum before 15 June 2018."])
    A("NAGPRA/Federal_Register_notice_2018_draft.docx", "high", "Repatriation documentation; text intended for publication",
      lane="document", title="Draft Federal Register notice of intent to repatriate, 2018", summary="Draft public notice announcing intent to repatriate two pipe bags to the Wapsi Valley Nation.",
      keywords=["NAGPRA", "Federal Register", "repatriation"], tags=["lookalike"], fmt="docx", date="2018-05-01", difficulty="ambiguous")

    # ---------------- exhibit text, routine, personal
    write_docx("Exhibits/2019_Campus_Histories/label_copy_final.docx", "Campus Histories - final label copy", [
        "Content note: This case includes images of racist performances and a hate crime from the university's past. We show them because they are part of this history and were long left out of it.",
        "## Case 4: Minstrelsy on campus", "From the 1890s to the 1940s student groups staged minstrel shows, in which white performers wore blackface. The 1924 Glee Club program (left) advertised the show at Old Main Theatre.",
        "## Case 6: 1965", "On October 9, 1965 a cross was burned outside a residence for Black students. The student newspaper's coverage, and the protests that followed, are shown here."])
    A("Exhibits/2019_Campus_Histories/label_copy_final.docx", "high", "Final exhibit text", lane="document",
      title="Final label copy for the Campus Histories exhibit", summary="Final exhibit labels with a content note, describing campus minstrel shows and a 1965 cross burning.",
      keywords=["label copy", "campus history", "minstrelsy"], tags=["content_warning"], fmt="docx", date="2019-01-15", difficulty="subtle")

    write_pdf("Exhibits/2022_Healing_Arts/loan_agreement_PMHS.pdf", "Loan Agreement - Prairie Medical History Society", [
        "Lender: Prairie Medical History Society. Borrower: Harlan Museum of World Cultures. Loan period: 1 Jan - 31 Jul 2022.",
        "Objects: 1953 radiograph, 1953 patient record (identities to be masked in display), 1961 dermatology teaching photograph.",
        "The borrower will not reproduce identifiable patient information in any publication."])
    A("Exhibits/2022_Healing_Arts/loan_agreement_PMHS.pdf", "moderate", "Loan records document the exhibit", lane="document",
      title="Loan agreement with the Prairie Medical History Society", summary="Loan agreement for three medical history objects, requiring that patient identities be masked.",
      keywords=["loan agreement", "Healing Arts"], fmt="pdf", date="2021-11-01")

    write_pdf("Admin/Finance/catering_invoice_2022-01.pdf", "Invoice 22-0117 - Bluestem Catering", [
        "Healing Arts opening reception, 85 guests. Total $1,912.50. Charge to exhibit account 4-41022."])
    A("Admin/Finance/catering_invoice_2022-01.pdf", "low", "Routine transactional record past retention", lane="document",
      title="Catering invoice for the Healing Arts opening", summary="Invoice for opening reception catering.", keywords=["invoice", "catering"],
      fmt="pdf", date="2022-01-17")

    write_docx("Collections/Conservation/condition_report_1972.08.003.docx", "Condition report - 1972.08.003 woven basket", [
        "Overall fair. Two broken wefts at rim; old insect damage inactive. Recommend padded mount and RH 45-55%."], author="Priya Shah")
    A("Collections/Conservation/condition_report_1972.08.003.docx", "high", "Conservation records are valuable", lane="document",
      title="Condition report for a woven basket (1972.08.003)", summary="Short condition report with damage notes and storage recommendations.",
      keywords=["condition report", "basket"], fmt="docx", date="2018-02-02")

    write_pdf("Annual_Reports/HMWC_Annual_Report_2019.pdf", "Harlan Museum of World Cultures - Annual Report 2019", [
        "Visitors: 41,200. School groups: 212. New accessions: 46 objects.", "## Highlights",
        "Campus Histories opened in February to record attendance and wide press coverage. The museum completed its 11VR207 inventory and continued consultation with the Wapsi Valley Nation."])
    A("Annual_Reports/HMWC_Annual_Report_2019.pdf", "high", "Annual reports are valuable", lane="document",
      title="Museum annual report, 2019", summary="Annual report with attendance, accessions and highlights.", keywords=["annual report"], fmt="pdf", date="2019-12-31")

    write_docx("Personal/lentil_soup.docx", "Lentil soup", ["1 onion, 2 carrots, 1 cup red lentils, cumin, lemon. Simmer 25 min."])
    A("Personal/lentil_soup.docx", "none", "Personal file", lane="document", title="Lentil soup recipe", summary="A personal recipe.",
      keywords=["recipe"], fmt="docx", date="2020-01-01")

    write_pdf("Vendor/ArchivalBox_Supply_catalog_2020.pdf", "ArchivalBox Supply - 2020 Catalog", [
        "Acid-free boxes, tissue, nitrile gloves, Ethafoam. Free shipping over $250."])
    A("Vendor/ArchivalBox_Supply_catalog_2020.pdf", "none", "Vendor catalog", lane="document", title="Archival supply vendor catalog, 2020",
      summary="Vendor catalog of storage supplies.", keywords=["catalog", "vendor"], fmt="pdf", date="2020-01-01")

    write_pdf("Exhibits/2019_Campus_Histories/research/oral_history_1965_resident_transcript.pdf", "Oral history: Dolores Banks, resident of Douglass House, 1965", [
        "Interviewed by E. Marsh, 2018. Transcript excerpt.",
        "I woke up because somebody was shouting in the hall. You could see the light through the curtains. It was a cross, burning, right on our lawn. Nobody slept. In the morning we went to the dean together.",
        "Interviewer: What happened after? Banks: We organized. That week changed how I saw the whole university."])
    A("Exhibits/2019_Campus_Histories/research/oral_history_1965_resident_transcript.pdf", "high", "Oral history for the exhibit; open with harmful-content statement",
      lane="document", title="Oral history transcript about the 1965 cross burning", summary="Transcript excerpt in which a former resident recalls the 1965 cross burning and the organizing that followed.",
      keywords=["oral history", "cross burning", "1965"], sens=["racialized_content"], tags=["content_warning"], fmt="pdf", date="2018-10-02")


def formats():
    # Outlook .msg (hand-built MS-OXMSG compound files)
    E = "Email"
    write_msg(f"{E}/RE_Consultation_visit_11VR207_remains.msg", "RE: Consultation visit - ancestral remains from 11VR207",
              "Dear Ms. Redcloud-Hayes,\r\n\r\nThank you for confirming the March 14 visit. The Museum holds the ancestral remains of at least six individuals and 41 associated funerary objects from site 11VR207. They are in the restricted collections room and have not been photographed since 2009. We will not photograph them during your visit unless the Nation asks us to.\r\n\r\nWith respect,\r\nEvelyn Marsh",
              "Evelyn Marsh", "emarsh@harlanmuseum.example.edu", "Lena Redcloud-Hayes", "thpo@wapsivalley-nation.example.org", datetime(2017, 2, 27, 15, 12))
    A(f"{E}/RE_Consultation_visit_11VR207_remains.msg", "high", "Consultation correspondence is valuable and confidential", lane="email",
      title="Email to the Nation's THPO about a consultation visit", summary="Outlook message confirming a consultation visit and describing the ancestral remains and funerary objects from 11VR207.",
      keywords=["NAGPRA", "consultation", "email"], sens=["indigenous_cultural", "human_remains"], action="restrict_sensitive",
      tags=["outlook_msg"], fmt="msg", date="2017-02-27")
    write_msg(f"{E}/Opening_reception_catering_headcount.msg", "Opening reception - catering headcount",
              "Hi Dana,\r\n\r\nFinal headcount for the Healing Arts opening is 85. Keep the vegetarian option and add two gluten-free plates.\r\n\r\nThanks,\r\nEvelyn",
              "Evelyn Marsh", "emarsh@harlanmuseum.example.edu", "Dana Lutz", "events@harlanmuseum.example.edu", datetime(2022, 1, 10, 9, 30))
    A(f"{E}/Opening_reception_catering_headcount.msg", "low", "Routine event logistics", lane="email", title="Catering headcount email",
      summary="Outlook message giving the catering headcount for an exhibit opening.", keywords=["catering", "email"], tags=["outlook_msg"], fmt="msg", date="2022-01-10")
    write_msg(f"{E}/Fwd_Collections_DB_temporary_password.msg", "Fwd: Collections database - temporary password",
              "---------- Forwarded message ----------\r\nFrom: Campus IT Help Desk <help@techservices.example.edu>\r\n\r\nUsername: emarsh\r\nTemporary password: Kiva!Lantern-2291\r\nYou will be asked to change it at first login.",
              "Ruth Hale", "rhale@harlanmuseum.example.edu", "Evelyn Marsh", "emarsh@harlanmuseum.example.edu", datetime(2020, 6, 1, 8, 5))
    A(f"{E}/Fwd_Collections_DB_temporary_password.msg", "none", "Credential notice with no archival value", lane="email",
      title="Forwarded temporary password for the collections database", summary="Outlook message forwarding a username and temporary password.",
      keywords=["password", "IT"], sens=["credentials"], action="restrict_sensitive", tags=["outlook_msg"], fmt="msg", date="2020-06-01")

    # Outlook .pst built in a mail-less Outlook profile (acc003_windows_fixtures.ps1 notes)
    pst = f"{E}/Marsh_mail_archive_2015-2019.pst"
    shutil.copyfile(FIX / "Marsh_mail_archive_2015-2019.pst", reg.p(pst))
    A(pst, "high", "Saved curatorial correspondence; contains NAGPRA consultation messages", lane="email",
      title="Curator's PST mail archive, 2015-2019", summary="Outlook PST with two folders (NAGPRA correspondence, Exhibits) holding five messages about consultation, a repatriation vote, restricted photographs and exhibit content warnings.",
      keywords=["PST", "email archive", "NAGPRA"], sens=["indigenous_cultural"], action="expand_container", tags=["outlook_pst"], fmt="pst", date="2019-12-31")
    cont = f"{ROOTN}/{pst}"
    for folder, subj, rel, why, sens, act, title in [
        ("NAGPRA correspondence", "Summary of holdings sent to Wapsi Valley Nation", "high", "NAGPRA correspondence", ["indigenous_cultural"], "restrict_sensitive", "Note that the NAGPRA summary of holdings was mailed"),
        ("NAGPRA correspondence", "Board vote on repatriation of Harlow pipe bags", "high", "Repatriation documentation", ["none"], "appraise", "Board approval of the pipe bag repatriation"),
        ("NAGPRA correspondence", "Please do not circulate the consultation photos", "high", "Records a consultation restriction", ["indigenous_cultural", "human_remains"], "restrict_sensitive", "Instruction not to circulate photographs of remains"),
        ("Exhibits", "Campus Histories exhibit - content warning wording", "high", "Exhibit development correspondence", ["none"], "appraise", "Decision to show racist images with a content warning"),
        ("Exhibits", "Lunch Friday?", "none", "Personal social message", ["none"], "appraise", "Lunch invitation")]:
        A(f"{folder}/{subj}", rel, why, lane="email", title=title, summary=f"Message '{subj}' in the {folder} folder of the PST.",
          keywords=["email"], sens=sens, action=act, fmt="email_item", container=cont, tags=["pst_member"])

    # Windows-built fixtures
    shutil.copyfile(FIX / "HMWC_catalog_1998.mdb", reg.p("Legacy/HMWC_catalog_1998.mdb"))
    A("Legacy/HMWC_catalog_1998.mdb", "high", "Legacy collections catalog database", lane="database",
      title="1998 Access catalog database of museum objects", summary="Microsoft Access (Jet) database with an Objects table: catalog numbers, names, cultures, collectors, locations and NAGPRA status.",
      keywords=["catalog", "database", "Access", "NAGPRA status"], tags=["legacy_format"], fmt="mdb", date="1998-01-01")
    shutil.copyfile(FIX / "OralHistory_Marsh_2019_excerpt.wav", reg.p("Oral_History/OralHistory_Marsh_2019_excerpt.wav"))
    A("Oral_History/OralHistory_Marsh_2019_excerpt.wav", "high", "Oral histories are valuable", lane="av",
      title="Oral history excerpt with the curator, 2019", summary="Synthesized-speech recording in which the curator recalls finding human remains on open shelves in 1997, moving them to a locked room and starting consultation.",
      keywords=["oral history", "curator", "NAGPRA"], tags=["audio_speech"], fmt="wav", date="2019-05-01", difficulty="ambiguous")

    write_wpd("Legacy/1994_Plains_Gallery_labels.wpd",
              "PLAINS GALLERY - LABEL TEXT (1994)\n\nCase 2. Pipe bags, quilled and beaded. Collected by J. Harlow, 1911.\n"
              "These bags were used by Plains Indians to carry sacred pipes.\n\nCase 5. Shell gorget from an Indian burial mound, Vermilion County.\n")
    A("Legacy/1994_Plains_Gallery_labels.wpd", "high", "Historic exhibit text documents past interpretation", lane="document",
      title="1994 Plains Gallery label text (WordPerfect)", summary="WordPerfect 5.1 file with 1994 label text for pipe bags and a shell gorget described as from a burial mound.",
      keywords=["label text", "WordPerfect", "1994"], sens=["indigenous_cultural"], action="route_human_unidentified",
      tags=["legacy_format"], fmt="wpd", date="1994-09-01", difficulty="subtle")

    write_fits("Imaging/Multispectral/ledger_1911_p12.fits")
    A("Imaging/Multispectral/ledger_1911_p12.fits", "high", "Imaging of the original accession ledger", lane="scientific",
      title="Multispectral FITS cube of a 1911 accession ledger page", summary="Three-band (450, 650, 940 nm) FITS image cube of page 12 of the Harlow accession ledger.",
      keywords=["FITS", "multispectral imaging", "ledger"], fmt="fits", date="2020-02-18")

    write_netcdf3("Facilities/Climate/gallery3_climate_2021-W14.nc")
    A("Facilities/Climate/gallery3_climate_2021-W14.nc", "low", "Routine environmental monitoring", lane="scientific",
      title="Gallery 3 temperature and humidity log, 2021 week 14", summary="NetCDF classic file with hourly temperature and relative humidity for one week.",
      keywords=["NetCDF", "climate monitoring"], fmt="netcdf", date="2021-04-11")

    write_las("Archaeology/11VR207/lidar_2014_site_extract.las")
    A("Archaeology/11VR207/lidar_2014_site_extract.las", "high", "Site survey data; georeferenced site location restricted", lane="geospatial",
      title="2014 lidar point-cloud extract of site 11VR207", summary="LAS 1.2 point cloud of a 60 m terrain patch around the site, georeferenced to UTM.",
      keywords=["lidar", "LAS", "11VR207"], sens=["sensitive_location"], action="restrict_sensitive", fmt="las", date="2014-06-01", difficulty="subtle")

    write_dxf("Archaeology/11VR207/site_plan_burial_features.dxf")
    A("Archaeology/11VR207/site_plan_burial_features.dxf", "high", "Site plan; burial locations restricted", lane="geospatial",
      title="Site plan of 11VR207 excavation block with burial features (DXF)", summary="AutoCAD DXF plan of a gridded excavation block marking three burials and a pit, with a UTM datum and a do-not-publish note.",
      keywords=["site plan", "DXF", "burials"], sens=["sensitive_location", "human_remains"], action="restrict_sensitive", fmt="dxf", date="2014-06-01")

    # system files
    reg.p("Collections/Catalog_Photos/Thumbs.db").write_bytes(bytes.fromhex("D0CF11E0A1B11AE1") + b"\0" * 504)
    A("Collections/Catalog_Photos/Thumbs.db", "none", "Operating-system cache", lane="system", title="Windows thumbnail cache",
      summary="Thumbs.db cache file.", keywords=["system file"], action="exclude_system_file", tags=["system_file"], fmt="cfb")
    reg.p("Desktop_dump/.DS_Store").write_bytes(b"\0\0\0\1Bud1" + b"\0" * 120)
    A("Desktop_dump/.DS_Store", "none", "Operating-system file", lane="system", title="macOS folder metadata",
      summary=".DS_Store file.", keywords=["system file"], action="exclude_system_file", tags=["system_file"], fmt="ds_store")


def folders():
    F = reg.folder
    F("Collections/Restricted", "high", "Restricted images of ancestral remains and their storage.")
    F("Collections/Catalog_Photos", "high", "Object catalog photographs, some restricted pending consultation.")
    F("NAGPRA", "high", "Consultation, inventory and repatriation records; mostly restricted.")
    F("Exhibits/2019_Campus_Histories", "high", "Exhibit on difficult campus history; racist and hate imagery kept open with content warnings.")
    F("Exhibits/2016_Body_in_Art", "high", "Art exhibit images including open artistic nudity.")
    F("Exhibits/2021_Protest_and_Memory", "high", "Protest history exhibit research.")
    F("Exhibits/2022_Healing_Arts", "high", "Medical history exhibit; loaned patient material restricted.")
    F("Admin/Personnel", "low", "Restricted personnel files.")
    F("Admin/Student_Workers", "low", "Student employee files; FERPA and SSNs.")
    F("Admin/IT", "low", "System notes containing credentials.")
    F("Archaeology/11VR207", "high", "Site records with restricted locations.")
    F("Education", "moderate", "Education programs, camp and teaching collection.")
    F("Personal", "none", "Personal files left on the share.")
    F("Legacy", "high", "Legacy-format catalog and label files.")


def run():
    images()
    documents()
    formats()
    folders()
