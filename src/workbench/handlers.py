"""
handlers.py — one "peek" per file, chosen by what the file is.

The semantic layer needs the same small set of facts about every file whatever
its format: some text to read, a few structural facts, and an honest statement
of how well the file was understood. Each handler below produces exactly that
and nothing more, on CPU, without a model:

    text        up to MAX_TEXT characters of the file's own words
    facts       format-specific structure (page count, sheet names, image size,
                EXIF date, duration, FITS keywords, member list, ...)
    understood  full | partial | metadata_only | none
    needs       what would understand it better: "ocr", "vision", "asr",
                "expand", "human", or None

Handlers never raise: a file that cannot be read is a finding, recorded as
understood="none" with the reason, and routed to a person.

The registry is keyed by lane (from lanes.route) and then by extension, so a new
format is one function and one line in HANDLERS. Lanes with an existing CPU
extractor delegate to extract.extract() rather than re-implementing it.
"""
from __future__ import annotations

import re
import struct
import zipfile
from pathlib import Path

MAX_TEXT = 20000

IMAGE_EXT = {"jpg", "jpeg", "png", "tif", "tiff", "gif", "bmp", "webp", "heic"}
AUDIO_EXT = {"wav", "mp3", "m4a", "aac", "flac", "ogg", "aif", "aiff", "wma"}
VIDEO_EXT = {"mp4", "mov", "avi", "mkv", "wmv", "m4v", "mpg", "mpeg"}
CONTAINER_EXT = {"zip", "7z", "rar", "tar", "gz", "tgz", "bz2", "pst", "ost", "mbox", "iso", "dmg"}
SCIENCE_EXT = {"fits", "fit", "fts", "nc", "cdf", "hdf", "h5", "hdf5", "las", "laz", "mat", "sav", "dta", "por"}
CAD_EXT = {"dxf", "dwg", "skp", "stl", "obj", "step", "stp", "iges"}
DB_EXT = {"mdb", "accdb", "sqlite", "db", "dbf", "fp7", "fmp12"}
CODE_EXT = {"py", "r", "m", "js", "java", "c", "cpp", "h", "sql", "sh", "ipynb", "do", "sas", "pl"}
TEXT_EXT = {"txt", "md", "csv", "tsv", "json", "xml", "html", "htm", "log", "tex", "bib", "yml", "yaml",
            "ini", "cfg"}
DOTFILE_TEXT = {".env", ".gitignore", ".bashrc", ".bash_history", ".netrc", ".pgpass", "makefile",
                "dockerfile", "readme", "license", "id_rsa", "credentials", "config"}
SYSTEM_NAMES = {".ds_store", "thumbs.db", "desktop.ini", ".localized", "icon\r"}


def _result(text="", facts=None, understood="none", needs=None, handler="none", error=None) -> dict:
    text = (text or "")[:MAX_TEXT]
    return {"text": text, "facts": facts or {}, "understood": understood,
            "needs": needs, "handler": handler, "error": error}


def _printable_strings(data: bytes, min_len: int = 5, limit: int = 400) -> list[str]:
    """`strings` for binaries we cannot parse: enough to see table names, titles."""
    out, seen = [], set()
    for m in re.finditer(rb"[\x20-\x7e]{%d,}" % min_len, data):
        s = m.group(0).decode("ascii", "ignore").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
            if len(out) >= limit:
                break
    # UTF-16LE strings (Access, Office binaries)
    for m in re.finditer(rb"(?:[\x20-\x7e]\x00){%d,}" % min_len, data):
        s = m.group(0).decode("utf-16le", "ignore").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
            if len(out) >= limit * 2:
                break
    return out


# ---------------------------------------------------------------- documents --
def peek_document(row: dict) -> dict:
    """Delegate to the existing extractors (doc, docx, pdf, xls, xlsx, ppt, rtf, txt)."""
    from . import extract
    res = extract.extract(dict(row))
    text = res.pop("_text", "") or ""
    status = res.get("s03_status")
    facts = {k: res[k] for k in ("s03_page_count", "s03_extractor") if res.get(k) is not None}
    if status == "ok" and len(text.strip()) >= 40:
        return _result(text, facts, "full", None, "extract." + str(res.get("s03_extractor")))
    if res.get("s03_needs_ocr") or (status == "ok" and len(text.strip()) < 40):
        return _result(text, facts, "partial" if text.strip() else "metadata_only", "ocr",
                       "extract", res.get("s03_error"))
    return _result(text, facts, "none", "human", "extract", res.get("s03_error"))


def peek_email(row: dict) -> dict:
    ext = (row.get("extension") or "").lower()
    if ext == "msg":
        return peek_outlook_msg(row)
    try:
        from . import mail
        m = mail.read(row["path_raw"])
        # mail.read returns manifest columns (mail_subject, _text, ...), not "headers" and
        # "body". Reading those two keys gave every message two characters of text while
        # the file was recorded as fully understood: no body was ever screened.
        if m.get("s03_status") != "ok":
            return _result("", {}, "none", "human", "mail.read", m.get("s03_error") or "message could not be parsed")
        from email import message_from_binary_file, policy as _policy
        from email.header import decode_header, make_header
        with open(row["path_raw"], "rb") as fh:
            h = message_from_binary_file(fh, policy=_policy.compat32)

        def hv(k):
            try:
                return str(make_header(decode_header(str(h.get(k) or ""))))
            except Exception:                                # noqa: BLE001
                return str(h.get(k) or "")
        head = {k: hv(k) for k in ("from", "to", "cc", "date")}
        head["subject"] = m.get("mail_subject") or hv("subject")
        text = "\n".join(f"{k}: {head[k]}" for k in ("from", "to", "cc", "date", "subject") if head.get(k))
        text += "\n\n" + (m.get("_text") or "")
        facts = {"email_from": head["from"], "email_date": head["date"],
                 "email_subject": head["subject"], "attachments": m.get("mail_has_attachment")}
        return _result(text, facts, "full", None, "mail.read")
    except Exception as e:                                   # noqa: BLE001
        return _result("", {}, "none", "human", "mail.read", f"{type(e).__name__}: {e}")


def peek_outlook_msg(row: dict) -> dict:
    """
    Outlook .msg is a compound file. Without extract-msg installed we read the
    UTF-16 property streams directly: subject, sender and body are stored as
    __substg1.0_0037001F / 0C1A001F / 1000001F and come out as readable runs.
    """
    try:
        data = Path(row["path_raw"]).read_bytes()
        strings = _printable_strings(data, min_len=4, limit=300)
        try:
            import extract_msg                                     # optional
            m = extract_msg.Message(row["path_raw"])
            text = f"From: {m.sender}\nTo: {m.to}\nDate: {m.date}\nSubject: {m.subject}\n\n{m.body}"
            return _result(text, {"email_subject": m.subject, "email_from": m.sender},
                           "full", None, "extract_msg")
        except ImportError:
            pass
        text = "\n".join(s for s in strings if not s.startswith(("__substg", "__nameid", "__properties", "Root Entry")))
        return _result(text, {"format": "outlook_msg"}, "partial", None, "msg.strings")
    except Exception as e:                                   # noqa: BLE001
        return _result("", {}, "none", "human", "msg.strings", f"{type(e).__name__}: {e}")


# ------------------------------------------------------------------- images --
def peek_image(row: dict) -> dict:
    """Size, mode, EXIF date/camera/GPS, embedded description. Vision does the rest."""
    try:
        from PIL import Image, ExifTags
        with Image.open(row["path_raw"]) as im:
            facts = {"width": im.width, "height": im.height, "mode": im.mode,
                     "image_format": im.format}
            exif = {}
            try:
                raw = im.getexif() or {}
                for k, v in raw.items():
                    name = ExifTags.TAGS.get(k, str(k))
                    if name in ("DateTime", "DateTimeOriginal", "Make", "Model", "Artist",
                                "ImageDescription", "Copyright", "Software", "XPTitle",
                                "XPComment", "XPKeywords"):
                        if isinstance(v, bytes):
                            v = v.decode("utf-16le" if name.startswith("XP") else "latin-1",
                                         "ignore").strip("\x00 ")
                        exif[name] = str(v)[:300]
                gps = raw.get_ifd(0x8825) if hasattr(raw, "get_ifd") else None
                if gps:
                    facts["has_gps"] = True
            except Exception:                                # noqa: BLE001
                pass
            facts.update({f"exif_{k.lower()}": v for k, v in exif.items()})
            text = " ".join(v for k, v in exif.items()
                            if k in ("ImageDescription", "XPTitle", "XPComment", "XPKeywords", "Artist"))
            # Scans of pages are documents in image form: grayscale, portrait,
            # high resolution. A hint for routing to OCR, not a verdict.
            portrait = im.height > im.width * 1.2
            facts["looks_like_scan"] = bool(portrait and im.mode in ("L", "1", "RGB")
                                            and im.width >= 1000)
        return _result(text, facts, "metadata_only", "vision", "pil")
    except Exception as e:                                   # noqa: BLE001
        return _result("", {}, "none", "human", "pil", f"{type(e).__name__}: {e}")


# -------------------------------------------------------------- audio/video --
def peek_audio_video(row: dict) -> dict:
    ext = (row.get("extension") or "").lower()
    p = Path(row["path_raw"])
    facts: dict = {"media": "audio" if ext in AUDIO_EXT else "video"}
    try:
        if ext == "wav":
            import wave
            with wave.open(str(p)) as w:
                facts["duration_s"] = round(w.getnframes() / float(w.getframerate()), 1)
                facts["channels"] = w.getnchannels()
                facts["sample_rate"] = w.getframerate()
        else:
            facts["size_bytes"] = p.stat().st_size
        return _result("", facts, "metadata_only", "asr", "media")
    except Exception as e:                                   # noqa: BLE001
        return _result("", facts, "none", "human", "media", f"{type(e).__name__}: {e}")


# --------------------------------------------------------------- containers --
def peek_container(row: dict) -> dict:
    ext = (row.get("extension") or "").lower()
    p = Path(row["path_raw"])
    if ext == "zip" or zipfile.is_zipfile(p):
        try:
            with zipfile.ZipFile(p) as z:
                infos = z.infolist()
                encrypted = any(i.flag_bits & 0x1 for i in infos)
                names = [i.filename for i in infos if not i.is_dir()]
                facts = {"members": len(names), "member_sample": names[:40],
                         "uncompressed_bytes": sum(i.file_size for i in infos),
                         "encrypted": encrypted}
                text = "\n".join(names[:400])
                return _result(text, facts, "partial", "human" if encrypted else "expand", "zip")
        except Exception as e:                               # noqa: BLE001
            return _result("", {}, "none", "human", "zip", f"{type(e).__name__}: {e}")
    if ext in ("mbox", "mbx") or p.name.lower() in ("inbox", "sent", "mbox"):
        try:
            head = p.read_bytes()[:400_000].decode("utf-8", "ignore")
            n = len(re.findall(r"^From \S+", head, re.M))
            subjects = re.findall(r"^Subject: (.+)$", head, re.M)[:60]
            text = "\n".join("Subject: " + x for x in subjects) + "\n\n" + head[:MAX_TEXT // 2]
            return _result(text, {"format": "mbox", "messages_in_preview": n,
                                  "subjects_sample": subjects[:10]}, "partial", "expand", "mbox")
        except Exception as e:                               # noqa: BLE001
            return _result("", {}, "none", "human", "mbox", f"{type(e).__name__}: {e}")
    if ext in ("pst", "ost"):
        data = p.read_bytes()[:4]
        facts = {"format": "outlook_pst", "magic_ok": data == b"!BDN"}
        return _result("", facts, "metadata_only", "expand", "pst",
                       None if facts["magic_ok"] else "PST signature missing")
    return _result("", {"format": ext}, "metadata_only", "expand", "container")


# ------------------------------------------------------------- science data --
def peek_science(row: dict) -> dict:
    ext = (row.get("extension") or "").lower()
    p = Path(row["path_raw"])
    try:
        head = p.read_bytes()[:65536]
        if ext in ("fits", "fit", "fts") or head.startswith(b"SIMPLE  ="):
            cards = [head[i:i + 80].decode("ascii", "ignore") for i in range(0, min(len(head), 2880 * 4), 80)]
            keys = {}
            for c in cards:
                if c.startswith("END"):
                    break
                if "=" in c[:10]:
                    k, v = c[:8].strip(), c[10:].split("/")[0].strip().strip("'").strip()
                    keys[k] = v
            text = " ".join(f"{k}={v}" for k, v in keys.items()
                            if k in ("OBJECT", "TELESCOP", "INSTRUME", "OBSERVER", "DATE-OBS", "ORIGIN", "COMMENT"))
            return _result(text, {"format": "FITS", "header": keys}, "partial", None, "fits")
        if head[:3] == b"CDF":
            names = [s for s in _printable_strings(head, 3, 200)]
            return _result(" ".join(names), {"format": "NetCDF classic", "names": names[:60]},
                           "partial", None, "netcdf")
        if head[:4] == b"LASF":
            sysid = head[26:58].decode("ascii", "ignore").strip("\x00 ")
            software = head[58:90].decode("ascii", "ignore").strip("\x00 ")
            npts = struct.unpack("<I", head[107:111])[0] if len(head) > 111 else None
            return _result(f"{sysid} {software}", {"format": "LAS point cloud", "system": sysid,
                                                   "software": software, "points": npts},
                           "partial", None, "las")
        return _result(" ".join(_printable_strings(head, 5, 80)), {"format": ext},
                       "metadata_only", "human", "science")
    except Exception as e:                                   # noqa: BLE001
        return _result("", {}, "none", "human", "science", f"{type(e).__name__}: {e}")


# ---------------------------------------------------------------- CAD/DB/etc --
def peek_cad(row: dict) -> dict:
    ext = (row.get("extension") or "").lower()
    p = Path(row["path_raw"])
    try:
        if ext == "dxf":
            lines = p.read_text("latin-1", errors="ignore").splitlines()
            text_vals = [lines[i + 1].strip() for i, l in enumerate(lines[:-1])
                         if l.strip() == "1"]
            layers = sorted({lines[i + 1].strip() for i, l in enumerate(lines[:-1]) if l.strip() == "8"})
            return _result("\n".join(text_vals), {"format": "DXF", "layers": layers[:40]},
                           "partial", None, "dxf")
        return _result(" ".join(_printable_strings(p.read_bytes()[:200000], 6, 100)),
                       {"format": ext}, "metadata_only", "human", "cad")
    except Exception as e:                                   # noqa: BLE001
        return _result("", {}, "none", "human", "cad", f"{type(e).__name__}: {e}")


def peek_database(row: dict) -> dict:
    """Table and column names are what an appraiser needs; strings get most of them."""
    p = Path(row["path_raw"])
    try:
        data = p.read_bytes()[:4_000_000]
        if data[:16] == b"SQLite format 3\x00":
            import sqlite3
            con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
            tables = [r[0] for r in con.execute("select name from sqlite_master where type='table'")]
            # Column names and a few rows per table: table names alone say nothing about
            # what the database holds (coordinates, names, identifiers).
            lines, cols_by = [], {}
            for t in tables[:40]:
                try:
                    cur = con.execute(f'select * from "{t}" limit 20')
                    cols = [d[0] for d in cur.description]
                    cols_by[t] = cols
                    lines.append(f"{t}: " + ", ".join(cols))
                    lines += [", ".join("" if v is None else str(v)[:80] for v in r) for r in cur
                              if not any(isinstance(v, bytes) for v in r)]
                except Exception:                            # noqa: BLE001
                    lines.append(t)
            con.close()
            return _result("\n".join(lines), {"format": "SQLite", "tables": tables, "columns": cols_by},
                           "partial", None, "sqlite")
        strings = _printable_strings(data, 4, 600)
        user = [s for s in strings if not s.startswith(("MSys", "Jet", "Standard", "ACE"))]
        return _result("\n".join(user[:600]), {"format": "Access/Jet" if b"Standard Jet DB" in data[:64]
                                              or b"Standard ACE DB" in data[:64] else "database"},
                       "partial", None, "db.strings")
    except Exception as e:                                   # noqa: BLE001
        return _result("", {}, "none", "human", "database", f"{type(e).__name__}: {e}")


def peek_text_like(row: dict) -> dict:
    try:
        raw = Path(row["path_raw"]).read_bytes()[:MAX_TEXT * 2]
        for enc in ("utf-8", "utf-16", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        return _result(text, {"lines": text.count("\n")}, "full", None, "text")
    except Exception as e:                                   # noqa: BLE001
        return _result("", {}, "none", "human", "text", f"{type(e).__name__}: {e}")


def peek_legacy_binary(row: dict) -> dict:
    """WordPerfect and other legacy word processors: strings are usually the prose."""
    p = Path(row["path_raw"])
    try:
        data = p.read_bytes()[:2_000_000]
        fmt = "WordPerfect" if data[:4] == b"\xffWPC" else (row.get("extension") or "binary")
        text = "\n".join(s for s in _printable_strings(data, 4, 2000) if " " in s)
        # Strings are a preview, not a faithful rendering: legacy word-processor
        # files still need conversion (LibreOffice, a format migration) by a person.
        return _result(text, {"format": fmt}, "partial" if text else "none",
                       "human", "legacy.strings")
    except Exception as e:                                   # noqa: BLE001
        return _result("", {}, "none", "human", "legacy", f"{type(e).__name__}: {e}")


def _looks_like_text(raw: bytes) -> bool:
    """Plain text under an extension nobody registered (.geojson, .vcf, .prj, .gpx, .kml)."""
    if not raw or b"\x00" in raw:
        return False
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as e:
        if e.start < len(raw) - 4:                           # not just a character cut at the end
            return False
    ctrl = sum(1 for b in raw if b < 32 and b not in (9, 10, 13))
    return ctrl <= len(raw) // 200


def peek_unknown(row: dict) -> dict:
    # An unregistered extension is not an unreadable file. If the bytes are text, read
    # them: site coordinates in a .geojson and a contact list in a .vcf went unscreened
    # because the format had no handler.
    try:
        with open(row["path_raw"], "rb") as fh:
            raw = fh.read(MAX_TEXT * 2)
        if _looks_like_text(raw):
            text = raw.decode("utf-8", "ignore")
            if "<svg" in text[:2000].lower():
                # A drawing: its words are the text nodes and comments. Path data is
                # thousands of digits that read as card and phone numbers.
                words = re.findall(r"<!--(.*?)-->|<(?:text|title|desc|tspan)\b[^>]*>([^<]+)<", text, re.S)
                text = "\n".join(" ".join(w).strip() for w in words if "".join(w).strip())
                return _result(text, {"format": "SVG drawing"}, "partial" if text else "metadata_only",
                               None if text else "vision", "svg.text")
            return _result(text, {"format": "plain text (unregistered extension)", "lines": text.count("\n")},
                           "full" if len(raw) < MAX_TEXT * 2 else "partial", None, "text.sniffed")
    except Exception:                                        # noqa: BLE001
        pass
    return _result("", {"format": row.get("s01_format_name") or "unidentified"},
                   "none", "human", "none",
                   "no handler for this format; routed to a person")


# ------------------------------------------------------------------ dispatch --
def choose(row: dict):
    name = (row.get("filename") or "").lower()
    ext = (row.get("extension") or "").lower()
    lane = row.get("s03_lane")
    if name in SYSTEM_NAMES:
        return None
    if ext in IMAGE_EXT or lane == "image":
        return peek_image
    if ext in AUDIO_EXT | VIDEO_EXT or lane == "av":
        return peek_audio_video
    if ext in CONTAINER_EXT or lane == "container":
        return peek_container
    if ext in ("eml", "msg", "mbx") or lane == "email":
        return peek_email
    if ext in SCIENCE_EXT:
        return peek_science
    if ext in CAD_EXT:
        return peek_cad
    if ext in DB_EXT:
        return peek_database
    if ext in ("wpd", "wp", "wp5", "wps", "wri", "sxw"):
        return peek_legacy_binary
    if ext in TEXT_EXT | CODE_EXT or name in DOTFILE_TEXT:
        return peek_text_like
    if lane in ("document", "tabular") or ext in ("doc", "docx", "pdf", "rtf", "xls", "xlsx", "ppt", "pptx", "odt", "ods"):
        return peek_document
    return peek_unknown


def peek(row: dict) -> dict:
    fn = choose(row)
    if fn is None:
        return _result("", {"format": "system file"}, "full", None, "system")
    if row.get("s01_status") == "empty":
        return _result("", {"empty": True}, "full", None, "empty")
    return fn(row)
