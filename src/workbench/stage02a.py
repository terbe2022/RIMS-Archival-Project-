"""
stage02a.py — free exclusions and the appraisal rules. No GPU, no model.

Issue #15 defines the scope: exact duplicates by hash, NSRL known files,
zero-byte, `~$` lock files, `.DS_Store`, `Thumbs.db`, caches, `node_modules`,
`.git` internals. Nothing is deleted. Every exclusion is written to the
manifest as a Layer 0 decision, which a person can inspect and reverse.

Perceptual near-duplicates use a 256-bit dhash at a threshold of 18 bits. An
8x8 average hash calls every landscape a copy of every other landscape and must
not be used here; the measured separation on this corpus is 17 bits for a
next-exposure pair against 79 for different subjects, which only survives at
256 bits.

The rules come from schema.rules and are applied through resolve_decision(),
so sensitivity beats discard by precedence rather than by weight. A file that
matches nothing becomes `not_selected` — "no rule had an opinion" — and never
`discard_candidate`.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from .schema import manifest as M
from .schema.rules import POLICY_VERSION, evaluate, ruleset_for

STAGE_VERSION = "s02a-0.1.0"
DHASH_BITS = 256
DHASH_THRESHOLD = 18

# --------------------------------------------------------- structural junk --
_JUNK_NAMES = {
    ".ds_store": "macos_finder_metadata",
    "thumbs.db": "windows_thumbnail_cache",
    "desktop.ini": "windows_folder_config",
    "ehthumbs.db": "windows_thumbnail_cache",
    ".localized": "macos_marker",
    "icon\r": "macos_custom_icon",
}
_JUNK_DIR_PARTS = {
    "node_modules": "dependency_tree",
    ".git": "vcs_internals",
    ".svn": "vcs_internals",
    "__pycache__": "bytecode_cache",
    ".cache": "cache_directory",
    "$recycle.bin": "recycle_bin",
    ".trashes": "trash",
    "system volume information": "filesystem_metadata",
}
_LOCK_RE = re.compile(r"^~\$")
_APPLEDOUBLE_RE = re.compile(r"^\._")


def structural_exclusion(row: dict) -> str | None:
    """
    Return an exclusion reason, or None. Named reasons, not a boolean, so the
    reduction figure can be broken down by cause when someone asks what the
    percentage is actually made of.
    """
    name = (row.get("filename") or "")
    low = name.lower()
    if low in _JUNK_NAMES:
        return _JUNK_NAMES[low]
    if _LOCK_RE.match(name):
        return "office_lock_file"
    if _APPLEDOUBLE_RE.match(name):
        return "appledouble_resource_fork"
    parts = [p.lower() for p in Path(row.get("path_norm") or "").parts[:-1]]
    for part in parts:
        if part in _JUNK_DIR_PARTS:
            return _JUNK_DIR_PARTS[part]
    if row.get("size_bytes") == 0:
        return "zero_byte"
    return None


# ---------------------------------------------------------------- NSRL ----
class NSRL:
    """
    National Software Reference Library known-file lookup.

    Issue #15 lists this as a free exclusion. It is not wired up: the RDS set
    is a multi-gigabyte download and huggingface.co and api.box.com are blocked
    from urbadvanalytics1, so where it comes from is an open question.

    Absent, this reports `available=False` and every row gets s02_nsrl_hit=None
    rather than False. None means "not checked"; False would claim we looked.
    The distinction matters because NSRL is plausibly a large share of the
    reduction percentage on a tree like Hanratty's, and a run that silently
    skipped it would understate the number without saying so.
    """

    def __init__(self, sha1_set: set[str] | None = None):
        self.sha1_set = sha1_set
        self.available = sha1_set is not None

    def hit(self, sha1: str | None) -> bool | None:
        if not self.available:
            return None
        return sha1 is not None and sha1.lower() in self.sha1_set


# ----------------------------------------------------------- exact dupes --
# Names that mark a file as a derived copy rather than the original. The
# Hanratty tree carries Dropbox conflict markers from 2011 and `.doc 1` /
# `.pdf 1` mangled extensions from the same event. Sorting those purely
# alphabetically makes " 1" sort ahead of the clean name, which would elect the
# damaged copy as canonical and point the intact file at it as a duplicate.
_CONFLICT_RE = re.compile(
    r"(conflicted copy|\(\d+\)|\bcopy\b|\.\w{2,4} \d+$|~\d+$)", re.IGNORECASE)


_HOLDING_RE = re.compile(r"(^|/)(desktop[ _-]?dump|downloads?|temp|tmp|to[ _-]?sort|misc|new folder|"
                         r"old|backup|copies|duplicates|unsorted|inbox)(/|$)")
_DEVICE_NAME_RE = re.compile(r"^(scan|img|dsc|dscn|pict|image|photo|document|doc|untitled|copy of)[ _-]?\d*\b", re.I)


def _canonical_rank(row: dict) -> tuple:
    """
    Order candidates for "which of these identical files is the original".
    Clean names first, then shallowest, then alphabetical for determinism.
    """
    name = row.get("filename") or ""
    path = (row.get("path_norm") or "").lower()
    return (
        # A copy that is itself excluded (cache, temp, system folder) must never
        # be the keeper: the keeper is excluded as a system file and every other
        # copy as its duplicate, so no copy would survive (review R5, 2026-12-15).
        1 if row.get("s02_structural_exclusion") else 0,
        1 if _CONFLICT_RE.search(name) else 0,
        # Prefer a properly named copy: an extension that is present and agrees
        # with the identified format beats a missing or mismatched one, so
        # pilot_methods_2008.doc is kept over an extensionless METHODS copy
        # (policy 2026-12-15). Every other copy still records duplicate_of.
        1 if row.get("s01_ext_mismatch") else 0,
        1 if not (row.get("extension") or "").strip() else 0,
        # A copy in a holding area (Desktop_dump, Downloads, "to sort") or with
        # a device-generated name (scan0007, IMG_1234) is the stray, not the
        # original: the creator's organised, descriptively named copy wins
        # even when it sits deeper.
        1 if _HOLDING_RE.search(path) else 0,
        1 if _DEVICE_NAME_RE.match(name) else 0,
        # Prefer the copy filed with other versions of the same document (its
        # drafts or later revisions in the same folder or below it): that is
        # the creator's own filing of the document, the others are reference
        # copies dropped elsewhere (2026-12-15).
        -int(row.get("_version_family") or 0),
        # Then the oldest copy: the original predates its copies. Unknown
        # dates sort last rather than first.
        str(row.get("mtime") or "9999"),
        row.get("depth", 0),
        row.get("path_norm") or "",
    )


_VERSION_WORDS = re.compile(
    r"^(final|approved|draft|drafts|revised|revision|rev|v\d*[a-z]?|version|copy|old|new|current|"
    r"clean|tracked|edits?|redline|signed|\d+)$", re.I)


def doc_stem(filename: str) -> str:
    """'AI_Policy_FINAL_approved_2016-02.pdf' and 'AI_Policy_REVISED_2021_FINAL.docx' -> 'ai policy'."""
    base = filename.rsplit(".", 1)[0] if "." in filename else filename
    words = [w for w in re.split(r"[^A-Za-z0-9]+", base) if w and not _VERSION_WORDS.match(w)]
    return " ".join(w.lower() for w in words[:3])


def _parent(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def _family_index(rows: list[dict]) -> dict[str, list[tuple[str, str]]]:
    idx: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for r in rows:
        stem = doc_stem(r.get("filename") or "")
        if stem:
            idx[stem].append((r.get("path_norm") or "", r.get("content_sha256") or ""))
    return idx


def _family_size(row: dict, sha: str, idx: dict) -> int:
    """Files with the same document stem, different content, in this copy's folder or below it."""
    stem = doc_stem(row.get("filename") or "")
    folder = _parent(row.get("path_norm") or "")
    if not stem or not folder:
        return 0
    return sum(1 for p, h in idx.get(stem, ()) if h != sha and p.startswith(folder + "/"))


def collapse_exact(rows: list[dict]) -> int:
    """
    Group by sha256, keep the shallowest-then-alphabetical path as the original,
    point the rest at it. Nothing is removed from the manifest.
    """
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        h = r.get("content_sha256")
        if h and r.get("size_bytes"):
            groups[h].append(r)

    family = _family_index(rows) if any(len(m) > 1 for m in groups.values()) else {}
    n = 0
    for h, members in groups.items():
        if len(members) < 2:
            for m in members:
                m["duplicate_count"] = 1
            continue
        for m in members:
            m["_version_family"] = _family_size(m, h, family)
        members.sort(key=_canonical_rank)
        for m in members:
            m.pop("_version_family", None)
        keeper = members[0]
        keeper["duplicate_count"] = len(members)
        for dup in members[1:]:
            dup["duplicate_of"] = keeper["file_uid"]
            dup["duplicate_count"] = len(members)
            n += 1
    return n


# ------------------------------------------------------------- near dupes --
def dhash256(path: str | Path) -> int | None:
    """
    256-bit difference hash: 17x16 grayscale, compare horizontally adjacent
    pixels. Returns an int, or None if the image cannot be read.
    """
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(path) as im:
            im = im.convert("L").resize((17, 16), Image.LANCZOS)
            px = list(im.getdata())
    except Exception:
        return None
    bits = 0
    for y in range(16):
        base = y * 17
        for x in range(16):
            bits = (bits << 1) | int(px[base + x] > px[base + x + 1])
    return bits


def image_signature(path: str | Path) -> tuple[float, tuple] | None:
    """Aspect ratio and a coarse mean colour: cheap checks a dhash match must also pass."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            aspect = im.width / max(1, im.height)
            small = im.convert("RGB").resize((1, 1))
            return aspect, small.getpixel((0, 0))
    except Exception:
        return None


def near_duplicates(rows: list[dict], threshold: int = DHASH_THRESHOLD,
                    exclude: bool = False) -> int:
    """
    Flag perceptual near-duplicates among rows that already have a dhash.

    A near match is a question for a person, not a disposal: by default the
    later file gets s02_near_duplicate_of and goes to review, and neither copy
    is excluded. Two failures found in review (Gauri, Dec 2026) drove this:
    specimen photos shot on the same layout matched each other, and the
    canonical copy of an exact-duplicate pair was then excluded as a "near
    duplicate" of an unrelated image, so both copies of a photograph left.

    A dhash match now also needs the same aspect ratio (within 3%) and a close
    mean colour, which separates same-layout different-subject shots far more
    often than tightening the bit threshold does. Files that are the canonical
    copy of an exact-duplicate group are never marked.

    exclude=True restores the old behaviour (exclusion) for callers that want it.

    Pairwise within an accession. At sample scale that is fine; at 12,000
    images it wants BK-tree bucketing, which is a change of data structure and
    not of threshold.
    """
    canonical = {r.get("duplicate_of") for r in rows if r.get("duplicate_of")}
    imgs = [r for r in rows if r.get("_dhash") is not None and not r.get("duplicate_of")]
    imgs.sort(key=lambda r: r.get("path_norm") or "")
    n = 0
    for i, a in enumerate(imgs):
        if a.get("s02_near_duplicate_of"):
            continue
        for b in imgs[i + 1:]:
            if b.get("s02_near_duplicate_of"):
                continue
            if bin(a["_dhash"] ^ b["_dhash"]).count("1") > threshold:
                continue
            sa, sb = a.get("_imgsig"), b.get("_imgsig")
            if sa and sb:
                if abs(sa[0] - sb[0]) / max(sa[0], sb[0]) > 0.03:
                    continue
                if sum(abs(x - y) for x, y in zip(sa[1], sb[1])) > 36:
                    continue
            # Decide which member to flag only after the pair matched, so the
            # result does not depend on where an exact-duplicate keeper sorts
            # (review R10). Flag the later file unless it is a keeper; if both
            # are keepers, flag it for review but never exclude it.
            if b.get("file_uid") in canonical and a.get("file_uid") not in canonical:
                target, other = a, b
            else:
                target, other = b, a
            target["s02_near_duplicate_of"] = other["file_uid"]
            if exclude and target.get("file_uid") not in canonical:
                target["duplicate_of"] = other["file_uid"]
                target["s02_structural_exclusion"] = "near_duplicate_image"
            n += 1
            if target is a:
                break
    return n


# ---------------------------------------------------------------- rules ----
def apply_rules(rows: list[dict], accession: dict) -> dict:
    """
    Apply the appraisal ruleset. Returns a small report.

    If accession_type is absent the rules are SKIPPED, not defaulted. Every row
    gets s02_status='skipped' and a stated reason. This is the 020 case: the
    intake form is draft, nobody has said what the images are, and scoring them
    against a generic appraisal would produce confident rankings that mean
    nothing.
    """
    acc_type = accession.get("accession_type")
    if acc_type not in M.ACCESSION_TYPES:
        reason = (f"accession_type is {acc_type!r}; appraisal not attempted. "
                  f"Stage 01 characterisation is still valid.")
        for r in rows:
            r["s02_status"] = "skipped"
            r["s02_error"] = reason
            r["s02_version"] = STAGE_VERSION
        return {"applied": False, "reason": reason, "matched": {}}

    rs = ruleset_for(acc_type)
    matched: dict[str, int] = defaultdict(int)
    for r in rows:
        result = evaluate(r, rs)
        r.update(result)
        # Sensitivity beats discard. Precedence, not weight.
        r["s02_decision"] = M.resolve_decision(
            r.get("s02_decision"), r.get("s04_sensitivity_flags"))
        r["s02_policy_version"] = POLICY_VERSION
        r["s02_version"] = STAGE_VERSION
        r["s02_status"] = "ok"
        matched[r.get("s02_rule_matched") or "(no rule had an opinion)"] += 1
    return {"applied": True, "ruleset": rs.name, "matched": dict(matched)}


# ------------------------------------------------------------ the number ---
def reduction_report(rows: list[dict], nsrl: NSRL) -> dict:
    """
    Issue #15's number, with its own caveats attached rather than reported bare.
    """
    total = len(rows)
    causes: dict[str, int] = defaultdict(int)
    layer0 = 0
    for r in rows:
        layer = M.compute_layer(r)
        r["layer"] = layer
        if layer != 0:
            continue
        layer0 += 1
        if r.get("duplicate_of"):
            causes[r.get("s02_structural_exclusion") or "exact_duplicate"] += 1
        elif r.get("s02_nsrl_hit"):
            causes["nsrl_known_file"] += 1
        elif r.get("s02_structural_exclusion"):
            causes[r["s02_structural_exclusion"]] += 1
        elif r.get("s02_decision") == "discard_candidate":
            causes["rule:" + (r.get("s02_rule_matched") or "unnamed")] += 1

    pct = (layer0 / total * 100) if total else 0.0
    caveats = [
        "Both corpora are pre-filtered. Box extracts contain no OS files, and "
        "the network-share material has already been through preservation "
        "processing. A low number here is evidence about the corpus, not about "
        "the architecture.",
        "This sample is not the backlog. It is 2,375 files drawn deliberately "
        "to carry known edge cases, and the email portion is over-weighted to "
        "50% correspondence against a true 22.6%.",
    ]
    if not nsrl.available:
        caveats.append(
            "NSRL was NOT checked — no known-file set is installed. Issue #15 "
            "lists it as a free exclusion, so this percentage is a floor and "
            "the gap is unmeasured, not zero.")
    return {
        "total_files": total,
        "layer_0": layer0,
        "reduction_pct": round(pct, 2),
        "by_cause": dict(sorted(causes.items(), key=lambda kv: -kv[1])),
        "nsrl_checked": nsrl.available,
        "caveats": caveats,
    }


def run(rows: list[dict], accession: dict, nsrl: NSRL | None = None,
        do_images: bool = True, exclude_near: bool = False) -> dict:
    """Structural, then dupes, then rules, then the number."""
    nsrl = nsrl or NSRL()
    for r in rows:
        r["s02_structural_exclusion"] = structural_exclusion(r)
        r["s02_nsrl_hit"] = nsrl.hit(r.get("content_sha1"))

    exact = collapse_exact(rows)

    near = 0
    if do_images:
        for r in rows:
            if r.get("s01_puid") in {"fmt/43", "fmt/11", "fmt/353", "fmt/3", "fmt/4"} \
                    and not r.get("duplicate_of"):
                r["_dhash"] = dhash256(r["path_raw"])
                r["_imgsig"] = image_signature(r["path_raw"])
        near = near_duplicates(rows, exclude=exclude_near)

    rules = apply_rules(rows, accession)
    report = reduction_report(rows, nsrl)
    report["exact_duplicates"] = exact
    report["near_duplicates"] = near
    report["rules"] = rules
    for r in rows:
        r.pop("_dhash", None)
        r.pop("_imgsig", None)
    return report
