"""Contract test ensuring modular i18n locale files stay complete and duplicate-free."""
from __future__ import annotations

import json
import re
from pathlib import Path

LOCALES_DIR = Path(__file__).resolve().parents[1] / "frontend" / "src" / "i18n" / "locales"
ENTRY_RE = re.compile(r'^  ("(?:\\.|[^"])*"): ("(?:\\.|[^"])*"),$', re.M)


def _extract_keys(block: str) -> list[str]:
    return [json.loads(match.group(1)) for match in ENTRY_RE.finditer(block)]


def test_i18n_locale_modules_have_parity_and_no_duplicates() -> None:
    files = sorted(LOCALES_DIR.glob("*.ts"))
    assert files, "No locale files found"

    seen_zh: dict[str, str] = {}
    seen_en: dict[str, str] = {}

    for path in files:
        text = path.read_text(encoding="utf-8")
        parts = text.split("export const en:")
        assert len(parts) == 2, f"{path.name}: expected both zh and en blocks"

        zh_keys = _extract_keys(parts[0])
        en_keys = _extract_keys(parts[1])
        assert zh_keys, f"{path.name}: no zh keys parsed"
        assert set(zh_keys) == set(en_keys), (
            f"{path.name}: zh/en mismatch: "
            f"only zh={set(zh_keys) - set(en_keys)}, only en={set(en_keys) - set(zh_keys)}"
        )

        for key in zh_keys:
            assert key not in seen_zh, f"Duplicate zh key {key!r} in {seen_zh[key]} and {path.name}"
            seen_zh[key] = path.name
        for key in en_keys:
            assert key not in seen_en, f"Duplicate en key {key!r} in {seen_en[key]} and {path.name}"
            seen_en[key] = path.name
