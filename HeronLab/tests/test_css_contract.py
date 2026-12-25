"""Contract tests enforcing the two-layer CSS modularization rules."""
from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "frontend" / "src"
STYLES_AGG = SRC / "styles.css"
MODULES_DIR = SRC / "modules"

COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
HEX_COLOR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
RGB_COLOR_RE = re.compile(r"\brgba?\s*\(")
FONT_FAMILY_RE = re.compile(r"font-family\s*:\s*([^;]+);")
IMPORT_RE = re.compile(r'@import\s+"(\./styles/[^"]+\.css)"\s*;')


def _strip_var_calls(line: str) -> str:
    """Remove var(...) expressions so fallback values inside var() do not trigger false positives."""
    out = []
    i = 0
    while i < len(line):
        idx = line.find("var(", i)
        if idx == -1:
            out.append(line[i:])
            break
        out.append(line[i:idx])
        depth = 0
        j = idx + 3
        while j < len(line):
            if line[j] == "(":
                depth += 1
            elif line[j] == ")":
                depth -= 1
                if depth == 0:
                    j += 1
                    break
            j += 1
        i = j
    return "".join(out)


def test_styles_aggregator_is_thin_and_imports_exist() -> None:
    text = STYLES_AGG.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert len(lines) <= 100, f"styles.css grew to {len(lines)} lines; keep it as a thin aggregator"
    imports = IMPORT_RE.findall(text)
    assert imports, "styles.css should import Layer 1 stylesheets from ./styles/*.css"
    for rel in imports:
        target = (SRC / rel.lstrip("./")).resolve()
        assert target.is_file(), f"Missing stylesheet imported by styles.css: {rel}"


def test_module_css_uses_only_global_color_and_font_tokens() -> None:
    css_files = sorted(MODULES_DIR.rglob("*.css"))
    assert css_files, "Expected module CSS files under frontend/src/modules/"

    color_violations: list[str] = []
    font_violations: list[str] = []

    for path in css_files:
        rel = path.relative_to(SRC).as_posix()
        clean = COMMENT_RE.sub("", path.read_text(encoding="utf-8"))
        for lineno, line in enumerate(clean.splitlines(), 1):
            stripped = _strip_var_calls(line)
            if HEX_COLOR_RE.search(stripped) or RGB_COLOR_RE.search(stripped):
                color_violations.append(f"{rel}:{lineno}: {line.strip()}")
            for match in FONT_FAMILY_RE.finditer(line):
                val = match.group(1).strip()
                if val != "inherit" and not val.startswith("var(--font-"):
                    font_violations.append(f"{rel}:{lineno}: {line.strip()}")

    assert not color_violations, "Hardcoded colors in module CSS:\n" + "\n".join(color_violations)
    assert not font_violations, "Hardcoded font-family in module CSS:\n" + "\n".join(font_violations)
