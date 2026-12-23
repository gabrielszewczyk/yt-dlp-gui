import tempfile
import unittest
from pathlib import Path

from yt_dlp_gui.core.options import (
    DEFAULT_FILENAME_TEMPLATE,
    DownloadRequest,
    build_outtmpl,
    build_ydl_options,
    parse_rate_limit,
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

    def test_audio_aac_container(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, mode="audio", container="aac"))
            self.assertEqual(opts["postprocessors"][0]["preferredcodec"], "aac")

    def test_video_mov_container(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, container="mov"))
            self.assertEqual(opts["merge_output_format"], "mov")

    # ------------------------------------------------------- metadata/chapters
    def test_embed_chapters_only(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, embed_chapters=True))
            pp = opts["postprocessors"][0]
            self.assertEqual(pp["key"], "FFmpegMetadata")
            self.assertFalse(pp["add_metadata"])
            self.assertTrue(pp["add_chapters"])

    def test_split_chapters_postprocessor(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, split_chapters=True))
            keys = [pp["key"] for pp in opts["postprocessors"]]
            self.assertEqual(keys[-1], "FFmpegSplitChapters")

    def test_metadata_overrides_are_applied(self):
        from yt_dlp import YoutubeDL

        from yt_dlp_gui.core.downloader import MetadataOverridePP

        ydl = YoutubeDL({"quiet": True})
        pp = MetadataOverridePP(ydl, title="New title", artist="New artist", album="New album")
        _, info = pp.run({"title": "Old", "artist": "Old", "album": "Old"})
        self.assertEqual(info["title"], "New title")
        self.assertEqual(info["artist"], "New artist")
        self.assertEqual(info["album"], "New album")

    def test_metadata_overrides_empty_keep_values(self):
        from yt_dlp import YoutubeDL

        from yt_dlp_gui.core.downloader import MetadataOverridePP

        ydl = YoutubeDL({"quiet": True})
        pp = MetadataOverridePP(ydl, title="  ", artist="", album="")
        _, info = pp.run({"title": "Old", "artist": "Old", "album": "Old"})
        self.assertEqual(info, {"title": "Old", "artist": "Old", "album": "Old"})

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

    # ---------------------------------------------------------------- folders
    def test_folder_template_creates_subfolders(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, folder_template="%(uploader)s/%(upload_date>%Y)s")
            )
            out = Path(opts["outtmpl"]["default"])
            self.assertEqual(out.parent.parent.name, "%(uploader)s")
            self.assertEqual(out.parent.name, "%(upload_date>%Y)s")

    def test_absolute_folder_template_is_kept_relative(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, folder_template="/absolute"))
            out = Path(opts["outtmpl"]["default"])
            self.assertTrue(str(out).startswith(td))

    # -------------------------------------------------------------- subtitles
    def test_subtitle_options(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, write_subs=True, sub_langs="en, pl", sub_auto=False)
            )
            self.assertTrue(opts["writesubtitles"])
            self.assertFalse(opts["writeautomaticsub"])
            self.assertEqual(opts["subtitleslangs"], ["en", "pl"])

    def test_embed_subtitles_postprocessor(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, embed_subs=True, write_subs=False))
            self.assertTrue(opts["writesubtitles"])
            pp = opts["postprocessors"][0]
            self.assertEqual(pp["key"], "FFmpegEmbedSubtitle")
            self.assertFalse(pp["already_have_subtitle"])

    # ---------------------------------------------------------------- thumbnail
    def test_embed_thumbnail(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, embed_thumbnail=True))
            self.assertTrue(opts["writethumbnail"])
            self.assertEqual(opts["postprocessors"][0]["key"], "EmbedThumbnail")

    # -------------------------------------------------------------- sponsorblock
    def test_sponsorblock_remove(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, sponsorblock=True, sponsorblock_categories="sponsor, intro")
            )
            keys = [pp["key"] for pp in opts["postprocessors"]]
            self.assertEqual(keys, ["SponsorBlock", "ModifyChapters"])
            self.assertEqual(opts["postprocessors"][0]["categories"], {"sponsor", "intro"})
            self.assertEqual(
                opts["postprocessors"][1]["remove_sponsor_segments"], {"sponsor", "intro"}
            )

    def test_sponsorblock_mark(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, sponsorblock=True, sponsorblock_action="mark")
            )
            self.assertEqual(opts["postprocessors"][1]["remove_sponsor_segments"], set())

    # -------------------------------------------------------------------- network
    def test_cookies_from_browser(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, cookies_from_browser="chrome", cookies_profile="Default")
            )
            self.assertEqual(opts["cookiesfrombrowser"], ("chrome", "Default", None, None))

    def test_cookies_file_takes_precedence(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, cookies_from_browser="chrome", cookies_file="/tmp/cookies.txt")
            )
            self.assertEqual(opts["cookiefile"], "/tmp/cookies.txt")
            self.assertNotIn("cookiesfrombrowser", opts)

    def test_proxy_and_rate_limit(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, proxy="socks5://127.0.0.1:9050", rate_limit="2M")
            )
            self.assertEqual(opts["proxy"], "socks5://127.0.0.1:9050")
            self.assertEqual(opts["ratelimit"], 2 * 1024 * 1024)

    def test_parse_rate_limit(self):
        self.assertIsNone(parse_rate_limit(""))
        self.assertEqual(parse_rate_limit("500"), 500)
        self.assertEqual(parse_rate_limit("500K"), 500 * 1024)
        self.assertEqual(parse_rate_limit("2M"), 2 * 1024 * 1024)
        self.assertIsNone(parse_rate_limit("not-a-size"))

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
            opts = build_ydl_options(self._req(td, scope="playlist"))
            self.assertFalse(opts["noplaylist"])

    def test_playlist_items_range(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, scope="playlist", playlist_items=" 1-10 "))
            self.assertEqual(opts["playlist_items"], "1-10")

    def test_playlist_items_ignored_without_playlist(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, playlist_items="1-10"))
            self.assertNotIn("playlist_items", opts)

    # ----------------------------------------------------------------- channel
    def test_channel_scope_options(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, scope="channel"))
            self.assertFalse(opts["noplaylist"])
            self.assertTrue(opts["lazy_playlist"])
            self.assertEqual(opts["ignoreerrors"], "only_download")

    def test_channel_max_videos(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, scope="channel", channel_max_videos=5))
            self.assertEqual(opts["playlist_items"], "1:5")

    def test_channel_max_videos_overrides_items(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, scope="channel", channel_max_videos=3, playlist_items="5-10")
            )
            self.assertEqual(opts["playlist_items"], "1:3")

    def test_lazy_playlist_can_be_disabled(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, scope="playlist", lazy_playlist=False))
            self.assertNotIn("lazy_playlist", opts)

    def test_channel_date_range(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, scope="channel", channel_date_from="2024-01-01", channel_date_to="2024-12-31")
            )
            daterange = opts["daterange"]
            self.assertEqual(str(daterange.start), "2024-01-01")
            self.assertEqual(str(daterange.end), "2024-12-31")

    def test_date_range_ignored_outside_channel_scope(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, scope="playlist", channel_date_from="2024-01-01")
            )
            self.assertNotIn("daterange", opts)

    def test_download_archive(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(
                self._req(td, download_archive=True, download_archive_path="/tmp/archive.txt")
            )
            self.assertEqual(opts["download_archive"], "/tmp/archive.txt")

    def test_download_archive_without_path_is_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            opts = build_ydl_options(self._req(td, download_archive=True))
            self.assertNotIn("download_archive", opts)

    def test_normalize_date_filter(self):
        from yt_dlp_gui.core.options import normalize_date_filter

        self.assertEqual(normalize_date_filter("2024-01-31"), "20240131")
        self.assertEqual(normalize_date_filter("2024/01/31"), "20240131")
        self.assertEqual(normalize_date_filter("20240131"), "20240131")
        self.assertEqual(normalize_date_filter(""), "")
        self.assertEqual(normalize_date_filter("2024-1"), "")


if __name__ == "__main__":
    unittest.main()
