"""
brief.py — the question a run answers, independent of who is asking.

The archives' intake form is one kind of brief. A researcher sifting 100,000 files
for a research question, a department clearing a departed PI's drive, a records
officer answering a request, and a data steward screening a dataset before it is
shared are other kinds. They differ in wording and in what "keep" means, not in
the machinery: every one of them reduces to

    about    what this material is (context; conditions descriptions)
    keep     what makes a file worth keeping / relevant (scored clause by clause)
    drop     what makes a file not worth keeping (lowers rank, never deletes)
    protect  what must be restricted, warned about or redacted (raises attention)

so the pipeline is written against those four, and an intake form is translated
into them. `to_form()` converts back to the field names relevance.py and
context.py already read, so the scoring code did not have to change.

Load order for `load()`:
    * a brief JSON (has "purpose")            -> used as written over its preset
    * a legacy intake form (has "valuable")   -> purpose "archival_accession"
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

PRESET_DIR = Path(__file__).resolve().parents[2] / "briefs" / "presets"

# How each sensitivity category is handled when matched: restrict (keep, but
# closed until reviewed), warn (open with a harmful-content statement), open.
DEFAULT_POLICY = {
    "human_remains": "restrict",
    "indigenous_cultural": "restrict",
    "racialized_content": "warn",
    "hate_symbol": "warn",
    "graphic_violence": "warn",
    "nudity": "open",
    "medical": "restrict",
    "sensitive_location": "restrict",
    "minor_child": "restrict",
    "pii_ssn": "restrict",
    "pii_contact": "redact",
    "ferpa_student": "restrict",
    "hr_personnel": "restrict",
    "financial_personal": "restrict",
    "credentials": "restrict",
    "marked_restricted": "restrict",
}

PURPOSES = {
    "archival_accession": "Appraise a transfer to the archives: what to keep, restrict, or leave.",
    "research_question": "Find the files most relevant to a research question across a large body of material.",
    "departure_handoff": "Sort a departing person's drive into hand-over, archive, and personal.",
    "records_request": "Find the records responsive to a request and flag what must be withheld or redacted.",
    "sensitive_data_screen": "Screen material for personal and sensitive information before sharing or publication.",
    "retention_review": "Identify records past retention, duplicates and transitory material for disposition review.",
    "corpus_building": "Assemble a clean, described corpus on a topic for teaching or digital scholarship.",
}


@dataclass
class Brief:
    id: str
    purpose: str = "archival_accession"
    title: str = ""
    question: str = ""                 # research_question / records_request: the actual question
    about: str = ""                    # descriptive context: who, what, when
    owner: str = ""
    keep: list[str] = field(default_factory=list)
    drop: list[str] = field(default_factory=list)
    protect: list[str] = field(default_factory=list)
    policy: dict = field(default_factory=dict)       # category -> restrict | warn | redact | open
    appraisal_ruleset: str | None = None             # "personal_papers" | "administrative" | None
    source_folder: str = ""
    model_profile: str = "offline"
    model_budget: float = 0.15                       # max share of files that may go to a model
    keep_context: bool = True                        # folder symmetry on/off
    categories_file: str = ""                        # override taxonomy/content_categories.json
    notes: str = ""

    def effective_policy(self) -> dict:
        p = dict(DEFAULT_POLICY)
        p.update(self.policy or {})
        return p

    def to_dict(self) -> dict:
        return asdict(self)


def _split(text) -> list[str]:
    if not text:
        return []
    if isinstance(text, list):
        return [str(t).strip() for t in text if str(t).strip()]
    parts = [p.strip() for p in str(text).replace("\n", " ").split(". ")]
    return [p.rstrip(".") + "." for p in parts if p]


def from_intake(form: dict) -> Brief:
    """A legacy archives intake form, read as a brief."""
    about = " ".join(str(form.get(k) or "") for k in ("source", "role", "scope", "research", "bio")).strip()
    return Brief(
        id=form.get("accession", "unnamed"),
        purpose="archival_accession",
        title=form.get("name", ""),
        about=about,
        owner=form.get("owner", ""),
        keep=_split(form.get("valuable")),
        drop=_split(form.get("exclude")),
        protect=_split(form.get("access")),
        source_folder=form.get("source_folder", ""),
        appraisal_ruleset=None,
        notes="converted from intake form",
    )


def preset(name: str) -> dict:
    path = PRESET_DIR / f"{name}.json"
    if not path.exists():
        raise ValueError(f"unknown purpose {name!r}; presets: {sorted(PURPOSES)}")
    return json.loads(path.read_text(encoding="utf-8"))


def load(path: str | Path) -> Brief:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "valuable" in data and "purpose" not in data:
        return from_intake(data)
    base = preset(data.get("purpose", "archival_accession"))
    base.pop("_README", None)
    merged = {**base, **{k: v for k, v in data.items() if not k.startswith("_")}}
    for k in ("keep", "drop", "protect"):
        merged[k] = _split(merged.get(k))
    known = set(Brief.__dataclass_fields__)
    return Brief(**{k: v for k, v in merged.items() if k in known})


_NEGATED = re.compile(r"^\s*(nothing|none|no\b|n/?a\b|not applicable)", re.I)


def _live(items: list[str]) -> list[str]:
    """Drop clauses that say there is no criterion ("Nothing is excluded by content")."""
    return [i for i in items if not _NEGATED.match(i)]


def to_form(b: Brief) -> dict:
    """Translate to the field names relevance.py and context.py read."""
    keep = _live(list(b.keep))
    research = b.about
    if b.question:
        # For a question the question IS the retention criterion, and its words
        # are also the topical anchor.
        keep = [b.question] + keep
        research = f"{b.question} {b.about}".strip()
    return {
        "accession": b.id,
        "name": b.title,
        "source": b.about,
        "owner": b.owner,
        "role": "",
        "scope": b.about,
        "research": research,
        "bio": "",
        "valuable": " ".join(keep),
        "exclude": " ".join(_live(b.drop)),
        "access": " ".join(_live(b.protect)),
        "source_folder": b.source_folder,
        "status": "queued",
        "purpose": b.purpose,
    }
