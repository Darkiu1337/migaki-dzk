"""Static i18n catalog coverage test (E9)."""
from __future__ import annotations

import ast
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUI = ROOT / "gui" / "src"
CATALOGS = ("en", "pt-BR", "pt")


def _load(lang: str) -> dict:
    return json.loads((GUI / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))


class I18nCatalogTests(unittest.TestCase):
    def test_catalogs_match_and_pt_policy_is_consistent(self):
        en = _load("en")
        pt_br = _load("pt-BR")
        pt = _load("pt")
        self.assertEqual(set(en), set(pt_br))
        self.assertEqual(set(en), set(pt))
        # Policy: pt and pt-BR share the same reviewed values.
        self.assertEqual(pt_br, pt)

    def test_every_translation_literal_exists_in_all_catalogs(self):
        used: dict[str, str] = {}
        for path in list(GUI.glob("*.qml")) + list(GUI.glob("*.cpp")):
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r'(?:qsTr|tr)\(\s*"((?:[^"\\]|\\.)*)"', text):
                try:
                    value = ast.literal_eval('"' + match.group(1) + '"')
                except Exception:
                    continue
                if value:
                    used.setdefault(value, path.name)
        missing = {lang: sorted(k for k in used if k not in _load(lang)) for lang in CATALOGS}
        for lang, keys in missing.items():
            self.assertEqual(keys, [], f"{lang} missing {len(keys)} string(s): {keys[:20]}")


if __name__ == "__main__":
    unittest.main()
