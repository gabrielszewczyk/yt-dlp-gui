import tempfile
import unittest
from pathlib import Path

from yt_dlp_gui.core.options import (
    DEFAULT_FILENAME_TEMPLATE,
    DownloadRequest,
    build_outtmpl,
    build_ydl_options,
)


class TestBuildYdlOptions(unittest.TestCase):
    def _req(self, td: str, **kwargs) -> DownloadRequest:
        base = dict(url="https://example.com", output_dir=td, mode="video", quality="Best")
        base.update(kwargs)
        return DownloadRequest(**base)

    # ---------------------------------------------------------------- video
    def test_build_video_best_options(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td))
            self.assertEqual(opts["format"], "bv*+ba/b")
            self.assertEqual(opts["merge_output_format"], "mp4")
            self.assertTrue(opts["noplaylist"])
            self.assertNotIn("postprocessors", opts)
            self.assertTrue(opts["outtmpl"]["default"].startswith(td))

    def test_build_video_720_options(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, quality="720p"))
            self.assertIn("height<=720", opts["format"])
            self.assertEqual(opts["merge_output_format"], "mp4")

    def test_build_video_1080_options(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, quality="1080p"))
            self.assertIn("height<=1080", opts["format"])

    def test_build_video_2160_options(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, quality="2160p"))
            self.assertIn("height<=2160", opts["format"])

    def test_video_codec_filter(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, video_codec="h264"))
            self.assertIn("[vcodec~='^(avc1|h264)']", opts["format"])
            # Always keeps a fallback to any best stream.
            self.assertTrue(opts["format"].endswith("/bv*+ba/b"))

    def test_video_codec_and_height_combined(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, quality="720p", video_codec="av1"))
            fmt = opts["format"]
            self.assertIn("[height<=720]", fmt)
            self.assertIn("[vcodec~='^av01']", fmt)
            self.assertLess(fmt.index("height<=720"), fmt.index("vcodec~="))

    def test_video_codec_auto_has_no_codec_filter(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, video_codec="auto"))
            self.assertNotIn("vcodec~=", opts["format"])

    def test_embed_metadata_video(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, embed_metadata=True))
            self.assertEqual(opts["postprocessors"][0]["key"], "FFmpegMetadata")

    def test_embed_metadata_audio_runs_after_extraction(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, mode="audio", embed_metadata=True))
            keys = [pp["key"] for pp in opts["postprocessors"]]
            self.assertEqual(keys, ["FFmpegExtractAudio", "FFmpegMetadata"])

    def test_audio_wav_container(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, mode="audio", container="wav"))
            self.assertEqual(opts["postprocessors"][0]["preferredcodec"], "wav")

    def test_video_container_mkv(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, container="mkv"))
            self.assertEqual(opts["merge_output_format"], "mkv")

    def test_video_container_auto_defaults_to_mp4(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, container="auto"))
            self.assertEqual(opts["merge_output_format"], "mp4")

    # ---------------------------------------------------------------- audio
    def test_build_audio_options_default(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, mode="audio", quality="Best"))
            self.assertEqual(opts["format"], "ba/b")
            self.assertNotIn("merge_output_format", opts)
            pp = opts["postprocessors"]
            self.assertEqual(pp[0]["key"], "FFmpegExtractAudio")
            self.assertEqual(pp[0]["preferredcodec"], "m4a")
            self.assertEqual(pp[0]["preferredquality"], "0")

    def test_audio_container_and_quality(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, mode="audio", container="mp3", audio_quality="192")
            )
            pp = opts["postprocessors"][0]
            self.assertEqual(pp["preferredcodec"], "mp3")
            self.assertEqual(pp["preferredquality"], "192")

    def test_audio_best_keeps_original_format(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, mode="audio", container="best", keep_original=True)
            )
            self.assertNotIn("postprocessors", opts)
            # Nothing is postprocessed, so there is nothing to keep the original of.
            self.assertNotIn("keepvideo", opts)

    def test_audio_keep_original(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, mode="audio", container="m4a", keep_original=True)
            )
            self.assertTrue(opts["keepvideo"])

    def test_audio_keep_original_not_set_for_video(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, mode="video", keep_original=True))
            self.assertNotIn("keepvideo", opts)

    # -------------------------------------------------------------- filenames
    def test_default_filename_template(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td))
            self.assertEqual(
                opts["outtmpl"]["default"],
                str(Path(td) / DEFAULT_FILENAME_TEMPLATE),
            )

    def test_custom_filename_template_with_ext(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, filename_template="%(uploader)s - %(title)s.%(ext)s")
            )
            self.assertEqual(
                opts["outtmpl"]["default"],
                str(Path(td) / "%(uploader)s - %(title)s.%(ext)s"),
            )

    def test_custom_filename_template_gets_ext_appended(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, filename_template="%(title)s"))
            self.assertEqual(opts["outtmpl"]["default"], str(Path(td) / "%(title)s.%(ext)s"))

    def test_build_outtmpl_empty_template_falls_back(self):
        req = DownloadRequest(
            url="https://example.com",
            output_dir="/tmp/out",
            mode="video",
            quality="Best",
            filename_template="   ",
        )
        self.assertEqual(build_outtmpl(req), str(Path("/tmp/out") / DEFAULT_FILENAME_TEMPLATE))

    def test_folder_filename_preset_creates_subfolder(self):
        from yt_dlp_gui.core.options import FILENAME_PRESETS

        template = FILENAME_PRESETS["Channel / Title [ID]"]
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, filename_template=template))
            out = Path(opts["outtmpl"]["default"])
            self.assertEqual(out.parent.name, "%(channel,uploader).100s")
            self.assertTrue(out.name.startswith("%(title).200s"))

    # ---------------------------------------------------------------- wiring
    def test_ffmpeg_location_passed(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, mode="audio", ffmpeg_location="/tmp/bin"))
            self.assertEqual(opts["ffmpeg_location"], "/tmp/bin")

    def test_progress_and_log_hooks_wired(self):
        with tempfile.TemporaryDirectory() as td:
            messages: list[str] = []
            opts = build_ydl_options(
                self._req(td),
                progress_hook=lambda d: None,
                log_hook=messages.append,
            )
            self.assertEqual(len(opts["progress_hooks"]), 1)
            logger = opts["logger"]
            logger.warning("w")
            logger.error("e")
            logger.debug("ignored")
            self.assertEqual(messages, ["Warning: w", "Error: e"])

    def test_file_hook_wired_as_post_hook(self):
        with tempfile.TemporaryDirectory() as td:
            saved: list[str] = []
            opts = build_ydl_options(self._req(td), file_hook=saved.append)
            opts["post_hooks"][0]("/tmp/file.mp4")
            self.assertEqual(saved, ["/tmp/file.mp4"])

    # -------------------------------------------------------------- playlists
    def test_playlist_disables_noplaylist(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, playlist=True))
            self.assertFalse(opts["noplaylist"])

    def test_playlist_items_range(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, playlist=True, playlist_items=" 1-10 "))
            self.assertEqual(opts["playlist_items"], "1-10")

    def test_playlist_items_ignored_without_playlist(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, playlist_items="1-10"))
            self.assertNotIn("playlist_items", opts)


if __name__ == "__main__":
    unittest.main()
