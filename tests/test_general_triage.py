"""Tests for the general triage layer: briefs, semantic cues, triage buckets, model guard."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from workbench import brief as B            # noqa: E402
from workbench import models, semantic, triage  # noqa: E402
from workbench.stage02a import near_duplicates  # noqa: E402

LEX = semantic.load_taxonomy("sensitivity_lexicon.json")


def rec(path, **kw):
    base = {"file_uid": path, "path": path, "folder": str(Path(path).parent).replace("\\", "/"),
            "filename": Path(path).name, "extension": Path(path).suffix.lstrip("."), "size_bytes": 10,
            "lane": "document", "format": None, "handler": "extract", "understood": "full", "needs": None,
            "handler_error": None, "title": Path(path).stem, "summary": "", "keywords": [],
            "categories": [], "sensitivity": [], "pii": {"policy": []}, "years": None,
            "duplicate_of": None, "near_duplicate_of": None, "structural_exclusion": None, "model": None}
    base.update(kw)
    return base


class Briefs(unittest.TestCase):
    def test_intake_form_reads_as_brief(self):
        b = B.from_intake({"accession": "ACC-1", "valuable": "Field notebooks. Grant reports.",
                           "exclude": "Software installers.", "access": "Student records are restricted."})
        self.assertEqual(b.purpose, "archival_accession")
        self.assertEqual(len(b.keep), 2)
        self.assertIn("restricted", B.to_form(b)["access"])

    def test_negated_criteria_are_ignored(self):
        b = B.Brief(id="x", drop=["Nothing is excluded by content."])
        self.assertEqual(B.to_form(b)["exclude"], "")

    def test_question_becomes_first_keep_criterion(self):
        b = B.Brief(id="q", purpose="research_question", question="Which files discuss pollinator decline?")
        self.assertTrue(B.to_form(b)["valuable"].startswith("Which files discuss pollinator decline?"))


class Sensitivity(unittest.TestCase):
    def cat(self, text, path="x/doc.txt", read=True):
        return {s["category"]: s["strength"] for s in semantic.sensitivity(text, path, LEX, read=read)}

    def test_topic_alone_is_weak(self):
        self.assertEqual(self.cat("This syllabus covers NAGPRA law and repatriation policy.")["indigenous_cultural"], "weak")

    def test_contains_plus_cue_is_strong(self):
        self.assertEqual(self.cat("Inventory of ancestral remains and funerary objects, MNI 4.")["human_remains"], "strong")

    def test_one_credential_is_enough(self):
        self.assertEqual(self.cat("Admin login: cmsadmin / Prairie#Ledger1997")["credentials"], "strong")

    def test_unread_file_named_with_contains_word(self):
        self.assertEqual(self.cat("", "Collections/Burial7_crop.jpg", read=False)["human_remains"], "strong")

    def test_blank_form_stays_weak(self):
        self.assertEqual(self.cat("Form W-4 employee withholding", "Downloads/W-4_2020_blank.pdf")["hr_personnel"], "weak")

    def test_code_checks_credentials_only(self):
        found = self.cat("i9 = 3; w4 = df['site']; api_key = 'abc'", "analysis/fig.py")
        self.assertEqual(set(found), {"credentials"})


class Coverage(unittest.TestCase):
    def test_list_criteria_split_with_head(self):
        subs = triage._subcriteria("Exhibit development files: research images, label copy and loan agreements")
        self.assertIn("Exhibit research images", subs)
        self.assertEqual(len(subs), 3)

    def test_stems_match_plural_and_derived(self):
        self.assertEqual(triage._stem("photographs"), triage._stem("photograph"))
        self.assertEqual(triage._stem("installation"), triage._stem("install"))


class Buckets(unittest.TestCase):
    def test_companion_pulled_in(self):
        recs = [rec("a/report.docx"), rec("a/report.pdf")]
        res = [{"file_uid": r["file_uid"], "path": r["path"], "folder": "a", "bucket": b, "why": "",
                "pulled_in_by": None, "relevance_why": ""} for r, b in zip(recs, ["keep_core", "low_value"])]
        triage.symmetry(res, recs, {})
        self.assertEqual(res[1]["bucket"], "keep_context")
        self.assertTrue(res[1]["why"].startswith("[companion]"))

    def test_brief_exclusion_beats_folder_proximity(self):
        recs = [rec(f"a/f{i}.txt") for i in range(4)]
        res = [{"file_uid": r["file_uid"], "path": r["path"], "folder": "a", "bucket": "keep_core", "why": "",
                "pulled_in_by": None, "relevance_why": ""} for r in recs[:3]]
        res.append({"file_uid": recs[3]["file_uid"], "path": recs[3]["path"], "folder": "a", "bucket": "low_value",
                    "why": "", "pulled_in_by": None, "relevance_why": "matches the form's exclusion criterion: x"})
        triage.symmetry(res, recs, {})
        self.assertEqual(res[3]["bucket"], "low_value")

    def test_restrict_policy(self):
        r = rec("x.docx", sensitivity=[{"category": "human_remains", "strength": "strong", "cues": ["burial"]}])
        level, why = triage.access_for(r, B.Brief(id="x").effective_policy())
        self.assertEqual(level, "restricted")


class NearDuplicates(unittest.TestCase):
    def test_near_duplicate_goes_to_review_not_exclusion(self):
        rows = [{"file_uid": "a", "path_norm": "a.jpg", "_dhash": 0b1010, "_imgsig": (1.5, (100, 100, 100))},
                {"file_uid": "b", "path_norm": "b.jpg", "_dhash": 0b1011, "_imgsig": (1.5, (101, 100, 99))}]
        self.assertEqual(near_duplicates(rows), 1)
        self.assertEqual(rows[1]["s02_near_duplicate_of"], "a")
        self.assertIsNone(rows[1].get("duplicate_of"))

    def test_same_layout_different_shape_not_matched(self):
        rows = [{"file_uid": "a", "path_norm": "a.jpg", "_dhash": 0, "_imgsig": (1.5, (100, 100, 100))},
                {"file_uid": "b", "path_norm": "b.jpg", "_dhash": 0, "_imgsig": (0.75, (100, 100, 100))}]
        self.assertEqual(near_duplicates(rows), 0)

    def test_canonical_of_exact_pair_never_marked(self):
        rows = [{"file_uid": "z", "path_norm": "z.jpg", "_dhash": 0, "_imgsig": None},
                {"file_uid": "a", "path_norm": "a.jpg", "_dhash": 0, "_imgsig": None},
                {"file_uid": "a2", "path_norm": "a2.jpg", "duplicate_of": "a"}]
        near_duplicates(rows)
        self.assertIsNone(rows[1].get("s02_near_duplicate_of"))


class ModelGuard(unittest.TestCase):
    def test_offline_is_default_and_calls_nothing(self):
        m = models.Models("offline")
        self.assertTrue(m.offline)
        self.assertFalse(m.has("text"))

    def test_remote_profile_refused_without_flag(self):
        with self.assertRaises(models.RemoteNotAllowed):
            models.Models("lumen")

    def test_remote_description_has_no_key(self):
        m = models.Models("lumen", allow_remote=True)
        self.assertNotIn("key", str(m.describe()).lower().replace("key_file", ""))


if __name__ == "__main__":
    unittest.main()
