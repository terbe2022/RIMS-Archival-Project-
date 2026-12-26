"""Gaps found by scoring the three synthetic accessions against their keys (2026-12-26)."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from workbench import handlers, semantic, triage  # noqa: E402


def test_email_body_is_read(tmp_path):
    p = tmp_path / "m.eml"
    p.write_text("From: A <a@x.example>\nTo: B <b@x.example>\nSubject: Leave\n\nMy diagnosis means FMLA leave from May.\n")
    r = handlers.peek_email({"path_raw": str(p), "extension": "eml"})
    assert r["understood"] == "full" and "diagnosis" in r["text"] and "a@x.example" in r["text"]
    assert r["facts"]["email_subject"] == "Leave"


def test_text_under_an_unregistered_extension_is_read(tmp_path):
    p = tmp_path / "sites.geojson"
    p.write_text('{"type": "Point", "coordinates": [-88.6431, 40.0712]}')
    r = handlers.peek_unknown({"path_raw": str(p)})
    assert r["understood"] == "full" and "40.0712" in r["text"]
    b = tmp_path / "blob.bin"
    b.write_bytes(bytes(range(256)) * 4)
    assert handlers.peek_unknown({"path_raw": str(b)})["understood"] == "none"


def test_sqlite_columns_and_rows_are_read(tmp_path):
    p = tmp_path / "d.sqlite"
    con = sqlite3.connect(p)
    con.execute("create table sites (code text, latitude real, longitude real)")
    con.execute("insert into sites values ('BRF', 40.55241, -88.01672)")
    con.commit(); con.close()
    r = handlers.peek_database({"path_raw": str(p)})
    assert "latitude" in r["text"] and "40.55241" in r["text"]


def test_quoted_lat_key_is_a_location_cue():
    lex = semantic.load_taxonomy("sensitivity_lexicon.json")
    hits = semantic.sensitivity('{"survey": "x", "lat": 40.0712, "lon": -88.6431}', "a/site.json", lex)
    assert any(h["category"] == "sensitive_location" and h["strength"] == "strong" for h in hits)


def _rec(uid, path, understood="metadata_only", needs="vision", sens=(), dup=None):
    return {"file_uid": uid, "path": path, "understood": understood, "needs": needs, "sensitivity": list(sens),
            "pii": {}, "duplicate_of": dup, "structural_exclusion": None, "handler": "pil"}


def test_unread_content_is_not_reported_open_and_copies_share_access():
    strong = [{"category": "racialized_content", "strength": "strong", "cues": ["minstrel"]}]
    recs = [_rec("a", "Programs/minstrel_show_1931.jpg", sens=strong), _rec("b", "Desktop/scan0007.jpg", dup="a"),
            _rec("c", "IMG_0093.jpg"), _rec("d", "notes.txt", understood="full", needs=None)]
    acc = triage._access_by_content(recs, {"racialized_content": "warn"})
    assert acc["a"][0] == "warn" and acc["b"][0] == "warn" and "same content as" in acc["b"][1][0]
    assert acc["c"][0] == "not_assessed" and acc["d"][0] == "open"
