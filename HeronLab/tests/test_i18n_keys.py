"""Contract test ensuring modular i18n locale files stay complete and duplicate-free."""
from __future__ import annotations

import json
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "frontend" / "src"
ENTRY_RE = re.compile(r'^  ("(?:\\.|[^"])*"): ("(?:\\.|[^"])*"),$', re.M)


def _extract_keys(block: str) -> list[str]:
    return [json.loads(match.group(1)) for match in ENTRY_RE.finditer(block)]


def test_i18n_locale_modules_have_parity_and_no_duplicates() -> None:
    files = sorted([*SRC.glob("i18n/locales/*.ts"), *SRC.glob("modules/*/locale.ts")])
    assert {path.parent.name for path in files} > {"locales"}, "No locale files found"

    seen_zh: dict[str, str] = {}
    seen_en: dict[str, str] = {}

    for path in files:
        text = path.read_text(encoding="utf-8")
        parts = text.split("export const en:")
        assert len(parts) == 2, f"{path.relative_to(SRC)}: expected both zh and en blocks"

        zh_keys = _extract_keys(parts[0])
        en_keys = _extract_keys(parts[1])
        assert zh_keys, f"{path.relative_to(SRC)}: no zh keys parsed"
        assert set(zh_keys) == set(en_keys), (
            f"{path.relative_to(SRC)}: zh/en mismatch: "
            f"only zh={set(zh_keys) - set(en_keys)}, only en={set(en_keys) - set(zh_keys)}"
        )

        for key in zh_keys:
            assert key not in seen_zh, f"Duplicate zh key {key!r} in {seen_zh[key]} and {path.relative_to(SRC)}"
            seen_zh[key] = str(path.relative_to(SRC))
        for key in en_keys:
            assert key not in seen_en, f"Duplicate en key {key!r} in {seen_en[key]} and {path.relative_to(SRC)}"
            seen_en[key] = str(path.relative_to(SRC))


def test_a_modules_texts_are_registered_and_used_by_itself_alone() -> None:
    """Another module or the framework would show nothing where this module is missing."""
    registry = (SRC / "moduleRegistry.ts").read_text(encoding="utf-8")
    sources = {path: path.read_text(encoding="utf-8") for path in SRC.rglob("*.ts*")}
    for locale in sorted(SRC.glob("modules/*/locale.ts")):
        module = locale.parent
        name = re.search(rf'import \* as (\w+) from "\./modules/{module.name}/locale";', registry)
        assert name and f"    texts: {name[1]},\n" in registry, f"{module.name}: its texts are not registered"
        keys = set(_extract_keys(sources[locale].split("export const en:")[0]))
        # Keys put together from parts, such as `quiz.manage.${action}`, share a prefix with a module's.
        prefixes = {key.split(".")[0] for key in keys} - {"tab", "notice"}
        found = {
            (str(path.relative_to(SRC)), text)
            for path, source in sources.items()
            if module not in path.parents and path.name != "moduleRegistry.ts"
            for text in re.findall(r'["`]([a-z]\w*\.[^"`\s]*)["`]', source)
            if text in keys or ("${" in text and text.split(".")[0] in prefixes)
        }
        assert not found, module.name
