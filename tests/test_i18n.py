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

# Dynamic messages produced by core/config/glossary code are formatted at
# runtime, so the static qsTr() scanner cannot see their catalog keys.  Keep
# them explicit here to guarantee all three catalogs stay in sync.
DYNAMIC_CORE_KEYS = (
    "Could not save settings: %1",
    "Could not save %1: %2",
    "Could not lock %1: %2",
    "Could not open textbox: %1",
    "Could not repair package.json: %1",
    "Could not detect game: %1",
    "Could not create the Live Editor token: %1",
    "Could not create the Live Editor token: token is too short",
    "Corrupt %1 — restore the backup.",
    "%1 — restore the backup first.",
    "Unknown translation setting '%1'.",
    "%1 must be a language code like ja, en or pt-BR.",
    "context_lines must be an integer between 0 and 50.",
    "context_lines must be between 0 and 50.",
    "browser_hidden must be 0 or 1.",
    "debugport must be a port number between 1024 and 65535.",
    "debugport must be between 1024 and 65535.",
    "cdp_timeout must be between 1 and 300 seconds.",
    "%1 must be a single line.",
    "deepl_url must start with http:// or https://.",
    "entries must be a list",
    "each glossary entry must have ja and en",
    "glossary entries are limited to 200 characters",
    "glossary changed on disk; reopen the glossary",
    "invalid entries JSON: %1",
    "could not save glossary: %1",
    "Glossary entries are limited to 200 characters.",
    "Invalid glossary entries.",
    "Close the active translation session before editing the glossary.",
    "Selection changed; reopen the glossary.",
)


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

    def test_dynamic_core_messages_exist_in_all_catalogs(self):
        en = _load("en")
        pt_br = _load("pt-BR")
        pt = _load("pt")
        for key in DYNAMIC_CORE_KEYS:
            self.assertIn(key, en, f"en missing dynamic key {key!r}")
            self.assertIn(key, pt_br, f"pt-BR missing dynamic key {key!r}")
            self.assertIn(key, pt, f"pt missing dynamic key {key!r}")
            self.assertTrue(en[key], f"empty en translation for {key!r}")
            self.assertTrue(pt_br[key], f"empty pt-BR translation for {key!r}")
        # Portuguese catalogues must actually translate the dynamic messages.
        self.assertEqual(en["No matching lines."], "No matching lines.")
        self.assertEqual(pt_br["No matching lines."], "Nenhuma linha corresponde.")
        self.assertEqual(pt["No matching lines."], "Nenhuma linha corresponde.")
        self.assertIn("configurações", pt_br["Could not save settings: %1"])
        self.assertNotIn(".:", pt_br["Could not save settings: %1"])

    def test_dynamic_message_errors_use_single_localized_format(self):
        backend = (GUI / "backend.cpp").read_text(encoding="utf-8")
        self.assertNotIn('tr("Could not save settings.") + (err.isEmpty()', backend)
        self.assertIn('tr("Could not save settings: %1")', backend)
        self.assertIn("localizedCoreMessage", backend)
        self.assertIn("No matching lines.", (GUI / "Main.qml").read_text(encoding="utf-8"))

    def test_dynamic_pattern_keys_are_catalogued(self):
        """Every pattern key in localizedCoreMessage() exists in catalogs."""
        backend = (GUI / "backend.cpp").read_text(encoding="utf-8")
        en = _load("en")
        pt_br = _load("pt-BR")
        block = backend.split("localizedCoreMessage", 1)[1]
        for key in DYNAMIC_CORE_KEYS:
            if key in block:
                self.assertIn(key, en)
                self.assertIn(key, pt_br)


if __name__ == "__main__":
    unittest.main()
