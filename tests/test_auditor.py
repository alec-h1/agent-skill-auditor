import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import skill_auditor  # noqa: E402


class SkillAuditorTests(unittest.TestCase):
    def _make_skill(self, base: Path, name: str, content: str, extras: dict[str, str] | None = None) -> Path:
        skill_dir = base / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(content, encoding="utf-8")
        for rel, body in (extras or {}).items():
            fp = skill_dir / rel
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(body, encoding="utf-8")
        return skill_dir

    def test_clean_lean_skill_marks_progressive_disclosure_na(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill_dir = self._make_skill(
                Path(tmp),
                "lean-skill",
                "---\n"
                "name: lean-skill\n"
                "description: >-\n"
                "  Runs quick migration checks. Use when verifying SQL schemas.\n"
                "  Don't use for creating databases.\n"
                "---\n\n"
                "# Lean Skill\n\n"
                "1. Run `sqlcheck` and validate all tables.\n\n"
                "## Gotchas\n"
                "- Soft-deleted rows require `WHERE deleted_at IS NULL`.\n",
            )
            res = skill_auditor.audit_skill(skill_dir)
            self.assertTrue(res["ok"])
            self.assertEqual(res["readiness"], "Ship Ready")
            self.assertEqual(res["rubric"]["progressive_disclosure"], "N/A")
            self.assertEqual(res["rubric"]["failure_defenses"], "Strong")

    def test_detects_orphaned_files_and_broken_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill_dir = self._make_skill(
                Path(tmp),
                "broken-refs",
                "---\n"
                "name: broken-refs\n"
                "description: Use when testing reference hygiene. Don't use otherwise.\n"
                "---\n\n"
                "Read `references/used.md` and `references/missing.md`.\n"
                "See references/ for details.\n",
                extras={
                    "references/used.md": "used",
                    "references/orphan.md": "never referenced",
                },
            )
            res = skill_auditor.audit_skill(skill_dir)
            codes = {i["code"] for i in res["issues"]}
            self.assertFalse(res["ok"])
            self.assertIn("ORPHANED_FILE", codes)
            self.assertIn("BROKEN_LINK", codes)
            self.assertIn("VAGUE_REFERENCE_TRIGGER", codes)
            self.assertEqual(res["rubric"]["progressive_disclosure"], "Weak")

    def test_dot_directory_parent_does_not_hide_bundled_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            dot_root = Path(tmp) / ".agents" / "skills"
            skill_dir = self._make_skill(
                dot_root,
                "dot-skill",
                "---\n"
                "name: dot-skill\n"
                "description: Use when auditing hidden parent paths. Don't use otherwise.\n"
                "---\n\n"
                "Run `scripts/check.py` to validate.\n\n"
                "## Gotchas\n- Always pass `--json`.\n",
                extras={"scripts/check.py": "print('ok')\n"},
            )
            res = skill_auditor.audit_skill(skill_dir)
            self.assertEqual(res["stats"]["bundled_files"], ["scripts/check.py"])
            self.assertEqual(res["rubric"]["progressive_disclosure"], "Strong")

    def test_detects_unquoted_colon_and_interactive_scripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill_dir = self._make_skill(
                Path(tmp),
                "bad-yaml",
                "---\n"
                "name: bad-yaml\n"
                "description: Bad: unquoted colon <tag> here\n"
                "---\n\n"
                "Run `scripts/ask.py` and `scripts/ask.sh`.\n",
                extras={
                    "scripts/ask.py": "name = input('Name: ')\nprint(name)\n",
                    "scripts/ask.sh": "#!/usr/bin/env bash\nread -p 'Continue? ' ans\n",
                },
            )
            res = skill_auditor.audit_skill(skill_dir)
            codes = {i["code"] for i in res["issues"]}
            self.assertIn("UNQUOTED_COLON", codes)
            self.assertIn("ANGLE_BRACKETS_IN_DESC", codes)
            self.assertIn("INTERACTIVE_SCRIPT", codes)

    def test_detects_filler_and_dense_prose_walls(self):
        long_para = " ".join(["constraint"] * 90)
        with tempfile.TemporaryDirectory() as tmp:
            skill_dir = self._make_skill(
                Path(tmp),
                "prose-heavy",
                "---\n"
                "name: prose-heavy\n"
                "description: Use when testing filler and dense prose.\n"
                "---\n\n"
                "## What is JSON and why it matters\n"
                "Always handle errors appropriately and follow best practices.\n\n"
                f"{long_para}\n",
            )
            res = skill_auditor.audit_skill(skill_dir)
            codes = {i["code"] for i in res["issues"]}
            self.assertIn("GENERIC_FILLER", codes)
            self.assertIn("DENSE_PROSE_WALL", codes)
            self.assertEqual(res["rubric"]["real_expertise"], "Weak")

    def test_scan_and_markdown_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_skill(
                root,
                "alpha",
                "---\nname: alpha\ndescription: Use when testing alpha. Don't use for beta.\n---\nValidate output.\n## Gotchas\n- Check nulls.\n",
            )
            self._make_skill(
                root,
                "beta",
                "---\nname: beta\ndescription: Use when testing beta. Don't use for alpha.\n---\nValidate output.\n## Gotchas\n- Check timeouts.\n",
            )
            discovered = skill_auditor.discover_skills(root)
            self.assertEqual(len(discovered), 2)
            results = [skill_auditor.audit_skill(p) for p in discovered]
            md = skill_auditor.render_markdown(results)
            self.assertIn("| `alpha` | `beta` |", md)
            # Ensure JSON serializability
            payload = json.dumps({"skills": results})
            self.assertIn("alpha", payload)


if __name__ == "__main__":
    unittest.main()
