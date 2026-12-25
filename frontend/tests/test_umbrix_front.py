import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import umbrix_front as u

class TestGates(unittest.TestCase):
    def test_mock_open_type(self):
        acts = u.validate_actions(u.mock_plan("open notepad, type hello")["actions"])
        self.assertEqual(acts[0], {"type": "open_app", "app": "notepad"})
        self.assertEqual(acts[-1]["text"], "hello")
    def test_allowlist_refusals(self):
        for bad in ([{"type": "open_app", "app": "cmd"}],
                    [{"type": "open_app", "app": "../../evil.exe"}],
                    [{"type": "key", "keys": "ctrl+alt+delete"}],
                    [{"type": "click", "x": -1, "y": 5}],
                    [{"type": "type", "text": "x" * 5000}],
                    [{"type": "shell", "cmd": "del"}],
                    [{"type": "wait", "seconds": 99}] * 1,
                    [{"type": "done"}] * 9):
            with self.assertRaises(ValueError):
                u.validate_actions(bad)
    def test_parse_plan_fenced(self):
        p = u.parse_plan('```json\n{"say":"hi","done":true,"actions":[]}\n```')
        self.assertTrue(p["done"])
    def test_destructive(self):
        self.assertTrue(u.is_destructive({"type": "key", "keys": "alt+f4"}))
        self.assertFalse(u.is_destructive({"type": "key", "keys": "enter"}))
    def test_config_never_saves_key(self):
        u.save_config({"provider": "groq", "api_key": "SECRET", "model": "m", "base": "b"})
        self.assertNotIn("SECRET", u.CONFIG_FILE.read_text())

if __name__ == "__main__":
    unittest.main()
