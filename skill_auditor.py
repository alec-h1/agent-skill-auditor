#!/usr/bin/env python3
"""Agent Skill Auditor CLI — deterministic structural + heuristic auditor.

Audits a single Agent Skill directory (containing SKILL.md) or recursively
scans a directory tree of skills against Agent Skills Best Practices.

Zero external dependencies (Python 3.9+ stdlib only). Non-interactive.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

BUNDLED_DIRS = ("references", "scripts", "assets", "examples", "resources")
REF_PATTERN = re.compile(
    r"(?:(?:\./)?(?:references|scripts|assets|examples|resources)/[A-Za-z0-9._/\-]+)"
)
VAGUE_REF_RE = re.compile(
    r"\b(?:see|check|refer to)\s+`?(?:\./)?(?:references|scripts|assets|examples|resources)/`?\s*(?:for\s+(?:more\s+)?details?|folder|directory)?",
    re.IGNORECASE,
)
FILLER_PATTERNS = (
    (re.compile(r"^#{1,3}\s+what\s+is\b", re.IGNORECASE | re.MULTILINE), "Textbook intro heading ('What is ...') — omit basics the model already knows"),
    (re.compile(r"\bhandle\s+errors\s+appropriately\b", re.IGNORECASE), "Generic boilerplate phrase ('handle errors appropriately')"),
    (re.compile(r"\bfollow\s+best\s+practices\b", re.IGNORECASE), "Generic boilerplate phrase ('follow best practices')"),
    (re.compile(r"\bensure\s+(?:proper|good)\s+(?:error\s+handling|security|performance)\b", re.IGNORECASE), "Vague directive without concrete criteria"),
)
GOTCHA_HEADING_RE = re.compile(r"^#{1,3}\s+.*(?:gotcha|pitfall|caveat|failure\s+point|common\s+mistake|anti-pattern|trap)", re.IGNORECASE | re.MULTILINE)
VALIDATION_RE = re.compile(r"\b(?:validat|verif|re-run|dry[- ]run|check\s+the\s+output|confirm\s+all|repeat\s+until|test\s+case)\w*\b", re.IGNORECASE)
TRIGGER_WHEN_RE = re.compile(r"\b(?:use\s+(?:this\s+skill\s+)?when|use\s+for|trigger\s+when|activate\s+when|invoke\s+when)\b", re.IGNORECASE)
TRIGGER_DONT_RE = re.compile(r"\b(?:don'?t\s+use|do\s+not\s+use|not\s+for|rather\s+than)\b", re.IGNORECASE)
SHELL_INTERACTIVE_RE = re.compile(r"\bread\s+-[a-zA-Z]*p\b")
JS_INTERACTIVE_RE = re.compile(r"\breadline\.createInterface\b")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def parse_frontmatter(text: str) -> tuple[dict[str, str], str, list[dict[str, str]]]:
    issues: list[dict[str, str]] = []
    if not text.startswith("---\n") and not text.startswith("---\r\n"):
        issues.append({
            "severity": "error",
            "category": "frontmatter",
            "code": "MISSING_FRONTMATTER",
            "message": "SKILL.md must start with YAML frontmatter ('---').",
        })
        return {}, text, issues

    lines = text.splitlines()
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break

    if end_idx is None:
        issues.append({
            "severity": "error",
            "category": "frontmatter",
            "code": "UNCLOSED_FRONTMATTER",
            "message": "Opening frontmatter '---' has no closing '---'.",
        })
        return {}, text, issues

    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :])
    fields: dict[str, str] = {}

    i = 0
    while i < len(fm_lines):
        raw = fm_lines[i]
        if not raw.strip() or raw.lstrip().startswith("#"):
            i += 1
            continue
        m = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", raw)
        if not m:
            i += 1
            continue
        key, val = m.group(1), m.group(2).strip()
        if val in (">", ">-", "|", "|-"):
            block: list[str] = []
            i += 1
            while i < len(fm_lines) and (
                fm_lines[i].startswith(" ")
                or fm_lines[i].startswith("\t")
                or fm_lines[i].strip() == ""
            ):
                block.append(fm_lines[i].strip())
                i += 1
            fields[key] = " ".join(p for p in block if p)
            continue

        if val and not ((val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'"))):
            if ": " in val:
                issues.append({
                    "severity": "error",
                    "category": "frontmatter",
                    "code": "UNQUOTED_COLON",
                    "message": f"Frontmatter '{key}' contains unquoted ': ' which breaks YAML parsers; wrap in quotes or use '>-'.",
                })
        fields[key] = val.strip("\"'")
        i += 1

    return fields, body, issues


def strip_code_blocks(markdown: str) -> str:
    return re.sub(r"```[\s\S]*?```", "", markdown)


def find_dense_paragraphs(body: str) -> list[dict[str, Any]]:
    prose = strip_code_blocks(body)
    dense: list[dict[str, Any]] = []
    # Split into blank-line chunks, then split individual list items inside each chunk
    for chunk in re.split(r"\n\s*\n", prose):
        blocks: list[str] = []
        current: list[str] = []
        for raw_line in chunk.splitlines():
            stripped = raw_line.strip()
            if not stripped:
                continue
            if re.match(r"^(?:[-*+]\s+|\d+\.\s+)", stripped):
                if current:
                    blocks.append(" ".join(current))
                current = [stripped]
            else:
                current.append(stripped)
        if current:
            blocks.append(" ".join(current))

        for block in blocks:
            if not block or block.startswith(("#", "|", ">", "---")):
                continue
            words = block.split()
            if len(words) >= 80:
                preview = " ".join(words[:12]) + "..."
                dense.append({"words": len(words), "preview": preview})
    return dense


def compute_rubric(
    stats: dict[str, Any],
    issues: list[dict[str, str]],
    desc: str,
    body: str,
) -> dict[str, str]:
    codes = {i["code"] for i in issues}

    # 1. Trigger & Description
    if {"MISSING_DESCRIPTION", "MISSING_FRONTMATTER", "UNCLOSED_FRONTMATTER", "UNQUOTED_COLON"} & codes:
        trigger = "Weak"
    elif {"SHORT_DESCRIPTION", "ANGLE_BRACKETS_IN_DESC", "MISSING_TRIGGER_WHEN"} & codes:
        trigger = "Moderate"
    elif "MISSING_TRIGGER_BOUNDARY" in codes and len(desc) < 120:
        trigger = "Moderate"
    else:
        trigger = "Strong"

    # 2. Real Expertise & Signal (heuristic baseline; human review refines)
    filler_hits = sum(1 for i in issues if i["code"] == "GENERIC_FILLER")
    if filler_hits >= 2:
        expertise = "Weak"
    elif filler_hits == 1:
        expertise = "Moderate"
    else:
        expertise = "Strong"

    # 3. Context Economy
    if {"OVER_LINE_LIMIT", "OVER_TOKEN_LIMIT"} & codes:
        economy = "Weak"
    elif {"NEAR_LINE_LIMIT", "NEAR_TOKEN_LIMIT"} & codes or filler_hits >= 1:
        economy = "Moderate"
    else:
        economy = "Strong"

    # 4. Progressive Disclosure (N/A for lean single-file skills < 300 lines)
    bundled_count = len(stats["bundled_files"])
    if bundled_count == 0 and stats["lines"] <= 300 and "BROKEN_LINK" not in codes:
        disclosure = "N/A"
    elif {"ORPHANED_FILE", "BROKEN_LINK"} & codes:
        disclosure = "Weak"
    elif "VAGUE_REFERENCE_TRIGGER" in codes or (bundled_count == 0 and stats["lines"] > 300):
        disclosure = "Moderate"
    else:
        disclosure = "Strong"

    # 5. Calibrated Control & Defaults
    if "INTERACTIVE_SCRIPT" in codes:
        control = "Moderate"
    else:
        control = "Strong"

    # 6. Failure-Mode Defenses
    has_gotchas = stats["has_gotchas"]
    has_validation = stats["has_validation"]
    if has_gotchas and has_validation:
        defenses = "Strong"
    elif has_gotchas or has_validation:
        defenses = "Moderate"
    else:
        defenses = "Weak"

    # 7. Structural Fitness & Scannability
    dense_count = len(stats["dense_paragraphs"])
    if dense_count >= 2:
        structure = "Weak"
    elif dense_count == 1:
        structure = "Moderate"
    else:
        structure = "Strong"

    return {
        "trigger_description": trigger,
        "real_expertise": expertise,
        "context_economy": economy,
        "progressive_disclosure": disclosure,
        "calibrated_control": control,
        "failure_defenses": defenses,
        "structural_fitness": structure,
    }


def audit_skill(target: Path) -> dict[str, Any]:
    if target.is_file() and target.name == "SKILL.md":
        skill_dir = target.parent
        skill_md = target
    else:
        skill_dir = target
        skill_md = skill_dir / "SKILL.md"

    issues: list[dict[str, str]] = []
    if not skill_md.is_file():
        return {
            "skill_dir": str(skill_dir),
            "name": skill_dir.name,
            "ok": False,
            "readiness": "High-Impact Defects",
            "stats": {},
            "rubric": {},
            "issues": [{
                "severity": "error",
                "category": "structure",
                "code": "MISSING_SKILL_MD",
                "message": f"SKILL.md not found at {skill_md}",
            }],
        }

    text = skill_md.read_text(encoding="utf-8")
    line_count = len(text.splitlines())
    est_tokens = max(1, len(text) // 4)

    # Budget checks
    if line_count > 500:
        issues.append({
            "severity": "error",
            "category": "budget",
            "code": "OVER_LINE_LIMIT",
            "message": f"SKILL.md is {line_count} lines (recommended max: 500). Move conditional detail to references/.",
        })
    elif line_count > 400:
        issues.append({
            "severity": "warning",
            "category": "budget",
            "code": "NEAR_LINE_LIMIT",
            "message": f"SKILL.md is {line_count} lines (approaching 500-line guideline).",
        })

    if est_tokens > 5000:
        issues.append({
            "severity": "error",
            "category": "budget",
            "code": "OVER_TOKEN_LIMIT",
            "message": f"SKILL.md is ~{est_tokens} tokens (recommended max: 5,000).",
        })
    elif est_tokens > 4000:
        issues.append({
            "severity": "warning",
            "category": "budget",
            "code": "NEAR_TOKEN_LIMIT",
            "message": f"SKILL.md is ~{est_tokens} tokens (approaching 5,000-token guideline).",
        })

    # Frontmatter & trigger checks
    fields, body, fm_issues = parse_frontmatter(text)
    issues.extend(fm_issues)

    name = fields.get("name", "").strip()
    desc = fields.get("description", "").strip()

    if not name:
        issues.append({
            "severity": "error",
            "category": "frontmatter",
            "code": "MISSING_NAME",
            "message": "Frontmatter is missing required 'name' field.",
        })
    else:
        if not NAME_RE.match(name):
            issues.append({
                "severity": "warning",
                "category": "frontmatter",
                "code": "INVALID_NAME_FORMAT",
                "message": f"Skill name '{name}' should be lowercase alphanumeric with hyphens.",
            })
        if skill_dir.name and skill_dir.name != name:
            issues.append({
                "severity": "warning",
                "category": "frontmatter",
                "code": "NAME_DIR_MISMATCH",
                "message": f"Skill name '{name}' does not match parent folder '{skill_dir.name}'.",
            })

    if not desc:
        issues.append({
            "severity": "error",
            "category": "trigger",
            "code": "MISSING_DESCRIPTION",
            "message": "Frontmatter is missing required 'description' field.",
        })
    else:
        if "<" in desc or ">" in desc:
            issues.append({
                "severity": "warning",
                "category": "trigger",
                "code": "ANGLE_BRACKETS_IN_DESC",
                "message": "Description contains '<' or '>' (rejected as XML-like tags by some clients).",
            })
        if len(desc) < 40:
            issues.append({
                "severity": "warning",
                "category": "trigger",
                "code": "SHORT_DESCRIPTION",
                "message": f"Description is very brief ({len(desc)} chars); state both what the skill does and when to trigger it.",
            })
        if not TRIGGER_WHEN_RE.search(desc):
            issues.append({
                "severity": "info",
                "category": "trigger",
                "code": "MISSING_TRIGGER_WHEN",
                "message": "Description does not explicitly state when to activate (e.g., 'Use when...').",
            })
        if not TRIGGER_DONT_RE.search(desc):
            issues.append({
                "severity": "info",
                "category": "trigger",
                "code": "MISSING_TRIGGER_BOUNDARY",
                "message": "Description has no negative boundary ('Don't use for...'); consider adding one if sibling skills overlap.",
            })

    # Bundled files & progressive disclosure checks
    bundled_files: list[str] = []
    for sub in BUNDLED_DIRS:
        sub_path = skill_dir / sub
        if sub_path.is_dir():
            for p in sorted(sub_path.rglob("*")):
                rel_path = p.relative_to(skill_dir)
                if p.is_file() and not any(part.startswith(".") or part == "__pycache__" for part in rel_path.parts):
                    bundled_files.append(rel_path.as_posix())

    orphaned_files: list[str] = []
    for rel in bundled_files:
        if rel not in body and Path(rel).name not in body:
            orphaned_files.append(rel)
            issues.append({
                "severity": "error",
                "category": "progressive_disclosure",
                "code": "ORPHANED_FILE",
                "message": f"Bundled file '{rel}' is never mentioned in SKILL.md (invisible to progressive disclosure).",
            })

    referenced = sorted({m.group(0).lstrip("./").rstrip(".,:;)`'\"") for m in REF_PATTERN.finditer(body)})
    broken_links: list[str] = []
    for ref in referenced:
        if ref.endswith("/"):
            continue
        if not (skill_dir / ref).exists():
            broken_links.append(ref)
            issues.append({
                "severity": "error",
                "category": "progressive_disclosure",
                "code": "BROKEN_LINK",
                "message": f"SKILL.md references '{ref}', which does not exist in {skill_dir}.",
            })

    for m in VAGUE_REF_RE.finditer(body):
        line_start = body.rfind("\n", 0, m.start()) + 1
        prefix = body[line_start : m.start()].lower()
        if re.search(r"\b(?:never|avoid|don'?t|not)\b", prefix):
            continue
        issues.append({
            "severity": "warning",
            "category": "progressive_disclosure",
            "code": "VAGUE_REFERENCE_TRIGGER",
            "message": "Found generic directory pointer (e.g. 'see references/ for details'); state the exact condition for loading each file.",
        })
        break

    # Interactive prompt scan in scripts/
    for rel in bundled_files:
        if not rel.startswith("scripts/"):
            continue
        script_path = skill_dir / rel
        try:
            script_text = script_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        suffix = script_path.suffix.lower()
        if suffix == ".py":
            try:
                tree = ast.parse(script_text)
                has_input = any(
                    isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "input"
                    for node in ast.walk(tree)
                )
            except SyntaxError:
                has_input = False
            if has_input:
                issues.append({
                    "severity": "warning",
                    "category": "scripts",
                    "code": "INTERACTIVE_SCRIPT",
                    "message": f"Script '{rel}' calls Python input(); agent shells are non-interactive.",
                })
        elif suffix in (".sh", ".bash", ".zsh"):
            if any(SHELL_INTERACTIVE_RE.search(ln) for ln in script_text.splitlines() if not ln.lstrip().startswith("#")):
                issues.append({
                    "severity": "warning",
                    "category": "scripts",
                    "code": "INTERACTIVE_SCRIPT",
                    "message": f"Script '{rel}' uses shell 'read -p'; agent shells are non-interactive.",
                })
        elif suffix in (".js", ".mjs", ".cjs", ".ts"):
            if any(JS_INTERACTIVE_RE.search(ln) for ln in script_text.splitlines() if not ln.lstrip().startswith("//")):
                issues.append({
                    "severity": "warning",
                    "category": "scripts",
                    "code": "INTERACTIVE_SCRIPT",
                    "message": f"Script '{rel}' uses Node readline.createInterface; agent shells are non-interactive.",
                })

    # Content & scannability heuristics
    for pat, msg in FILLER_PATTERNS:
        if pat.search(body):
            issues.append({
                "severity": "warning",
                "category": "context_economy",
                "code": "GENERIC_FILLER",
                "message": msg,
            })

    dense_paragraphs = find_dense_paragraphs(body)
    for dp in dense_paragraphs:
        issues.append({
            "severity": "warning",
            "category": "scannability",
            "code": "DENSE_PROSE_WALL",
            "message": f"Dense paragraph ({dp['words']} words) starting with \"{dp['preview']}\" — consider splitting constraints into bullets or Gotchas.",
        })

    has_gotchas = bool(GOTCHA_HEADING_RE.search(body))
    has_validation = bool(VALIDATION_RE.search(body))
    if not has_gotchas:
        issues.append({
            "severity": "info",
            "category": "failure_defenses",
            "code": "NO_GOTCHAS_SECTION",
            "message": "No dedicated Gotchas / Pitfalls section found — consider capturing recurring agent failure modes inline.",
        })

    stats = {
        "lines": line_count,
        "estimated_tokens": est_tokens,
        "bundled_files": bundled_files,
        "orphaned_files": orphaned_files,
        "broken_links": broken_links,
        "dense_paragraphs": dense_paragraphs,
        "has_gotchas": has_gotchas,
        "has_validation": has_validation,
    }
    rubric = compute_rubric(stats, issues, desc, body)

    error_count = sum(1 for i in issues if i["severity"] == "error")
    warn_count = sum(1 for i in issues if i["severity"] == "warning")
    if error_count > 0:
        readiness = "High-Impact Defects"
    elif warn_count > 0 or "Weak" in rubric.values():
        readiness = "Needs Refinement"
    else:
        readiness = "Ship Ready"

    return {
        "skill_dir": str(skill_dir),
        "name": name or skill_dir.name,
        "ok": error_count == 0,
        "readiness": readiness,
        "stats": stats,
        "rubric": rubric,
        "issues": issues,
    }


def discover_skills(root: Path) -> list[Path]:
    if (root / "SKILL.md").is_file():
        return [root]
    found: list[Path] = []
    for skill_md in sorted(root.rglob("SKILL.md")):
        if any(part == ".git" or part == "node_modules" for part in skill_md.parts):
            continue
        found.append(skill_md.parent)
    return found


def render_terminal(results: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for r in results:
        tag = "PASS" if r["ok"] else "FAIL"
        lines.append(f"[{tag}] {r['name']} — {r['readiness']}")
        st = r.get("stats", {})
        if st:
            lines.append(
                f"  Lines: {st['lines']}/500 | Est. tokens: ~{st['estimated_tokens']}/5000 | "
                f"Bundled: {len(st['bundled_files'])} | Orphans: {len(st['orphaned_files'])}"
            )
        if not r["issues"]:
            lines.append("  No issues detected.")
        else:
            for item in r["issues"]:
                lines.append(f"  - [{item['severity'].upper()}] {item['code']}: {item['message']}")
        lines.append("")
    return "\n".join(lines).rstrip()


def render_markdown(results: list[dict[str, Any]]) -> str:
    dim_labels = [
        ("trigger_description", "Trigger & description"),
        ("real_expertise", "Real expertise & signal"),
        ("context_economy", "Context economy"),
        ("progressive_disclosure", "Progressive disclosure"),
        ("calibrated_control", "Calibrated control"),
        ("failure_defenses", "Failure-mode defenses"),
        ("structural_fitness", "Structural fitness"),
    ]
    out: list[str] = ["### Agent Skill Audit Scorecard", ""]
    header = "| Dimension | " + " | ".join(f"`{r['name']}`" for r in results) + " |"
    sep = "| :--- | " + " | ".join(":---:" for _ in results) + " |"
    out.extend([header, sep])
    for key, label in dim_labels:
        row = f"| {label} | " + " | ".join(r.get("rubric", {}).get(key, "—") for r in results) + " |"
        out.append(row)
    out.append(f"| **Readiness** | " + " | ".join(f"**{r['readiness']}**" for r in results) + " |")
    out.append("")

    for r in results:
        st = r.get("stats", {})
        out.append(f"### `{r['name']}` ({st.get('lines', 0)} lines, ~{st.get('estimated_tokens', 0)} tokens, {len(st.get('bundled_files', []))} bundled files)")
        if not r["issues"]:
            out.append("- No structural or heuristic defects detected.")
        else:
            for item in r["issues"]:
                out.append(f"- **[{item['severity'].upper()}] `{item['code']}`**: {item['message']}")
        out.append("")
    return "\n".join(out).rstrip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit one or more Agent Skills against Agent Skills Best Practices."
    )
    parser.add_argument(
        "paths",
        nargs="+",
        help="Path(s) to a skill directory, SKILL.md file, or root folder containing skills (with --scan).",
    )
    parser.add_argument(
        "--scan",
        action="store_true",
        help="Recursively discover and audit all SKILL.md files under the given path(s).",
    )
    parser.add_argument(
        "--format",
        choices=("terminal", "markdown", "json"),
        default="terminal",
        help="Output format (default: terminal).",
    )
    parser.add_argument(
        "--fail-on",
        choices=("error", "warning", "none"),
        default="error",
        help="Exit non-zero if any skill has findings at or above this severity (default: error).",
    )
    args = parser.parse_args(argv)

    targets: list[Path] = []
    for raw in args.paths:
        p = Path(raw).expanduser().resolve()
        if args.scan and p.is_dir():
            discovered = discover_skills(p)
            if not discovered:
                print(f"No SKILL.md files found under {p}", file=sys.stderr)
            targets.extend(discovered)
        else:
            targets.append(p)

    if not targets:
        return 2

    results = [audit_skill(t) for t in targets]

    if args.format == "json":
        print(json.dumps({"skills": results}, indent=2))
    elif args.format == "markdown":
        print(render_markdown(results))
    else:
        print(render_terminal(results))

    if args.fail_on == "none":
        return 0
    if args.fail_on == "warning":
        has_fail = any(i["severity"] in ("error", "warning") for r in results for i in r["issues"])
    else:
        has_fail = any(i["severity"] == "error" for r in results for i in r["issues"])
    return 1 if has_fail else 0


if __name__ == "__main__":
    sys.exit(main())
