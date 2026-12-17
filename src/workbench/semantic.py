"""
semantic.py — one described record per file: the layer triage reads.

For every file, from the handler's peek and nothing else:

    title, summary          extractive (sentences from the file), never invented
    keywords                TF-IDF against the rest of the accession
    categories              what kind of record it is (taxonomy/content_categories.json)
    sensitivity             cues needing judgment, each with the words that matched
    pii                     what identifiers it holds, where (form field labels),
                            and whether it reads as a form
    dates, people           years and date range found; capitalised names (noisy)
    understood / needs      how well the CPU pass understood it, and what would
                            understand it better (ocr, vision, asr, expand, human)
    uncertainty             reasons a model or a person should look

All of it is deterministic. A model, when one is configured, is spent only on
the records that ask for it (see `select_for_model`), and its output is stored
beside the deterministic fields, never over them, so a reviewer can always see
what came from the file and what came from a model.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path, PurePosixPath

from . import redaction
from .handlers import CODE_EXT

TAXONOMY = Path(__file__).parent / "taxonomy"
SEMANTIC_VERSION = "sem-0.1.0"

_STOP = set("""a about above after again against all also am an and any are as at be because been
before being below between both but by can could did do does doing down during each few for from
further had has have having he her here hers herself him himself his how i if in into is it its
itself just me more most my myself no nor not now of off on once only or other our ours ourselves
out over own same she should so some such than that the their theirs them themselves then there
these they this those through to too under until up very was we were what when where which while
who whom why will with would you your yours yourself yourselves per via may might must shall
one two three page pages file files doc docx pdf xlsx new please thanks thank dear sincerely
regards re fw fwd sent subject date""".split())

PII_POLICY = {
    "ssn": "pii_ssn", "student_id": "ferpa_student", "health": "medical",
    "credential": "credentials", "compensation": "hr_personnel",
    "account": "financial_personal", "card": "financial_personal",
    "passport": "pii_ssn", "driver_license": "pii_ssn",
    "dob": "pii_contact", "phone": "pii_contact", "email": "pii_contact",
    "address": "pii_contact", "ip": "pii_contact",
}

_FORM_LINE = re.compile(r"^\s*([A-Z][A-Za-z /#().'-]{1,40})\s*[:：]\s*(\S.*)?$", re.M)
_BLANK = re.compile(r"_{4,}|\[\s?\]|☐|☑|\(\s\)")
_YEAR = re.compile(r"\b(1[6-9]\d\d|20[0-4]\d)\b")
_DATE = re.compile(r"\b(?:\d{1,2}[/-]\d{1,2}[/-](?:19|20)?\d\d|(?:19|20)\d\d-\d\d-\d\d|"
                   r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? \d{1,2},? (?:19|20)\d\d)\b")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z\-']{2,}", (text or "").lower()) if w not in _STOP]


def load_taxonomy(name: str, override: str | None = None) -> dict:
    path = Path(override) if override else TAXONOMY / name
    data = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for k, v in data.items():
        if k.startswith("_"):
            continue
        if isinstance(v, dict):
            out[k] = {kk: [c.lower() for c in vv] for kk, vv in v.items()}
        else:
            out[k] = [c.lower() for c in v]
    return out


def _cue_hits(text_l: str, cues: list[str]) -> list[str]:
    hits = []
    for c in cues:
        if c.startswith("re:"):
            m = re.search(c[3:], text_l, re.I)
            if m:
                hits.append(m.group(0))
        elif " " in c or not c.isalpha():
            if c in text_l:
                hits.append(c)
        elif re.search(r"\b" + re.escape(c) + r"(?:s|es)?\b", text_l):
            hits.append(c)
    return hits


def _snippet(text: str, term: str, width: int = 70) -> str:
    i = text.lower().find(term)
    if i < 0:
        return ""
    s, e = max(0, i - width), min(len(text), i + len(term) + width)
    return re.sub(r"\s+", " ", text[s:e]).strip()


def categories(text: str, path: str, taxonomy: dict) -> list[dict]:
    blob = f"{path} {text[:8000]}".lower()
    out = []
    for cat, cues in taxonomy.items():
        hits = _cue_hits(blob, cues)
        if not hits:
            continue
        score = min(1.0, len(hits) / 4)
        if score >= 0.5 or len(hits) >= 2:
            out.append({"category": cat, "score": round(score, 2), "cues": hits[:6]})
    return sorted(out, key=lambda d: -d["score"])[:4]


def sensitivity(text: str, path: str, lexicon: dict, use_path: bool = True,
                read: bool = True) -> list[dict]:
    """
    Cue matches with evidence, split into "contains" and "topic" words.

    Path counts: an archivist who files something under Restricted/ or names it
    Burial7_crop is telling us what it holds. When the file's content could not
    be read (an image, a scan), its name and folder are the only evidence, so a
    'contains' word there is enough for a strong cue.
    """
    out = []
    path_sp = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", path or "")          # StudentHealth -> Student Health
    path_l = re.sub(r"[_\-./]+", " ", path_sp.lower()) if use_path else ""
    # Burial7_crop -> "burial 7 crop" as well, keeping the joined form for
    # identifiers like site number 11VR207.
    path_l = f"{path_l} {re.sub(r'(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])', ' ', path_l)}" if path_l else ""
    text_l = (text or "").lower()
    name_l = PurePosixPath(path or "").name.lower()
    is_code = PurePosixPath(name_l).suffix.lstrip(".") in CODE_EXT
    is_blank = bool(re.search(r"\b(blank|template|sample|example|specimen form)\b", re.sub(r"[_\-.]", " ", name_l)))
    for cat, lists in lexicon.items():
        if is_code and cat != "credentials":
            continue
        if isinstance(lists, list):
            lists = {"contains": lists, "topic": []}
        tc = _cue_hits(text_l, lists.get("contains", []))
        tt = _cue_hits(text_l, lists.get("topic", []))
        pc = _cue_hits(path_l, lists.get("contains", []))
        pt = _cue_hits(path_l, lists.get("topic", []))
        allc = set(tc) | set(pc)
        allcues = allc | set(tt) | set(pt)
        if not allcues:
            continue
        if cat == "marked_restricted":
            strong = bool(pc) or bool(re.search(r"\b(restricted|confidential)\b", text_l[:250]))
        elif cat == "credentials":
            strong = bool(allc)
        else:
            strong = (bool(allc) and len(allcues) >= 2) or len(allc) >= 2 or (bool(pc) and not read)
        if is_blank and cat != "credentials":
            strong = False
        ev = _snippet(text, (tc or tt)[0]) if (tc or tt) else f"path: {path}"
        out.append({"category": cat, "strength": "strong" if strong else "weak",
                    "cues": sorted(allcues)[:6], "contains": sorted(allc)[:6], "evidence": ev[:240]})
    return out


def pii(text: str, name_detector: str = "heuristic") -> dict:
    """
    What identifiers a file holds, and where. For forms, the field label each
    identifier sits under ("SSN:", "Student ID:") is the useful location, so it
    is recorded as well as the character span.
    """
    if not text:
        return {"contains_pii": False, "types": {}, "policy": [], "is_form": False, "fields": []}
    ents = redaction.detect(text, name_detector=name_detector)
    summary = redaction.summarise(ents)
    form_lines = _FORM_LINE.findall(text[:20000])
    blanks = len(_BLANK.findall(text[:20000]))
    is_form = len(form_lines) >= 5 or (len(form_lines) >= 3 and blanks >= 2)
    fields = []
    for e in ents:
        if e.tier != 1:
            continue
        line_start = text.rfind("\n", 0, e.start) + 1
        prefix = text[line_start:e.start]
        label = prefix.split(":")[0].strip()[-40:] if ":" in prefix else ""
        fields.append({"type": e.type, "field": label or None, "start": e.start, "end": e.end})
    direct_types = sorted({e.type for e in ents if e.tier == 1})
    policy = sorted({PII_POLICY[t] for t in direct_types if t in PII_POLICY})
    return {
        "contains_pii": bool(direct_types),
        "direct": summary["direct"],
        "indirect": summary["indirect"],
        "types": summary["by_type"],
        "policy": policy,
        "is_form": is_form,
        "form_with_pii": bool(is_form and direct_types),
        "fields": fields[:40],
        "low_confidence_names": summary["low_confidence_names"],
    }


def summary_sentences(text: str, kw: set[str], k: int = 2, limit: int = 320) -> str:
    sents = [s.strip() for s in _SENT.split(re.sub(r"\s+", " ", text[:12000])) if 30 <= len(s.strip()) <= 400]
    if not sents:
        return ""
    scored = []
    for i, s in enumerate(sents[:80]):
        t = set(tokens(s))
        scored.append((len(t & kw) + (0.5 if i < 3 else 0), -i, s))
    best = sorted(scored, reverse=True)[:k]
    best = [s for _, _, s in sorted(best, key=lambda x: -x[1])]
    out = " ".join(best)
    return out[:limit].rstrip() + ("…" if len(out) > limit else "")


def _title(text: str, filename: str) -> tuple[str, str]:
    for line in (text or "").split("\n")[:40]:
        s = line.strip().strip("#*").strip()
        if 12 <= len(s) <= 120 and " " in s and not s.endswith((",", ";")) and not _FORM_LINE.match(s + ":x"):
            return s.rstrip(". "), "from_text"
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", filename or "")
    stem = re.sub(r"[_\-]+", " ", stem).strip()
    return re.sub(r"\s{2,}", " ", stem) or (filename or "untitled"), "from_filename"


def image_description(row: dict, facts: dict) -> str:
    """What can be said about an image without looking at it, said plainly."""
    parts = []
    w, h = facts.get("width"), facts.get("height")
    kind = "Page scan" if facts.get("looks_like_scan") else "Image"
    parts.append(f"{kind}" + (f", {w}×{h} px" if w and h else ""))
    if facts.get("exif_datetimeoriginal") or facts.get("exif_datetime"):
        parts.append(f"dated {facts.get('exif_datetimeoriginal') or facts.get('exif_datetime')} in its metadata")
    if facts.get("exif_make") or facts.get("exif_model"):
        parts.append(f"camera {(facts.get('exif_make') or '').strip()} {(facts.get('exif_model') or '').strip()}".strip())
    folder = str(PurePosixPath(str(row.get("path_norm") or "")).parent)
    if folder and folder != ".":
        parts.append(f"filed under '{folder}'")
    if facts.get("has_gps"):
        parts.append("carries GPS coordinates")
    desc = "; ".join(parts) + "."
    if facts.get("exif_imagedescription"):
        desc += f" Embedded caption: {facts['exif_imagedescription']}"
    return desc


class Corpus:
    """Document frequencies across one run, for keywords that mean something here."""

    def __init__(self, docs: list[list[str]]):
        self.n = max(1, len(docs))
        self.df = Counter()
        for d in docs:
            self.df.update(set(d))

    def keywords(self, toks: list[str], k: int = 8) -> list[str]:
        if not toks:
            return []
        tf = Counter(toks)
        scored = {w: (c / len(toks)) * math.log((1 + self.n) / (1 + self.df[w])) for w, c in tf.items()
                  if len(w) > 3}
        return [w for w, _ in sorted(scored.items(), key=lambda x: -x[1])[:k]]


def build(rows: list[dict], peeks: dict[str, dict], *, name_detector: str = "heuristic",
          categories_file: str | None = None, use_path_cues: bool = True) -> list[dict]:
    """Build one semantic record per row. `peeks` maps file_uid -> handlers.peek() result."""
    tax = load_taxonomy("content_categories.json", categories_file or None)
    lex = load_taxonomy("sensitivity_lexicon.json")
    toks_by = {r["file_uid"]: tokens(f"{r.get('filename','')} {peeks[r['file_uid']]['text']}") for r in rows}
    corpus = Corpus(list(toks_by.values()))
    out = []
    for r in rows:
        p = peeks[r["file_uid"]]
        text, facts = p["text"] or "", p["facts"] or {}
        path = r.get("path_norm") or r.get("filename") or ""
        kw = corpus.keywords(toks_by[r["file_uid"]])
        title, title_src = _title(text, r.get("filename", ""))
        is_image = p["handler"] == "pil"
        summ = image_description(r, facts) if is_image else summary_sentences(text, set(kw))
        if not summ and not is_image:
            summ = (f"{facts.get('format') or r.get('s01_format_name') or 'File'}"
                    f"{' with ' + str(facts.get('members')) + ' members' if facts.get('members') else ''}"
                    f"; no readable text extracted.")
        years = sorted({int(y) for y in _YEAR.findall(text[:20000])})
        sens = sensitivity(text, path, lex, use_path=use_path_cues,
                           read=p["understood"] in ("full", "partial") and len(text) > 200)
        pinfo = pii(text, name_detector=name_detector)
        uncertainty = []
        if p["understood"] in ("metadata_only", "none"):
            uncertainty.append(f"content not read ({p['understood']})")
        if p["understood"] == "partial":
            uncertainty.append("only part of the content was read")
        if any(s["strength"] == "weak" for s in sens):
            uncertainty.append("weak sensitivity cue: " + ", ".join(s["category"] for s in sens if s["strength"] == "weak"))
        if pinfo.get("low_confidence_names", 0) >= 3:
            uncertainty.append("many uncertain person names")
        rec = {
            "file_uid": r["file_uid"],
            "path": path,
            "folder": str(PurePosixPath(path).parent),
            "filename": r.get("filename"),
            "extension": r.get("extension"),
            "size_bytes": r.get("size_bytes"),
            "lane": r.get("s03_lane"),
            "format": r.get("s01_format_name") or facts.get("format"),
            "handler": p["handler"],
            "understood": p["understood"],
            "needs": p["needs"],
            "handler_error": p.get("error"),
            "title": title,
            "title_source": title_src,
            "summary": summ,
            "summary_source": "metadata" if is_image else "extractive",
            "keywords": kw,
            "categories": categories(text, path if use_path_cues else "", tax),
            "sensitivity": sens,
            "pii": pinfo,
            "years": [years[0], years[-1]] if years else None,
            "dates_found": _DATE.findall(text[:20000])[:6],
            "facts": {k: v for k, v in facts.items() if k not in ("header",)},
            "text_chars": len(text),
            "uncertainty": uncertainty,
            "duplicate_of": r.get("duplicate_of"),
            "near_duplicate_of": r.get("s02_near_duplicate_of"),
            "structural_exclusion": r.get("s02_structural_exclusion"),
            "model": None,
            "semantic_version": SEMANTIC_VERSION,
        }
        out.append(rec)
    return out


# --------------------------------------------------------- model enrichment --
ENRICH_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "subjects": {"type": "array", "items": {"type": "string"}},
        "genre": {"type": "string"},
        "sensitive_category": {"type": "string"},
        "sensitive_rationale": {"type": "string"},
        "relevance_note": {"type": "string"},
        "confidence": {"type": "number"},
        "uncertain": {"type": "boolean"},
    },
    "required": ["title", "description", "confidence"],
}

def _as_text(x) -> str:
    """A model's value as plain text: dicts and lists flattened to their values."""
    if x is None:
        return ""
    if isinstance(x, str):
        return x
    if isinstance(x, dict):
        return " ".join(_as_text(v) for v in x.values()).strip()
    if isinstance(x, (list, tuple)):
        return " ".join(_as_text(v) for v in x).strip()
    return str(x)


def coerce_output(parsed):
    """Bring a model reply into ENRICH_SCHEMA's types. Models without schema-
    constrained decoding (older Ollama in json mode) return subjects as objects,
    confidence as text and so on; downstream code assumes the schema. Returns
    None if there is nothing usable."""
    if not isinstance(parsed, dict):
        return None
    out = {}
    for k, spec in ENRICH_SCHEMA["properties"].items():
        if k not in parsed:
            continue
        v = parsed[k]
        if spec["type"] == "string":
            out[k] = _as_text(v)
        elif spec["type"] == "array":
            items = v if isinstance(v, (list, tuple)) else [v]
            out[k] = [t for t in (_as_text(i) for i in items) if t]
        elif spec["type"] == "number":
            try:
                out[k] = float(v)
            except (TypeError, ValueError):
                out[k] = None
        elif spec["type"] == "boolean":
            out[k] = v if isinstance(v, bool) else str(v).strip().lower() in ("true", "yes", "1")
    return out


SYSTEM_TEXT = ("You describe one file for an archivist or researcher. Use only what the text says. "
               "Never invent names, dates or events. If the text does not support a description, "
               "say so and set uncertain to true. sensitive_category is one of: human_remains, "
               "indigenous_cultural, racialized_content, hate_symbol, graphic_violence, nudity, "
               "medical, student_record, personnel, personal_identifiers, none.")

SYSTEM_IMAGE = ("You describe one archival image. Describe only what is visible. The sensitive "
                "category means the image itself shows that content, not that its subject is a "
                "difficult topic: a photo of a protest is not violent content. Categories: "
                "human_remains, indigenous_cultural, racialized_content, hate_symbol, "
                "graphic_violence, nudity, medical, personal_identifiers, none.")


def select_for_model(records: list[dict], budget: float, triage_rows: dict | None = None) -> list[dict]:
    """
    Which records are worth a model call, most valuable first, capped at
    `budget` of the accession. Images without a description, partially read
    documents, and anything with a weak sensitivity cue or a borderline
    relevance score. Exact/near duplicates and system files are never sent.
    """
    cap = max(0, int(round(budget * len(records))))
    scored = []
    for r in records:
        if r["duplicate_of"] or r["structural_exclusion"] or r["handler"] in ("system", "empty"):
            continue
        s = 0.0
        if r["needs"] == "vision":
            s += 3
        if r["understood"] == "partial":
            s += 2
        if any(x["strength"] == "weak" for x in r["sensitivity"]):
            s += 2
        t = (triage_rows or {}).get(r["file_uid"]) or {}
        if t.get("band") == "mid":
            s += 1.5
        if s > 0:
            scored.append((s, r))
    scored.sort(key=lambda x: -x[0])
    return [r for _, r in scored[:cap]]


def enrich(records: list[dict], models, rows_by_uid: dict, *, context: str = "",
           budget: float = 0.15, triage_rows: dict | None = None,
           text_by_uid: dict | None = None, use_path_cues: bool = True) -> dict:
    """Spend the model budget on the records that asked for it. No-op offline."""
    if models is None or models.offline:
        return {"called": 0, "reason": "offline profile; deterministic layer only"}
    picked = select_for_model(records, budget, triage_rows)
    n = 0
    for rec in picked:
        is_image = rec["needs"] == "vision"
        role = "vision" if is_image else "text"
        if not models.has(role):
            continue
        b = models.backend(role)
        if use_path_cues:
            user = (f"Collection context: {context[:1500]}\n\nFile: {rec['path']}\n"
                    f"What the deterministic pass found: title={rec['title']!r}; keywords={rec['keywords']}.")
        else:
            # With path cues off, the model must not see the name either: the
            # title and keywords of an unread file come from its path, so they
            # would leak exactly what --no-path-cues is meant to hide.
            user = (f"Collection context: {context[:1500]}\n\n"
                    f"File: one {rec.get('extension') or 'unknown'} file; its name is withheld.")
        if not is_image:
            user += f"\n\n--- extracted text ---\n{(text_by_uid or {}).get(rec['file_uid'], '')[:6000]}"
        parsed, tel = b.describe(SYSTEM_IMAGE if is_image else SYSTEM_TEXT, user,
                                 image_path=rows_by_uid[rec["file_uid"]]["path_raw"] if is_image else None,
                                 schema=ENRICH_SCHEMA)
        parsed = coerce_output(parsed)
        rec["model"] = {"output": parsed, "telemetry": {k: tel.get(k) for k in ("backend", "model", "seconds", "attempts", "error")}}
        n += 1
    return {"called": n, "selected": len(picked), "backends": models.report()}
