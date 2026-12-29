import subprocess
import tempfile
import unittest
from pathlib import Path

from music_downloader import build_ydl_opts, parse_urls, silence_trim_filter
from music_downloader.compress import compress_file
from music_downloader.cut import cut_video, parse_timestamp
from music_downloader.trim import trim_audio
from music_downloader.ui import cleanup_dirs, render_page, safe_file_path, safe_mp3_path


class TestMusicDownloader(unittest.TestCase):
    def test_parse_urls_filters_comments_blanks_invalid_and_dupes(self):
        raw = [
            "",
            "  # a comment",
            "https://www.youtube.com/watch?v=abc123",
            "https://www.youtube.com/watch?v=abc123",
            "http://youtu.be/xyz",
            "not-a-url",
            "file:///etc/passwd",
        ]
        valid, invalid = parse_urls(raw)
        self.assertEqual(
            valid,
            [
                "https://www.youtube.com/watch?v=abc123",
                "http://youtu.be/xyz",
            ],
        )
        self.assertEqual(invalid, ["not-a-url", "file:///etc/passwd"])

    def test_build_ydl_opts_includes_trim_and_sponsorblock_by_default(self):
        opts = build_ydl_opts(Path("my_music"))
        keys = [p["key"] for p in opts["postprocessors"]]
        self.assertIn("SponsorBlock", keys)
        self.assertIn("ModifyChapters", keys)
        self.assertIn("FFmpegExtractAudio", keys)
        self.assertIn("extractaudio", opts["postprocessor_args"])
        self.assertIn("areverse", opts["postprocessor_args"]["extractaudio"][1])

    def test_build_ydl_opts_can_disable_trimmers(self):
        opts = build_ydl_opts(Path("my_music"), trim_silence=False, trim_non_music=False)
        keys = [p["key"] for p in opts["postprocessors"]]
        self.assertNotIn("SponsorBlock", keys)
        self.assertNotIn("postprocessor_args", opts)

    def test_silence_trim_filter_clamps_threshold(self):
        self.assertIn("-60dB", silence_trim_filter(-999))
        self.assertIn("-15dB", silence_trim_filter(50))

    def test_ffmpeg_actually_trims_leading_and_trailing_silence(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.wav"
            dst = Path(tmp) / "out.mp3"
            # 1s silence + 1s 440Hz tone + 1s silence = 3.0s total
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=1",
                    "-f", "lavfi", "-i", "sine=f=440:r=44100:d=1",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=1",
                    "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[out]",
                    "-map", "[out]", str(src),
                ],
                check=True,
            )
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(src), "-af", silence_trim_filter(-40), str(dst),
                ],
                check=True,
            )
            out = subprocess.check_output(
                [
                    "ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1", str(dst),
                ],
                text=True,
            )
            duration = float(out.strip())
            # Should be ~1.0s-1.5s (original 3.0s minus ~2s of intro/outro dead air)
            self.assertGreater(duration, 0.8)
            self.assertLess(duration, 1.8)

    def test_safe_mp3_path_blocks_traversal_and_non_mp3(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mp3 = root / "song.mp3"
            txt = root / "secret.txt"
            mp3.write_bytes(b"fake")
            txt.write_bytes(b"secret")
            self.assertEqual(safe_mp3_path(root, "song.mp3"), mp3.resolve())
            self.assertIsNone(safe_mp3_path(root, "secret.txt"))
            self.assertIsNone(safe_file_path(root, "../../etc/passwd"))

    def test_compress_file_shrinks_audio_and_general_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "out"

            # 1. General file -> .xz
            doc = root / "notes.txt"
            doc.write_bytes(b"hello world music batch " * 5000)
            xz_out = compress_file(doc, out_dir)
            self.assertEqual(xz_out.suffix, ".xz")
            self.assertLess(xz_out.stat().st_size, doc.stat().st_size * 0.05)

            # 2. WAV audio -> .opus
            wav = root / "tone.wav"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "sine=f=440:r=44100:d=3",
                    str(wav),
                ],
                check=True,
            )
            opus_out = compress_file(wav, out_dir)
            self.assertEqual(opus_out.suffix, ".opus")
            self.assertLess(opus_out.stat().st_size, wav.stat().st_size * 0.25)

    def test_jinja_templates_inherit_sidebar_and_mark_active_page(self):
        for tpl, active, heading in [
            ("download.html", "download", "Batch Music Downloader"),
            ("trim.html", "trim", "Trim Music"),
            ("cut.html", "cut", "Video Cutter"),
            ("compress.html", "compress", "File Compressor"),
        ]:
            html = render_page(tpl, active).decode("utf-8")
            self.assertIn("Music Studio", html)
            self.assertIn(heading, html)
            self.assertIn("nav-link active", html)

    def test_parse_timestamp_formats_and_validation(self):
        self.assertEqual(parse_timestamp("12.5"), 12.5)
        self.assertEqual(parse_timestamp("01:30"), 90.0)
        self.assertEqual(parse_timestamp("01:02:03.5"), 3723.5)
        with self.assertRaises(ValueError):
            parse_timestamp("-5")
        with self.assertRaises(ValueError):
            parse_timestamp("")

    def test_cut_video_saves_clip_to_cut_videos_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "sample.mp4"
            cut_dir = root / "cut_videos"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=blue:s=160x120:d=5:r=25",
                    "-f", "lavfi", "-i", "sine=f=440:r=44100:d=5",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    str(src),
                ],
                check=True,
            )
            dest, orig_d, new_d = cut_video(src, cut_dir, start="00:01", end="00:03", fast_copy=False)
            self.assertEqual(dest.parent, cut_dir)
            self.assertTrue(dest.is_file())
            self.assertAlmostEqual(orig_d, 5.0, delta=0.3)
            self.assertAlmostEqual(new_d, 2.0, delta=0.4)

    def test_trim_audio_keeps_approx_2s_lead_in_before_opening(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "long_intro.wav"
            # 5s silence + 2s 440Hz tone + 2s silence = 9.0s total
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=5",
                    "-f", "lavfi", "-i", "sine=f=440:r=44100:d=2",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=2",
                    "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[out]",
                    "-map", "[out]", str(src),
                ],
                check=True,
            )
            dest, orig_d, new_d = trim_audio(src, root / "trimmed", lead_in_sec=2.0)
            self.assertTrue(dest.is_file())
            self.assertAlmostEqual(orig_d, 9.0, delta=0.2)
            # ~2.0s lead-in + 2.0s tone + ~0.3s trail = ~4.3s
            self.assertGreater(new_d, 3.5)
            self.assertLess(new_d, 5.2)

    def test_cleanup_dirs_deletes_only_target_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            uploads = root / "uploads"
            keep = root / "cut_videos"
            uploads.mkdir()
            keep.mkdir()
            (uploads / "a.mp4").write_bytes(b"0" * 1024)
            (uploads / "b.mp3").write_bytes(b"0" * 1024)
            (keep / "clip.mp4").write_bytes(b"0" * 1024)

            deleted, freed_mb = cleanup_dirs([uploads])
            self.assertEqual(deleted, 2)
            self.assertGreaterEqual(freed_mb, 0.0)
            self.assertEqual(list(uploads.iterdir()), [])
            self.assertTrue((keep / "clip.mp4").is_file())


if __name__ == "__main__":
    unittest.main()
