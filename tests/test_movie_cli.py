"""movie.py 单测：临时目录当项目根目录和 LLPlayer 的文件夹；ffmpeg、tasklist 都用假的替身。"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import movie  # noqa: E402
from test_movie_core import EN_SRT, TempDirTest, fake_ffmpeg  # noqa: E402

LL_CONFIG = ('{\r\n  "IsDarkTitlebar": true,\r\n  "Subs": {\r\n    "SubsAutoTextCopy": false,\r\n'
             '    "WordClickActionMethod": "Translation",\r\n    "WordCopyOnSelected": true\r\n  }\r\n}\r\n')
NOW = datetime(2026, 11, 12, 21, 30, 5)


def call(root, *argv, **kwargs):
    """运行一条命令：返回它的结果，并确认 stdout 上正好是这一行 JSON。"""
    buf = io.StringIO()
    with redirect_stdout(buf):
        out = movie.main(list(argv), root=root, **kwargs)
    lines = buf.getvalue().splitlines()
    assert len(lines) == 1 and json.loads(lines[0]) == out, buf.getvalue()
    return out


class SubsCommandTest(TempDirTest):
    def setUp(self):
        super().setUp()
        self.videos = os.path.join(self.root, "videos")
        for name in ("Blorp Show S01E01.mkv", "Blorp Show S01E02.mkv", "season.nfo"):
            self.write(os.path.join("videos", name), "")
        self.write("config.json", json.dumps({"movie": {"video_dirs": [self.videos]}}))

    def test_all_exports_every_video_then_skips_them(self):
        run = fake_ffmpeg()
        out = call(self.root, "subs", "--all", run=run)
        self.assertEqual(out, {"ok": True, "exported": ["Blorp Show S01E01.mkv", "Blorp Show S01E02.mkv"],
                               "skipped": [], "problems": [], "warn": [],
                               "zh_check": [{"file": "Blorp Show S01E01.mkv", "zh_cover": 1.0},
                                            {"file": "Blorp Show S01E02.mkv", "zh_cover": 1.0}]})
        self.assertTrue(os.path.isfile(os.path.join(self.root, "movie", "subs", "blorp-show", "S01E02.zh.srt")))
        again = call(self.root, "subs", "--all", run=run)
        self.assertEqual((again["exported"], again["skipped"]), ([], out["exported"]))
        self.assertEqual(len(run.calls), 2)

    def test_one_file(self):
        out = call(self.root, "subs", "Blorp Show S01E02.mkv", run=fake_ffmpeg())
        self.assertEqual(out["exported"], ["Blorp Show S01E02.mkv"])

    def test_problems_are_listed_per_file(self):
        out = call(self.root, "subs", "--all", run=fake_ffmpeg(zh=EN_SRT))
        self.assertFalse(out["ok"])
        self.assertEqual([p["file"] for p in out["problems"]], ["Blorp Show S01E01.mkv", "Blorp Show S01E02.mkv"])
        self.assertIn("movie.zh_stream", out["problems"][0]["msg"])
        missing = call(self.root, "subs", "Nope S01E09.mkv", run=fake_ffmpeg())
        self.assertIn("movie.video_dirs", missing["problems"][0]["msg"])

    def test_needs_video_dirs_and_one_argument(self):
        self.write("config.json", "{}")
        self.assertIn("video_dirs", call(self.root, "subs", "--all", run=fake_ffmpeg())["msg"])
        self.assertFalse(call(self.root, "subs")["ok"])
        self.assertFalse(call(self.root, "nope")["ok"])

    def test_all_with_no_videos(self):
        self.write("config.json", json.dumps({"movie": {"video_dirs": [os.path.join(self.root, "empty")]}}))
        self.assertIn("没有找到视频", call(self.root, "subs", "--all", run=fake_ffmpeg())["msg"])


class ConfigTextTest(unittest.TestCase):
    EXE = r"D:\zorp\movie\capture.cmd"

    def test_set_pdic_adds_one_line_and_changes_one_value(self):
        new = movie.set_pdic(LL_CONFIG, self.EXE)
        self.assertEqual(new, LL_CONFIG.replace(
            '    "WordClickActionMethod": "Translation",\r\n',
            '    "PDICPipeExecutablePath": "D:\\\\zorp\\\\movie\\\\capture.cmd",\r\n    "WordClickActionMethod": "PDIC",\r\n'))
        subs = json.loads(new)["Subs"]
        self.assertEqual((subs["WordClickActionMethod"], subs["PDICPipeExecutablePath"]), ("PDIC", self.EXE))

    def test_set_pdic_replaces_an_existing_path_or_null(self):
        once = movie.set_pdic(LL_CONFIG, r"C:\old\x.exe")
        twice = movie.set_pdic(once, self.EXE)
        self.assertEqual(twice.count("PDICPipeExecutablePath"), 1)
        self.assertEqual(json.loads(twice)["Subs"]["PDICPipeExecutablePath"], self.EXE)
        with_null = LL_CONFIG.replace('"WordCopyOnSelected": true', '"WordCopyOnSelected": true,\r\n    "PDICPipeExecutablePath": null')
        self.assertEqual(json.loads(movie.set_pdic(with_null, self.EXE))["Subs"]["PDICPipeExecutablePath"], self.EXE)

    def test_set_pdic_works_when_the_method_is_the_last_key(self):
        text = '{\n  "Subs": {\n    "WordClickActionMethod": "Clipboard"\n  }\n}\n'
        subs = json.loads(movie.set_pdic(text, self.EXE))["Subs"]
        self.assertEqual((subs["WordClickActionMethod"], subs["PDICPipeExecutablePath"]), ("PDIC", self.EXE))

    def test_set_method_only_touches_the_value(self):
        self.assertEqual(movie.set_method(LL_CONFIG.replace("Translation", "PDIC"), "Translation"), LL_CONFIG)
        with self.assertRaises(ValueError):
            movie.set_method('{"Subs": {}}', "PDIC")

    def test_capture_cmd(self):
        text = movie.capture_cmd(r"D:\zorp", r"D:\py\python.exe", r"D:\zorp\tools\movie_capture.py")
        self.assertEqual(text.split("\r\n"), [
            "@echo off",
            r'set "TUTOR_HOME=D:\zorp"',
            r'set "PATH=D:\py;D:\py\Library\bin;%PATH%"',
            r'"D:\py\python.exe" "D:\zorp\tools\movie_capture.py" 1>nul 2>nul',
            ""])


class LlplayerCommandTest(TempDirTest):
    def setUp(self):
        super().setUp()
        self.ll = os.path.join(self.root, "LLPlayer")
        self.cfg = self.write(os.path.join("LLPlayer", "LLPlayer.Config.json"), LL_CONFIG)
        self.write("config.json", json.dumps({"movie": {"llplayer_dir": self.ll}}))
        self.cmd = os.path.join(self.root, "movie", "capture.cmd")
        self.kw = {"running": lambda: False, "now": NOW, "python_exe": r"D:\py\python.exe"}

    def read(self, path):
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()

    def test_on_backs_up_writes_the_launcher_and_switches_to_pdic(self):
        out = call(self.root, "llplayer", "on", **self.kw)
        backup = self.cfg + ".bak-20261112-213005"
        self.assertEqual(out, {"ok": True, "mode": "PDIC", "backup": backup, "path": self.cmd})
        self.assertEqual(self.read(backup), LL_CONFIG)
        self.assertEqual(self.read(self.cfg), movie.set_pdic(LL_CONFIG, self.cmd))
        launcher = self.read(self.cmd)
        self.assertIn(f'set "TUTOR_HOME={self.root}"', launcher)
        self.assertIn(os.path.join(os.path.dirname(os.path.abspath(movie.__file__)), "movie_capture.py"), launcher)
        self.assertTrue(launcher.rstrip().endswith("1>nul 2>nul"))

    @unittest.skipUnless(os.name == "nt", "mbcs 是 Windows 上的系统 ANSI 编码")
    def test_launcher_is_written_in_the_ansi_code_page_even_in_utf8_mode(self):
        # cmd.exe 按系统的 ANSI 编码读 .cmd。会话里设了 PYTHONUTF8=1，这时 locale.getpreferredencoding 返回 utf-8：
        # 跟着它写的话，路径里有中文时 cmd.exe 会读错，采集程序起不来
        python_exe = "D:\\虚构\\python.exe"
        try:
            expected = python_exe.encode("mbcs")
        except UnicodeEncodeError:
            self.skipTest("这台电脑的 ANSI 编码写不了中文")
        with mock.patch("locale.getpreferredencoding", return_value="utf-8"):
            out = call(self.root, "llplayer", "on", **dict(self.kw, python_exe=python_exe))
        self.assertTrue(out["ok"])
        with open(self.cmd, "rb") as f:
            self.assertIn(expected, f.read())

    def test_status_before_and_after(self):
        before = call(self.root, "llplayer", "status", **{"running": lambda: True})
        self.assertEqual(before, {"ok": True, "mode": "Translation", "path": None, "path_exists": False,
                                  "ours": False, "running": True})
        call(self.root, "llplayer", "on", **self.kw)
        after = call(self.root, "llplayer", "status", **{"running": lambda: False})
        self.assertEqual(after, {"ok": True, "mode": "PDIC", "path": self.cmd, "path_exists": True,
                                 "ours": True, "running": False})

    def test_off_switches_back_and_keeps_the_path_line(self):
        call(self.root, "llplayer", "on", **self.kw)
        out = call(self.root, "llplayer", "off", running=lambda: False, now=datetime(2026, 11, 13, 8, 0, 0))
        self.assertEqual((out["ok"], out["mode"], out["path"]), (True, "Translation", self.cmd))
        self.assertTrue(out["backup"].endswith(".bak-20261113-080000"))
        subs = json.loads(self.read(self.cfg))["Subs"]
        self.assertEqual((subs["WordClickActionMethod"], subs["PDICPipeExecutablePath"]), ("Translation", self.cmd))

    def test_refuses_while_llplayer_is_running(self):
        out = call(self.root, "llplayer", "on", running=lambda: True, now=NOW)
        self.assertFalse(out["ok"])
        self.assertIn("先关掉", out["msg"])
        self.assertEqual(self.read(self.cfg), LL_CONFIG)
        self.assertEqual(os.listdir(self.ll), ["LLPlayer.Config.json"])
        self.assertFalse(os.path.exists(self.cmd))

    def test_bad_setups_change_nothing(self):
        self.write(os.path.join("LLPlayer", "LLPlayer.Config.json"), '{"Subs": {"Other": 1}}')
        out = call(self.root, "llplayer", "on", **self.kw)
        self.assertFalse(out["ok"])
        self.assertEqual(os.listdir(self.ll), ["LLPlayer.Config.json"])
        self.write(os.path.join("LLPlayer", "LLPlayer.Config.json"), "[]")
        self.assertIn("Subs", call(self.root, "llplayer", "status", running=lambda: False)["msg"])
        os.remove(self.cfg)
        self.assertIn("找不到", call(self.root, "llplayer", "status", running=lambda: False)["msg"])
        self.write("config.json", "{}")
        self.assertIn("llplayer_dir", call(self.root, "llplayer", "on", **self.kw)["msg"])
        self.assertFalse(call(self.root, "llplayer", "maybe", **self.kw)["ok"])

    def test_running_check_reads_tasklist_output(self):
        import types
        yes = lambda cmd, **kw: types.SimpleNamespace(stdout=b'"LLPlayer.exe","30592","Console","1","306,728 K"\r\n')
        no = lambda cmd, **kw: types.SimpleNamespace(stdout=b"INFO: No tasks are running which match the specified criteria.\r\n")

        def broken(cmd, **kw):
            raise FileNotFoundError("tasklist")

        self.assertTrue(movie.llplayer_running(run=yes))
        self.assertFalse(movie.llplayer_running(run=no))
        self.assertFalse(movie.llplayer_running(run=broken))


class SubsCheckTest(TempDirTest):
    """导字幕时每集的体检（movie_core.EpisodeSubs.cover）：比例照样报，低于 70% 提醒，不拦。"""

    def test_a_shifted_chinese_track_is_reported_but_still_exported(self):
        self.write(os.path.join("videos", "Blorp Show S01E01.mkv"), "")
        self.write("config.json", json.dumps({"movie": {"video_dirs": [os.path.join(self.root, "videos")]}}))
        late = "1\n00:00:05,000 --> 00:00:07,000\n我们刚把它搞砸了。\n"
        out = call(self.root, "subs", "--all", run=fake_ffmpeg(zh=late))
        self.assertEqual((out["ok"], out["exported"], out["zh_check"]),
                         (True, ["Blorp Show S01E01.mkv"], [{"file": "Blorp Show S01E01.mkv", "zh_cover": 0.0}]))
        self.assertIn("0%", out["warn"][0])


if __name__ == "__main__":
    unittest.main()
