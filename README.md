# Agent Skill Auditor

[![Audit Skills & Run Tests](https://github.com/alec-h1/agent-skill-auditor/actions/workflows/ci.yml/badge.svg)](https://github.com/alec-h1/agent-skill-auditor/actions/workflows/ci.yml)

A **browser GUI** and **zero-dependency Python CLI** for auditing Agent Skills (`SKILL.md` + bundled `references/`, `scripts/`, `assets/`) against the [Agent Skills Best Practices](https://agentskills.io/skill-creation/best-practices).

## Live Browser GUI (No Setup Needed)

Open **[https://alec-h1.github.io/agent-skill-auditor/](https://alec-h1.github.io/agent-skill-auditor/)** on any computer, tablet, or phone.

- **100% client-side & zero dependencies:** Your files never leave your browser, and `index.html` even works offline if downloaded.
- **Load skills your way:** Open a local skill folder, upload `SKILL.md`, drag & drop, paste/edit live, or explore 5 built-in samples.
- **Real-time checks:** Line/token budget meters, YAML frontmatter validation, orphaned bundled file detection, broken relative links, interactive script scanning, dense prose-wall detection, and a 7-dimension interactive rubric with anti-tunnel-vision `N/A` calibration.
- **Export:** Copy Markdown scorecards, download JSON, or copy a ready-to-paste `/skill-craft` rewrite prompt.

---

## Python CLI (Optional — for Repos & CI)

Requires Python 3.9+ (standard library only; no `pip install`).

```bash
# Audit a single skill directory
python3 skill_auditor.py .agents/skills/skill-audit

# Recursively scan an entire skills folder
python3 skill_auditor.py --scan .agents/skills

# Generate a Markdown scorecard table
python3 skill_auditor.py --scan .agents/skills --format markdown

# Output JSON for CI and fail on warnings
python3 skill_auditor.py --scan .agents/skills --format json --fail-on warning
```

### Run Unit Tests

```bash
python3 -m unittest discover -s tests -v
```

## Included Agent Skills

This repository also stores versioned copies of the two companion skills in `.agents/skills/`:
- **`.agents/skills/skill-craft`** — Lean skill authoring and refactoring workflow.
- **`.agents/skills/skill-audit`** — Structured read-only skill audit workflow, rubric, and structural linter.

## License

Copyright © 2026 `alec-h1`. All Rights Reserved. See [LICENSE](./LICENSE) for details.
