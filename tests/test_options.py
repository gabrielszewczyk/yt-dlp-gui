import tempfile
import unittest
from pathlib import Path

from yt_dlp_gui.core.options import DownloadRequest, build_ydl_options


class TestBuildYdlOptions(unittest.TestCase):
    def test_build_video_best_options(self):
        with tempfile.TemporaryDirectory() as td:
            req = DownloadRequest(url="https://example.com", output_dir=td, mode="video", quality="Best")
            opts = build_ydl_options(req)
            self.assertEqual(opts["format"], "bv*+ba/b")
            self.assertEqual(opts["merge_output_format"], "mp4")
            self.assertTrue(opts["noplaylist"])
            self.assertNotIn("postprocessors", opts)
            self.assertTrue(opts["outtmpl"]["default"].startswith(td))

    def test_build_video_720_options(self):
        with tempfile.TemporaryDirectory() as td:
            req = DownloadRequest(url="https://example.com", output_dir=td, mode="video", quality="720p")
            opts = build_ydl_options(req)
            self.assertIn("height<=720", opts["format"])
            self.assertEqual(opts["merge_output_format"], "mp4")

    def test_build_audio_options(self):
        with tempfile.TemporaryDirectory() as td:
            req = DownloadRequest(url="https://example.com", output_dir=td, mode="audio", quality="Best")
            opts = build_ydl_options(req)
            self.assertEqual(opts["format"], "ba/b")
            self.assertNotIn("merge_output_format", opts)
            pp = opts["postprocessors"]
            self.assertEqual(pp[0]["key"], "FFmpegExtractAudio")
            self.assertEqual(pp[0]["preferredcodec"], "m4a")

    def test_ffmpeg_location_passed(self):
        with tempfile.TemporaryDirectory() as td:
            req = DownloadRequest(
                url="https://example.com",
                output_dir=td,
                mode="audio",
                quality="Best",
                ffmpeg_location="/tmp/bin",
            )
            opts = build_ydl_options(req)
            self.assertEqual(opts["ffmpeg_location"], "/tmp/bin")


if __name__ == "__main__":
    unittest.main()
