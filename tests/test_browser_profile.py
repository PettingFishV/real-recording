import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/real-recording/skills/real-recording/scripts"))


@unittest.skipUnless(all(importlib.util.find_spec(m) for m in ("Xlib", "cv2", "numpy")), "needs recorder image")
class ProfileTest(unittest.TestCase):
    def test_flow_profile(self):
        import cv2
        import record_x11 as x

        for bookmarks in (None, [], [("Stock", "http://localhost:8000/test")]):
            flow = SimpleNamespace(URL="http://localhost")
            if bookmarks is not None:
                flow.BOOKMARKS, flow.TZ = bookmarks, "Pacific/Auckland"
            screen = mock.Mock(env={"DISPLAY": ":42"})
            with tempfile.TemporaryDirectory() as home, mock.patch.object(x.tempfile, "mkdtemp", return_value=home), \
                    mock.patch.object(x, "wait_for"), mock.patch.object(x.App, "_run") as run:
                app = x.App(screen, flow)
                self.assertEqual(run.call_args.kwargs["env"].get("TZ"), getattr(flow, "TZ", None))
                self.assertNotIn("TZ", screen.env)
                profile = Path(app.profile) / "Default"
                prefs = json.loads((profile / "Preferences").read_text())
                self.assertEqual(prefs["bookmark_bar"]["show_on_all_tabs"], bookmarks != [])
                self.assertEqual(prefs["extensions"]["pinned_extensions"], [])
                self.assertNotIn("profile", prefs)
                items = json.loads((profile / "Bookmarks").read_text())["roots"]["bookmark_bar"]["children"]
                if bookmarks is None:
                    self.assertEqual([i["name"] for i in items], ["Calendar", "Drive", "GitHub", "Docs"])
                else:
                    self.assertEqual([(i["name"], i["url"]) for i in items], bookmarks)
                pad = Path(home) / "Notes"
                manifest = json.loads((pad / "manifest.json").read_text())
                self.assertEqual(manifest["icons"], manifest["action"]["default_icon"])
                for size in (16, 32, 48, 128):
                    icon = cv2.imread(str(pad / manifest["icons"][str(size)]))
                    self.assertEqual(icon.shape[:2], (size, size))
                    self.assertGreater(icon[:, :, 2].std(), 20)

    def test_panel_toggle(self):
        import record_x11 as x

        for panel, expect_panel in ((None, True), (True, True), (False, False)):
            flow = SimpleNamespace(URL="http://localhost")
            if panel is not None:
                flow.PANEL = panel
            screen = mock.Mock(w=1920, h=1080, env={"DISPLAY": ":42"})
            with tempfile.TemporaryDirectory() as home, mock.patch.object(x.tempfile, "mkdtemp", return_value=home), \
                    mock.patch.object(x, "wait_for", side_effect=[None, "9222", mock.Mock()]), \
                    mock.patch.object(x, "maximise", return_value="Superset"), \
                    mock.patch.object(x.shutil, "which", side_effect=lambda name: "/usr/bin/" + name if name in ("chromium", "tint2") else None), \
                    mock.patch.object(x.App, "_run") as run, \
                    mock.patch.object(x.X11Ui, "calibrate"), mock.patch.object(x.X11Ui, "start_pointer"):
                pw = mock.Mock()
                pw.chromium.connect_over_cdp.return_value.contexts = [mock.Mock(pages=[mock.Mock()])]
                app = x.App(screen, flow, playwright=pw)
                run.reset_mock()
                app.open(mock.Mock(d=mock.Mock()), Path(home))
                cmds = [c.args[0] for c in run.call_args_list]
                self.assertEqual("tint2" in cmds, expect_panel)


class ProfilePrefsTest(unittest.TestCase):
    def test_browser_profile_unpinned_and_default_avatar(self):
        fake_cv2 = SimpleNamespace(imencode=lambda ext, img: (True, SimpleNamespace(tobytes=lambda: b"PNG")))
        stubs = {}
        if "Xlib" not in sys.modules and not importlib.util.find_spec("Xlib"):
            for name in ("Xlib", "Xlib.ext", "Xlib.protocol"):
                stubs[name] = mock.MagicMock()
        if "cv2" not in sys.modules and not importlib.util.find_spec("cv2"):
            stubs["cv2"] = fake_cv2
        if "numpy" not in sys.modules and not importlib.util.find_spec("numpy"):
            stubs["numpy"] = mock.MagicMock()
        with mock.patch.dict(sys.modules, stubs):
            had_mod = "record_x11" in sys.modules
            prev_mod = sys.modules.pop("record_x11", None)
            try:
                import record_x11 as x
                with tempfile.TemporaryDirectory() as home:
                    pad = x.browser_profile(home, SimpleNamespace(BOOKMARKS=[("Docs", "http://localhost:8000/docs")]))
                    prefs = json.loads((Path(home) / "Default" / "Preferences").read_text())
                    self.assertEqual(prefs["bookmark_bar"]["show_on_all_tabs"], True)
                    self.assertEqual(prefs["extensions"]["pinned_extensions"], [])
                    self.assertNotIn("avatar_index", prefs.get("profile", {}))
                    self.assertTrue((pad / "manifest.json").exists())
                    items = json.loads((Path(home) / "Default" / "Bookmarks").read_text())["roots"]["bookmark_bar"]["children"]
                    self.assertEqual([(i["name"], i["url"]) for i in items], [("Docs", "http://localhost:8000/docs")])
            finally:
                if stubs:
                    if had_mod:
                        sys.modules["record_x11"] = prev_mod
                    else:
                        sys.modules.pop("record_x11", None)
