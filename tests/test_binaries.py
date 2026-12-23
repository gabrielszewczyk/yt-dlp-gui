import os
import platform
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from yt_dlp_gui.core import binaries


class TestFindFfmpeg(unittest.TestCase):
    def test_prefers_managed_install(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td)
            ffmpeg = bin_dir / binaries._exe("ffmpeg")
            ffmpeg.write_text("#!/bin/sh\nexit 0\n")
            ffmpeg.chmod(0o755)
            ffprobe = bin_dir / binaries._exe("ffprobe")
            ffprobe.write_text("#!/bin/sh\nexit 0\n")
            ffprobe.chmod(0o755)

            with mock.patch.object(binaries, "managed_bin_dir", return_value=bin_dir), \
                    mock.patch.object(binaries, "_which", return_value="/usr/local/bin/ffmpeg"):
                status = binaries.find_ffmpeg()

            self.assertEqual(status.source, "managed")
            self.assertEqual(status.ffmpeg_path, str(ffmpeg))
            self.assertEqual(status.ffprobe_path, str(ffprobe))

    def test_falls_back_to_system_path(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td)

            def fake_which(name: str):
                return {"ffmpeg": "/usr/local/bin/ffmpeg", "ffprobe": "/usr/local/bin/ffprobe"}.get(name)

            with mock.patch.object(binaries, "managed_bin_dir", return_value=bin_dir), \
                    mock.patch.object(binaries, "_which", side_effect=fake_which):
                status = binaries.find_ffmpeg()

            self.assertEqual(status.source, "system")
            self.assertEqual(status.ffmpeg_path, "/usr/local/bin/ffmpeg")
            self.assertEqual(status.ffprobe_path, "/usr/local/bin/ffprobe")

    def test_missing(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(binaries, "managed_bin_dir", return_value=Path(td)), \
                    mock.patch.object(binaries, "_which", return_value=None):
                status = binaries.find_ffmpeg()

            self.assertEqual(status.source, "missing")
            self.assertIsNone(status.ffmpeg_path)

    def test_non_executable_managed_binary_is_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td)
            (bin_dir / "ffmpeg").write_text("not executable")
            with mock.patch.object(binaries, "managed_bin_dir", return_value=bin_dir), \
                    mock.patch.object(binaries, "_which", return_value=None):
                status = binaries.find_ffmpeg()
            self.assertEqual(status.source, "missing")


class TestVerifyFfmpeg(unittest.TestCase):
    @unittest.skipIf(platform.system() == "Windows", "uses a POSIX shell script")
    def test_verify_ok(self):
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "ffmpeg"
            script.write_text("#!/bin/sh\necho 'ffmpeg version 9.9-test'\nexit 0\n")
            script.chmod(0o755)
            ok, msg = binaries.verify_ffmpeg(str(script))
            self.assertTrue(ok)
            self.assertIn("9.9-test", msg)

    def test_verify_failure(self):
        ok, msg = binaries.verify_ffmpeg("/nonexistent/ffmpeg")
        self.assertFalse(ok)
        self.assertTrue(msg)

    @unittest.skipIf(platform.system() == "Windows", "uses a POSIX shell script")
    def test_verify_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "ffmpeg"
            script.write_text("#!/bin/sh\necho 'boom' >&2\nexit 2\n")
            script.chmod(0o755)
            ok, msg = binaries.verify_ffmpeg(str(script))
            self.assertFalse(ok)
            self.assertIn("boom", msg)


class TestHelpers(unittest.TestCase):
    def test_find_binary_in_tree_prefers_shortest_path(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            nested = root / "deep" / "nested"
            nested.mkdir(parents=True)
            deep_bin = nested / "ffmpeg"
            deep_bin.write_text("x")
            shallow_bin = root / "ffmpeg"
            shallow_bin.write_text("x")

            found = binaries._find_binary_in_tree(root, "ffmpeg")
            self.assertEqual(found, shallow_bin)

    def test_find_binary_in_tree_missing(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(binaries._find_binary_in_tree(Path(td), "ffmpeg"))

    def test_ffmpeg_required_for_request(self):
        self.assertTrue(binaries.ffmpeg_required_for_request("audio"))
        self.assertFalse(binaries.ffmpeg_required_for_request("video"))
        self.assertTrue(binaries.ffmpeg_required_for_request("video", embed_metadata=True))
        self.assertFalse(binaries.ffmpeg_required_for_request("video", embed_metadata=False))
        self.assertTrue(binaries.ffmpeg_required_for_request("video", embed_thumbnail=True))
        self.assertTrue(binaries.ffmpeg_required_for_request("video", embed_subs=True))
        self.assertTrue(
            binaries.ffmpeg_required_for_request("video", sponsorblock=True, sponsorblock_action="remove")
        )
        self.assertFalse(
            binaries.ffmpeg_required_for_request("video", sponsorblock=True, sponsorblock_action="mark")
        )
        self.assertTrue(binaries.ffmpeg_required_for_request("video", embed_chapters=True))
        self.assertTrue(binaries.ffmpeg_required_for_request("video", split_chapters=True))

    def test_app_support_dir_is_absolute(self):
        self.assertTrue(binaries.app_support_dir().is_absolute())


class TestPlatformHelpers(unittest.TestCase):
    def test_exe_suffix(self):
        with mock.patch.object(binaries.platform, "system", return_value="Windows"):
            self.assertEqual(binaries._exe("ffmpeg"), "ffmpeg.exe")
        with mock.patch.object(binaries.platform, "system", return_value="Darwin"):
            self.assertEqual(binaries._exe("ffmpeg"), "ffmpeg")

    def test_windows_app_support_dir_uses_localappdata(self):
        with mock.patch.object(binaries.platform, "system", return_value="Windows"), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": r"C:\Users\tester\AppData\Local"}):
            self.assertEqual(
                binaries.app_support_dir(),
                Path(r"C:\Users\tester\AppData\Local") / "yt-dlp-gui",
            )

    def test_windows_download_url(self):
        with mock.patch.object(binaries.platform, "system", return_value="Windows"), \
                mock.patch.object(binaries.platform, "machine", return_value="AMD64"):
            urls = binaries._ffmpeg_download_urls()
            self.assertEqual(len(urls), 1)
            self.assertTrue(urls[0].endswith("ffmpeg-master-latest-win64-gpl.zip"))

    def test_windows_managed_binary_detection(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td)
            exe = bin_dir / "ffmpeg.exe"
            exe.write_text("x")
            exe.chmod(0o755)
            with mock.patch.object(binaries.platform, "system", return_value="Windows"), \
                    mock.patch.object(binaries, "managed_bin_dir", return_value=bin_dir), \
                    mock.patch.object(binaries, "_which", return_value=None):
                status = binaries.find_ffmpeg()
            self.assertEqual(status.source, "managed")
            self.assertEqual(status.ffmpeg_path, str(exe))


if __name__ == "__main__":
    unittest.main()
