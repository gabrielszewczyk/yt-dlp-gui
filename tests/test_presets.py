import tempfile
import unittest
from pathlib import Path

from yt_dlp_gui.core.presets import BUILTIN_PRESETS, PresetStore


class TestPresetStore(unittest.TestCase):
    def test_builtin_presets_available(self):
        with tempfile.TemporaryDirectory() as td:
            store = PresetStore(path=Path(td) / "presets.json")
            for name in BUILTIN_PRESETS:
                self.assertIn(name, store.names())
                self.assertTrue(store.is_builtin(name))

    def test_save_and_delete_user_preset(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "presets.json"
            store = PresetStore(path=path)
            store.save_preset("My preset", {"mode": "audio", "audio_container": "flac"})
            self.assertEqual(store.get("My preset"), {"mode": "audio", "audio_container": "flac"})
            self.assertFalse(store.is_builtin("My preset"))

            reloaded = PresetStore(path=path)
            self.assertEqual(reloaded.get("My preset"), {"mode": "audio", "audio_container": "flac"})

            self.assertTrue(reloaded.delete("My preset"))
            self.assertFalse(reloaded.delete("My preset"))
            self.assertIsNone(PresetStore(path=path).get("My preset"))

    def test_builtin_cannot_be_deleted(self):
        with tempfile.TemporaryDirectory() as td:
            store = PresetStore(path=Path(td) / "presets.json")
            name = next(iter(BUILTIN_PRESETS))
            self.assertFalse(store.delete(name))

    def test_empty_name_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            store = PresetStore(path=Path(td) / "presets.json")
            with self.assertRaises(ValueError):
                store.save_preset("   ", {})

    def test_malformed_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "presets.json"
            path.write_text("[]", encoding="utf-8")
            self.assertEqual(PresetStore(path=path).user_presets, {})


if __name__ == "__main__":
    unittest.main()
