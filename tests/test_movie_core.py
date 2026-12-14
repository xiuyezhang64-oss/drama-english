"""movie_core 单测：台词、剧名、词典内容都是虚构的。不开窗口、不联网、不调用真的 ffmpeg。"""
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import movie_core as core  # noqa: E402
from test_dict_ipa import block, page, section, us  # noqa: E402
from test_dict_sense import PV_PAGE  # noqa: E402


def frame(text):
    body = text.encode("utf-8")
    return struct.pack("<i", len(body)) + body


def entry(hw, pos, ipa, zhs):
    """一个虚构的剑桥词条页：一个词性块，带美式读音和几条只有中文的义项。"""
    body = "".join('<div class="def-block ddef_block"><div class="ddef_h"><div class="def ddef_d db">'
                   f'meaning {i} <span class="trans dtrans zh">{zh}</span></div></div></div>'
                   for i, zh in enumerate(zhs))
    return page(section("cald4", block(hw, [pos], us(ipa) if ipa else "", body=body)))


def fake_dictionary(pages):
    return types.SimpleNamespace(pages=lambda w: pages.get(w, []))


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="movie-test-")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, rel, text, encoding="utf-8"):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding=encoding, newline="") as f:
            f.write(text)
        return path


class FrameTest(unittest.TestCase):
    def test_reads_frames_in_order_then_none_at_eof(self):
        stream = io.BytesIO(frame('"one"') + frame('"two, 二"'))
        self.assertEqual(core.read_frame(stream), '"one"')
        self.assertEqual(core.read_frame(stream), '"two, 二"')
        self.assertIsNone(core.read_frame(stream))

    def test_truncated_header_or_body_raises(self):
        with self.assertRaises(ValueError):
            core.read_frame(io.BytesIO(b"\x05\x00"))
        with self.assertRaises(ValueError):
            core.read_frame(io.BytesIO(struct.pack("<i", 10) + b"abc"))

    def test_negative_or_huge_length_raises(self):
        for n in (-1, core.MAX_FRAME + 1):
            with self.assertRaises(ValueError):
                core.read_frame(io.BytesIO(struct.pack("<i", n) + b"x"))

    def test_invalid_utf8_is_replaced_not_raised(self):
        self.assertEqual(core.read_frame(io.BytesIO(struct.pack("<i", 3) + b"a\xffb")), "a�b")


class MessageTest(unittest.TestCase):
    def test_click_keeps_quotes_commas_and_newlines_of_the_cue(self):
        text = '"p:Dictionary,PopupSearch3,12,The quick "brown" fox, he said.\nOkay."'
        self.assertEqual(core.parse_message(text), ("click", 12, 'The quick "brown" fox, he said.\nOkay.'))

    def test_other_messages(self):
        self.assertEqual(core.parse_message('"p:Dictionary,SetUrl,LLPlayer"'), ("other", "p:Dictionary,SetUrl,LLPlayer"))
        self.assertEqual(core.parse_message('"p:Dictionary,PopupSearch3,x,abc"')[0], "other")
        self.assertEqual(core.parse_message('"p:Dictionary,PopupSearch3,7"')[0], "other")
        self.assertEqual(core.parse_message("")[0], "other")


class ClickedWordTest(unittest.TestCase):
    def test_single_line(self):
        self.assertEqual(core.clicked_word("We just zorped the whole thing.", 9), ("zorped", None))
        self.assertEqual(core.clicked_word("We just zorped the whole thing.", 1), ("We", None))

    def test_punctuation_ends_a_word_but_apostrophe_and_hyphen_do_not(self):
        self.assertEqual(core.clicked_word('He said "blorp," twice.', 10), ("blorp", None))
        self.assertEqual(core.clicked_word("Don't blorp my mother-in-law.", 1), ("Don't", None))
        self.assertEqual(core.clicked_word("Don't blorp my mother-in-law.", 16), ("mother-in-law", None))

    def test_second_line_counted_without_the_line_break(self):
        # 屏幕字幕控件：位置不算换行符。第一行没有句末标点时，第二行的第一个词前面紧挨着上一行的字母
        self.assertEqual(core.clicked_word("Hello there.\nHow are you?", 13), ("How", None))
        self.assertEqual(core.clicked_word("I really\nlike zorps", 9), ("like", None))
        self.assertEqual(core.clicked_word("I really\r\nlike zorps", 14), ("zorps", None))

    def test_second_line_counted_with_the_line_break(self):
        # 侧边栏控件：位置算上换行符
        self.assertEqual(core.clicked_word("Hello there.\nHow are you?", 14), ("How", None))
        self.assertEqual(core.clicked_word("I really\r\nlike zorps", 11), ("like", None))

    def test_both_ways_land_on_a_word_start(self):
        # "I am\r\na b"：不算换行，第 7 个是 b；算上换行，第 7 个是 a。两个都记
        self.assertEqual(core.clicked_word("I am\r\na b", 7), ("b", "a"))

    def test_position_inside_a_word_falls_back_to_that_word(self):
        self.assertEqual(core.clicked_word("We just zorped it.", 11), ("zorped", None))

    def test_out_of_range_or_on_a_separator(self):
        self.assertEqual(core.clicked_word("Zorp it.", 99), (None, None))
        self.assertEqual(core.clicked_word("Zorp it.", 0), (None, None))
        self.assertEqual(core.clicked_word("Zorp it.", 5), (None, None))
        self.assertEqual(core.clicked_word("", 1), (None, None))

    def test_position_counts_utf16_units(self):
        # C# 的下标按 UTF-16 码元：表情符号占两个
        self.assertEqual(core.clicked_word("\U0001F600 blorp now", 4), ("blorp", None))

    def test_tags_glued_to_a_word_are_dropped(self):
        # 有的字幕轨把斜体直接写成 <i>…</i>，LLPlayer 原样显示，位置也把它们算进去。< 和 > 不是标点、不断词，
        # 所以它眼里的"词"是 "<i>Zorp"、"it<"（后面的 /i> 被 / 断开了）。试用时撞上
        cue = "<i>Zorp it</i> now. <i>-[BLORP]</i>"
        self.assertEqual(core.clicked_word(cue, 1), ("Zorp", None))
        self.assertEqual(core.clicked_word(cue, 9), ("it", None))
        self.assertEqual(core.clicked_word(cue, 16), ("now", None))
        self.assertEqual(core.clicked_word(cue, 26), ("BLORP", None))
        self.assertEqual(core.clicked_word("We</i>zorp it", 5), ("zorp", None))          # "i>zorp"

    def test_a_click_on_what_is_left_of_a_tag_is_not_a_word(self):
        cue = "<i>Zorp it</i> now. <i>-[BLORP]</i>"
        self.assertEqual(core.clicked_word(cue, 13), (None, None))      # "i>"
        self.assertEqual(core.clicked_word(cue, 32), (None, None))      # "<"
        self.assertEqual(core.clicked_word("<i> Zorp", 1), (None, None))


class EpisodeTest(unittest.TestCase):
    def test_file_from_title(self):
        self.assertEqual(core.file_from_title("Blorp Show S01E02 - pilot.mkv - LLPlayer"), "Blorp Show S01E02 - pilot.mkv")
        for title in ("LLPlayer", " - LLPlayer", "", None, "Blorp Show S01E02.mkv"):
            self.assertIsNone(core.file_from_title(title))

    def test_episode_from_file(self):
        self.assertEqual(core.episode_from_file("Blorp Show S01E02 - 第 2 集 - 1080p.mkv"), ("Blorp Show", "S01E02"))
        self.assertEqual(core.episode_from_file("blorp.show.s1e3.720p.mp4"), ("blorp.show", "S01E03"))
        self.assertEqual(core.episode_from_file("S02E10.mkv"), ("S02E10", "S02E10"))

    def test_file_without_an_episode_number(self):
        self.assertEqual(core.episode_from_file("Some Zorp Movie 2019.mkv"), ("Some Zorp Movie 2019", None))
        self.assertEqual(core.episode_from_file("Zorp.Movie.2019"), ("Zorp.Movie.2019", None))

    def test_show_slug(self):
        self.assertEqual(core.show_slug("Blorp Show"), "blorp-show")
        slug = core.show_slug("虚构的剧")
        self.assertRegex(slug, r"^show-[0-9a-f]{8}$")
        self.assertEqual(slug, core.show_slug("虚构的剧"))


class RecordTest(unittest.TestCase):
    TS = "2026-11-12T11:00:08+08:00"

    def test_record_fields(self):
        rec = core.click_record(self.TS, "Blorp Show S01E02 - pilot.mkv", 9, "We just zorped the whole thing.")
        self.assertEqual({k: rec[k] for k in ("v", "ts", "file", "show", "ep", "word", "alt", "offset", "cue")},
                         {"v": 1, "ts": self.TS, "file": "Blorp Show S01E02 - pilot.mkv", "show": "Blorp Show",
                          "ep": "S01E02", "word": "zorped", "alt": None, "offset": 9,
                          "cue": "We just zorped the whole thing."})
        self.assertRegex(rec["id"], r"^[0-9a-f]{12}$")

    def test_id_is_stable_and_depends_on_time(self):
        a = core.click_record(self.TS, "x.mkv", 1, "Zorp it.")
        b = core.click_record(self.TS, "x.mkv", 1, "Zorp it.")
        c = core.click_record("2026-11-12T11:00:09+08:00", "x.mkv", 1, "Zorp it.")
        self.assertEqual(a["id"], b["id"])
        self.assertNotEqual(a["id"], c["id"])

    def test_unknown_file_still_makes_a_record(self):
        rec = core.click_record(self.TS, None, 1, "Zorp it.")
        self.assertEqual((rec["file"], rec["show"], rec["ep"], rec["word"]), (None, None, None, "Zorp"))

    def test_record_keeps_the_cue_as_sent_and_a_clean_word(self):
        rec = core.click_record(self.TS, "x.mkv", 1, "<i>Zorp it.</i>")
        self.assertEqual((rec["word"], rec["cue"]), ("Zorp", "<i>Zorp it.</i>"))


@unittest.skipUnless(os.name == "nt", "文件锁用的是 msvcrt")
class AppendTest(TempDirTest):
    def test_creates_the_folder_and_appends_whole_lines(self):
        path = os.path.join(self.root, "movie", "clicks.jsonl")
        core.append_line(path, '{"a": 1}')
        core.append_line(path, '{"b": "二"}\n')
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"a": 1}\n{"b": "二"}\n')
        self.assertTrue(os.path.isfile(os.path.join(self.root, "movie", "clicks.lock")))

    def test_two_writers_do_not_lose_lines(self):
        path = os.path.join(self.root, "movie", "clicks.jsonl")

        def writer(name):
            for i in range(100):
                core.append_line(path, json.dumps({"w": name, "i": i}))

        threads = [threading.Thread(target=writer, args=(n,)) for n in ("a", "b")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f]
        self.assertEqual(len(rows), 200)
        self.assertEqual(sorted(r["i"] for r in rows if r["w"] == "a"), list(range(100)))

    def test_times_out_when_the_lock_is_held(self):
        import msvcrt
        path = os.path.join(self.root, "movie", "clicks.jsonl")
        core.append_line(path, "first")
        with open(os.path.join(self.root, "movie", "clicks.lock"), "a+b") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                with self.assertRaises(TimeoutError):
                    core.append_line(path, "second", timeout=0.2)
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "first\n")


class ConfigTest(TempDirTest):
    def test_movie_section(self):
        self.write("config.json", json.dumps({"voice": True, "movie": {"new_per_day": 5}}))
        self.assertEqual(core.load_config(self.root), {"new_per_day": 5})

    def test_missing_or_broken_config_is_empty(self):
        self.assertEqual(core.load_config(self.root), {})
        self.write("config.json", "{not json")
        self.assertEqual(core.load_config(self.root), {})
        self.write("config.json", json.dumps({"movie": "oops"}))
        self.assertEqual(core.load_config(self.root), {})


SRT = ("1\r\n00:00:01,000 --> 00:00:03,500\r\n<font face=\"Arial\">{\\an8}We just <i>zorped</i> it.</font>\r\n\r\n"
       "2\r\n00:00:04,000 --> 00:00:06,000\r\nHello there.\r\nHow are you?\r\n\r\n"
       "3\r\n00:01:00,250 --> 00:01:02,000\r\n<i></i>\r\n\r\n"
       "4\r\n01:00:00,000 --> 01:00:01,500\r\nZorp it.\r\n")


class SrtTest(TempDirTest):
    def test_parse_strips_tags_keeps_line_breaks_and_skips_empty_cues(self):
        self.assertEqual(core.parse_srt(SRT), [
            {"start": 1.0, "end": 3.5, "text": "We just zorped it."},
            {"start": 4.0, "end": 6.0, "text": "Hello there.\nHow are you?"},
            {"start": 3600.0, "end": 3601.5, "text": "Zorp it."}])

    def test_read_srt_tolerates_a_bom(self):
        path = self.write("a.srt", "﻿" + SRT)
        self.assertEqual(len(core.read_srt(path)), 3)

    def test_find_cue_ignores_whitespace_differences(self):
        cues = core.parse_srt(SRT)
        self.assertEqual(core.find_cue(cues, "Hello there. How  are you?"), (1, False))
        self.assertEqual(core.find_cue(cues, "Nothing like this."), (None, False))
        self.assertEqual(core.find_cue(cues, "  "), (None, False))

    def test_find_cue_ignores_tags_in_the_clicked_text(self):
        # LLPlayer 发来的字幕带着轨里原样写的 <i>…</i>，导出的字幕条里标记已经去掉了。试用时
        # 10 次点词有 5 次因此没对上；整季 10344 条英文字幕里 1813 条带 <i>
        cues = core.parse_srt(SRT)
        self.assertEqual(core.find_cue(cues, "We just <i>zorped</i> it."), (0, False))
        self.assertEqual(core.find_cue(cues, "<I>Hello there.</I> How are you?"), (1, False))
        self.assertEqual(core.find_cue(cues, "<i></i>"), (None, False))

    def test_find_cue_with_repeated_text_prefers_the_next_one_after_near(self):
        cues = [{"start": i, "end": i + 1, "text": t} for i, t in enumerate(["Okay.", "Zorp.", "Okay.", "Blorp.", "Okay."])]
        self.assertEqual(core.find_cue(cues, "Okay."), (0, True))
        self.assertEqual(core.find_cue(cues, "Okay.", near=1), (2, True))
        self.assertEqual(core.find_cue(cues, "Okay.", near=4), (4, True))
        self.assertEqual(core.find_cue(cues, "Okay.", near=9), (4, True))
        self.assertEqual(core.find_cue(cues, "Zorp.", near=3), (1, False))

    def test_zh_for_takes_cues_that_mostly_overlap(self):
        zh = [{"start": 0.0, "end": 0.9, "text": "前一句"},
              {"start": 1.0, "end": 2.0, "text": "我们刚把它"},
              {"start": 2.1, "end": 3.4, "text": "搞砸了"},
              {"start": 3.4, "end": 8.0, "text": "后一句很长"}]
        self.assertEqual(core.zh_for(zh, 1.0, 3.5), "我们刚把它 搞砸了")
        self.assertIsNone(core.zh_for(zh, 20.0, 21.0))
        self.assertIsNone(core.zh_for([], 1.0, 2.0))

    def test_language_checks(self):
        en = core.parse_srt(SRT)
        zh = [{"start": 0, "end": 1, "text": "我们刚把它搞砸了。OK"}]
        self.assertTrue(core.looks_english(en))
        self.assertFalse(core.looks_chinese(en))
        self.assertTrue(core.looks_chinese(zh))
        self.assertFalse(core.looks_english(zh))
        self.assertFalse(core.looks_english([]))


EN_SRT = "1\n00:00:01,000 --> 00:00:03,000\nWe just zorped it.\n"
ZH_SRT = "1\n00:00:01,000 --> 00:00:03,000\n我们刚把它搞砸了。\n"


def fake_ffmpeg(en=EN_SRT, zh=ZH_SRT, returncode=0, stderr=b""):
    """假的 subprocess.run：把内容写进命令行里那两个 .srt 输出文件，并记下命令。"""
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        outs = [a for a in cmd if a.endswith(".srt")]
        if returncode == 0:
            for path, text in zip(outs, (en, zh)):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
        return types.SimpleNamespace(returncode=returncode, stderr=stderr)

    run.calls = calls
    return run


class SubsTest(TempDirTest):
    FILE = "Blorp Show S01E02 - pilot.mkv"

    def paths(self):
        base = os.path.join(self.root, "movie", "subs", "blorp-show", "S01E02")
        return base + ".en.srt", base + ".zh.srt"

    def test_subs_paths(self):
        self.assertEqual(core.subs_paths(self.root, self.FILE), self.paths())
        base = os.path.join(self.root, "movie", "subs", "some-zorp-movie", "some-zorp-movie")
        self.assertEqual(core.subs_paths(self.root, "Some Zorp Movie.mkv"), (base + ".en.srt", base + ".zh.srt"))

    def test_export_writes_both_files_and_maps_the_configured_streams(self):
        en_path, zh_path = self.paths()
        run = fake_ffmpeg()
        self.assertIsNone(core.export_subs("v.mkv", en_path, zh_path, 5, 2, run=run))
        self.assertEqual(core.read_srt(en_path)[0]["text"], "We just zorped it.")
        self.assertEqual(core.read_srt(zh_path)[0]["text"], "我们刚把它搞砸了。")
        cmd = run.calls[0]
        self.assertEqual(cmd[:6], ["ffmpeg", "-v", "error", "-y", "-i", "v.mkv"])
        self.assertEqual([cmd[i + 1] for i, a in enumerate(cmd) if a == "-map"], ["0:5", "0:2"])
        self.assertEqual(sorted(os.listdir(os.path.dirname(en_path))), ["S01E02.en.srt", "S01E02.zh.srt"])

    def test_export_failure_leaves_nothing_behind(self):
        en_path, zh_path = self.paths()
        problem = core.export_subs("v.mkv", en_path, zh_path, run=fake_ffmpeg(returncode=1, stderr=b"x\nStream map matches no streams.\n"))
        self.assertEqual(problem, "ffmpeg 导出失败：Stream map matches no streams.")
        self.assertEqual(os.listdir(os.path.dirname(en_path)), [])

    def test_export_refuses_the_wrong_language(self):
        en_path, zh_path = self.paths()
        self.assertIn("movie.en_stream", core.export_subs("v.mkv", en_path, zh_path, run=fake_ffmpeg(en=ZH_SRT)))
        self.assertIn("movie.zh_stream", core.export_subs("v.mkv", en_path, zh_path, run=fake_ffmpeg(zh=EN_SRT)))
        self.assertEqual(os.listdir(os.path.dirname(en_path)), [])

    def test_export_without_ffmpeg(self):
        def run(cmd, **kwargs):
            raise FileNotFoundError("ffmpeg")

        en_path, zh_path = self.paths()
        self.assertTrue(core.export_subs("v.mkv", en_path, zh_path, run=run).startswith("运行不了 ffmpeg"))

    def test_export_gives_ffmpeg_an_empty_stdin(self):
        # 采集程序的 stdin 是 LLPlayer 发消息的管道。ffmpeg 继承了它，会卡到下一条消息来为止，再读走消息里的一个字节，
        # 采集程序读到坏的消息长度就退出了
        seen = {}
        ffmpeg = fake_ffmpeg()

        def run(cmd, **kwargs):
            seen.update(kwargs)
            return ffmpeg(cmd, **kwargs)

        en_path, zh_path = self.paths()
        self.assertIsNone(core.export_subs("v.mkv", en_path, zh_path, run=run))
        self.assertEqual(seen.get("stdin"), subprocess.DEVNULL)

    def test_ensure_exports_once_then_reuses(self):
        videos = os.path.join(self.root, "videos")
        self.write(os.path.join("videos", self.FILE), "")
        cfg = {"video_dirs": [videos], "en_stream": 4, "zh_stream": 3}
        run = fake_ffmpeg()
        self.assertEqual(core.ensure_subs(self.root, cfg, self.FILE, run=run), (*self.paths(), None))
        self.assertEqual(core.ensure_subs(self.root, cfg, self.FILE, run=run), (*self.paths(), None))
        self.assertEqual(len(run.calls), 1)
        self.assertEqual(run.calls[0][5], os.path.join(videos, self.FILE))

    def test_ensure_reports_a_missing_video(self):
        en_path, zh_path, problem = core.ensure_subs(self.root, {"video_dirs": [self.root]}, self.FILE, run=fake_ffmpeg())
        self.assertEqual((en_path, zh_path), (None, None))
        self.assertIn("movie.video_dirs", problem)
        self.assertIn("movie.video_dirs", core.ensure_subs(self.root, {}, self.FILE, run=fake_ffmpeg())[2])

    def test_list_videos_keeps_only_video_files_in_name_order(self):
        for name in ("b S01E02.mkv", "a S01E01.MP4", "notes.txt", "season.nfo"):
            self.write(os.path.join("videos", name), "")
        videos = os.path.join(self.root, "videos")
        self.assertEqual([os.path.basename(p) for p in core.list_videos([videos, os.path.join(self.root, "nope")])],
                         ["a S01E01.MP4", "b S01E02.mkv"])


class LookupTest(TempDirTest):
    def setUp(self):
        super().setUp()
        self.dictionary = fake_dictionary({
            "blorp": [entry("blorp", "verb", "blɔːrp", ["轻碰", "打扰", "烦扰", "第四条"])],
            "blorping": [entry("blorping", "adjective", "ˈblɔːr.pɪŋ", ["烦人的"])],
            "zorp": [entry("zorp", "noun", None, ["小玩意"])],
        })

    def test_candidates_put_the_clicked_form_first(self):
        self.assertEqual(core.candidates("Blorped")[:2], ["blorped", "blorp"])
        self.assertEqual(core.candidates("'cause"), ["cause"])
        self.assertEqual(core.candidates(None), [])

    def test_headword_as_clicked_keeps_every_sense(self):
        self.assertEqual(core.lookup("Blorp", self.dictionary),
                         [{"headword": "blorp", "ipa": "blɔːrp", "src": "cambridge",
                           "senses": [{"pos": "verb", "zh": "轻碰"}, {"pos": "verb", "zh": "打扰"},
                                      {"pos": "verb", "zh": "烦扰"}, {"pos": "verb", "zh": "第四条"}]}])

    def test_inflected_form_uses_the_base_form(self):
        found = core.lookup("blorped", self.dictionary)
        self.assertEqual([(e["headword"], e["ipa"]) for e in found], [("blorp", "blɔːrp")])

    def test_a_form_that_is_also_a_headword_gives_both_entries(self):
        # blorping 自己是形容词词头，又是 blorp 的 -ing 形式：两个都给，点的那个在前
        found = core.lookup("Blorping", self.dictionary)
        self.assertEqual([(e["headword"], e["ipa"]) for e in found], [("blorping", "ˈblɔːr.pɪŋ"), ("blorp", "blɔːrp")])

    def test_no_pronunciation_in_the_dictionary_gives_none(self):
        self.assertIsNone(core.lookup("zorp", self.dictionary)[0]["ipa"])

    def test_unknown_word_or_no_dictionary(self):
        self.assertEqual(core.lookup("quib", self.dictionary), [])
        self.assertEqual(core.lookup("blorp", None), [])
        self.assertEqual(core.lookup("", self.dictionary), [])

    def ecdict(self):
        return self.write("book/ecdict.csv",
                          "word,phonetic,definition,translation,pos,collins,oxford,tag,bnc,frq,exchange,detail,audio\n"
                          "Blorpt,,,v. blorp 的过去式,,,,,,,0:blorp/1:p,,\n"
                          "snarf,,,n. 小玩意\\nv. 摆弄\\n随手拿,,,,,,,s:snarfs,,\n")

    def test_ecdict_rows(self):
        rows = core.ecdict_rows(self.ecdict(), ["BLORPT", "snarf", "quib"])
        self.assertEqual(rows, {"blorpt": ("v. blorp 的过去式", "blorp"), "snarf": ("n. 小玩意\nv. 摆弄\n随手拿", None)})
        self.assertEqual(core.ecdict_rows(os.path.join(self.root, "nope.csv"), ["snarf"]), {})
        self.assertEqual(core.ecdict_rows(self.ecdict(), []), {})

    def test_ecdict_lemma_leads_back_to_cambridge(self):
        found = core.lookup_ecdict("blorpt", self.ecdict(), self.dictionary)
        self.assertEqual([(e["headword"], e["src"]) for e in found], [("blorp", "cambridge")])

    def test_ecdict_translation_when_cambridge_has_nothing(self):
        self.assertEqual(core.lookup_ecdict("Snarf", self.ecdict(), self.dictionary),
                         [{"headword": "snarf", "ipa": None, "src": "ecdict",
                           "senses": [{"pos": "n.", "zh": "小玩意"}, {"pos": "v.", "zh": "摆弄"}, {"pos": "", "zh": "随手拿"}]}])
        self.assertEqual(core.lookup_ecdict("quib", self.ecdict(), self.dictionary), [])
        self.assertEqual(core.lookup_ecdict("snarf", os.path.join(self.root, "nope.csv"), self.dictionary), [])

    def test_ecdict_fallback_leaves_lemmas_to_the_table_when_there_is_one(self):
        # 有反查表时原形已经在 lookup 里查过了，这里只剩 ECDICT 自己的释义；变形自己那一行的 0: 噪声多，不再用
        found = core.lookup_ecdict("blorpt", self.ecdict(), self.dictionary, {})
        self.assertEqual([(e["headword"], e["src"]) for e in found], [("blorpt", "ecdict")])


class HyphenLookupTest(unittest.TestCase):
    """横线连着的词（字幕把破折号写成不带空格的横线 nutrients-some，或者剑桥把 well-known 的词头
    写成 well known）。LLPlayer 给的是整块，分不出点的是哪一半。"""

    def setUp(self):
        spaced = page(section("cald4", block("glim glam", ["adjective"], us("ˌɡlɪm ˈɡlæm"),
                                             body='<div class="def-block ddef_block"><div class="ddef_h"><div class="def '
                                                  'ddef_d db">known by many <span class="trans dtrans zh">出名的</span>'
                                                  '</div></div></div>')))
        self.dictionary = fake_dictionary({
            "blorp": [entry("blorp", "verb", "blɔːrp", ["打扰"])],
            "zorp": [entry("zorp", "noun", None, ["小玩意"])],
            "some": [entry("some", "determiner", "sʌm", ["一些"])],
            "ex-zorp": [entry("ex-zorp", "noun", None, ["前小玩意"])],
            "glim-glam": [spaced],
            "snarf about": [entry("snarf about", "phrasal verb", None, ["瞎忙"])],
        })

    def found(self, word):
        return [(e["headword"], e.get("part")) for e in core.lookup(word, self.dictionary)]

    def test_a_headword_written_with_a_space_is_found_with_the_hyphen(self):
        (e,) = core.lookup("Glim-glam", self.dictionary)
        self.assertEqual((e["headword"], e["ipa"], e["senses"], e.get("part")),
                         ("glim-glam", "ˌɡlɪm ˈɡlæm", [{"pos": "adjective", "zh": "出名的"}], None))
        self.assertEqual([s["zh"] for s in core.full_senses("glim-glam", self.dictionary)], ["出名的"])

    def test_a_real_hyphenated_headword_is_not_split(self):
        self.assertEqual(self.found("ex-zorp"), [("ex-zorp", None)])

    def test_then_the_hyphen_as_a_space(self):
        self.assertEqual(self.found("snarf-about"), [("snarf about", None)])

    def test_then_each_half_and_function_words_are_skipped(self):
        self.assertEqual(self.found("zorps-some"), [("zorp", "zorps")])
        self.assertEqual(self.found("Blorp-zorp"), [("blorp", "blorp"), ("zorp", "zorp")])

    def test_repeats_once_and_only_function_words_are_still_shown(self):
        self.assertEqual(self.found("Blorp-blorp"), [("blorp", "blorp")])
        self.assertEqual(self.found("some-some"), [("some", "some")])
        self.assertEqual(self.found("quib-quab"), [])


ECDICT_HEAD = "word,phonetic,definition,translation,pos,collins,oxford,tag,bnc,frq,exchange,detail,audio\n"


def ecdict_row(word, exchange="", frq=0, bnc=0, translation=""):
    return f"{word},,,{translation},,,,,{bnc},{frq},{exchange},,\n"


class LemmaIndexTest(TempDirTest):
    """ "变形 → 原形"的反查表：把 ECDICT 的 exchange 列反过来建，缓存在 movie/ 下面。词和词频都是虚构的。"""

    def ecdict(self, *rows):
        return self.write("book/ecdict.csv", ECDICT_HEAD + "".join(rows))

    def paths(self):
        return core.lemma_index_path(self.root), os.path.join(self.root, "book", "ecdict.csv")

    def test_reverses_the_exchange_column(self):
        path = self.ecdict(ecdict_row("Blorp", "p:blorped/d:blorped/i:blorping/3:blorps/s:blorps", frq=300),
                           ecdict_row("zorpy", "r:zorpier/t:zorpiest", bnc=800))
        self.assertEqual(core.build_lemma_index(path), {
            "blorped": [["blorp", "pd"]], "blorping": [["blorp", "i"]], "blorps": [["blorp", "3s"]],
            "zorpier": [["zorpy", "r"]], "zorpiest": [["zorpy", "t"]]})

    def test_several_lemmas_are_ordered_by_frequency(self):
        # 排名的数字越小越常用。先比 frq（当代词频）；没有 frq 的排在有的后面，它们之间比 bnc；都没有的排最后，再按字母。
        # 两种排名不混着比：真实数据里 eg 只有 bnc 排名 1351，混着比会排到 egg（frq 1376）前面，egging 就成了 eg 的变形
        path = self.ecdict(ecdict_row("blorf", "s:blorves", frq=1500), ecdict_row("blorve", "3:blorves", frq=150),
                           ecdict_row("blorva", "s:blorves"), ecdict_row("blorvb", "s:blorves", bnc=90),
                           ecdict_row("blorvc", "s:blorves", bnc=40), ecdict_row("blorv", "s:blorves"))
        self.assertEqual(core.build_lemma_index(path)["blorves"],
                         [["blorve", "3"], ["blorf", "s"], ["blorvc", "s"], ["blorvb", "s"], ["blorv", "s"], ["blorva", "s"]])

    def test_ignores_what_cannot_be_a_clicked_inflection(self):
        # 变形自己那一行的 0:（真实数据里噪声多，比如把 colored 的原形写成 colore）、不认识的种类、
        # 和原形一样的、带空格的，都不要
        path = self.ecdict(ecdict_row("blorped", "0:blorpe/1:pd", frq=5),
                           ecdict_row("zorp", "p:zorp/d:zorp/f:zorpf/s:zorps", frq=10),
                           ecdict_row("snarf up", "p:snarfed up/3:snarfs up"),
                           ecdict_row("quib"))
        self.assertEqual(core.build_lemma_index(path), {"zorps": [["zorp", "s"]]})

    def test_no_ecdict_gives_an_empty_index(self):
        self.assertEqual(core.build_lemma_index(os.path.join(self.root, "nope.csv")), {})

    def test_cache_lives_under_movie_and_round_trips(self):
        self.ecdict(ecdict_row("blorp", "p:blorped", frq=300))
        cache, ecdict = self.paths()
        self.assertEqual(cache, os.path.join(self.root, "movie", "lemma-index.json"))
        self.assertIsNone(core.read_lemma_index(cache, ecdict))
        self.assertEqual(core.refresh_lemma_index(cache, ecdict), {"blorped": [["blorp", "p"]]})
        self.assertEqual(core.read_lemma_index(cache, ecdict), {"blorped": [["blorp", "p"]]})
        self.assertEqual(os.listdir(os.path.dirname(cache)), ["lemma-index.json"])

    def test_cache_is_stale_once_ecdict_changes(self):
        self.ecdict(ecdict_row("blorp", "p:blorped", frq=300))
        cache, ecdict = self.paths()
        core.refresh_lemma_index(cache, ecdict)
        stat = os.stat(ecdict)
        later = (stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000)
        os.utime(ecdict, ns=later)                                          # 大小一样，修改时间变了
        self.assertIsNone(core.read_lemma_index(cache, ecdict))
        core.refresh_lemma_index(cache, ecdict)
        self.assertIsNotNone(core.read_lemma_index(cache, ecdict))
        self.ecdict(ecdict_row("blorp", "p:blorped/3:blorps", frq=300))
        os.utime(ecdict, ns=later)                                          # 修改时间和缓存记的一样，大小变了
        self.assertIsNone(core.read_lemma_index(cache, ecdict))
        self.assertEqual(sorted(core.refresh_lemma_index(cache, ecdict)), ["blorped", "blorps"])

    def test_broken_foreign_or_orphan_cache_is_ignored(self):
        self.ecdict(ecdict_row("blorp", "p:blorped", frq=300))
        cache, ecdict = self.paths()
        core.refresh_lemma_index(cache, ecdict)
        with open(cache, encoding="utf-8") as f:
            good = json.load(f)
        for bad in ("{not json", "[]", json.dumps(dict(good, v=good["v"] + 1)), json.dumps(dict(good, forms=[]))):
            self.write("movie/lemma-index.json", bad)
            self.assertIsNone(core.read_lemma_index(cache, ecdict), bad[:30])
        self.write("movie/lemma-index.json", json.dumps(good))
        self.assertIsNotNone(core.read_lemma_index(cache, ecdict))
        os.remove(ecdict)                                                   # ECDICT 没了：缓存不能再用，也建不出来
        self.assertIsNone(core.read_lemma_index(cache, ecdict))
        self.assertIsNone(core.refresh_lemma_index(cache, ecdict))

    def test_refresh_still_gives_the_index_when_the_cache_cannot_be_written(self):
        self.ecdict(ecdict_row("blorp", "p:blorped", frq=300))
        blocker = self.write("movie", "这里是个文件，不是文件夹")
        cache = os.path.join(blocker, "lemma-index.json")
        self.assertEqual(core.refresh_lemma_index(cache, self.paths()[1]), {"blorped": [["blorp", "p"]]})

    def test_lemmas_of_a_clicked_word(self):
        index = {"blorped": [["blorp", "pd"]], "blorves": [["blorve", "3"], ["blorf", "s"]]}
        self.assertEqual(core.lemmas("'Blorped'", index), [("blorp", "pd")])
        self.assertEqual(core.lemmas("blorves", index), [("blorve", "3"), ("blorf", "s")])
        self.assertEqual(core.lemmas("quib", index), [])
        self.assertEqual(core.lemmas(None, index), [])
        self.assertEqual(core.lemmas("blorped", None), [])


class LemmaLookupTest(unittest.TestCase):
    """有反查表时小窗查什么。没有表（None）时完全是 LookupTest 里的老办法。"""

    def setUp(self):
        self.dictionary = fake_dictionary({
            "blorp": [entry("blorp", "verb", "blɔːrp", ["轻碰"])],
            "blorping": [entry("blorping", "adjective", "ˈblɔːr.pɪŋ", ["烦人的"])],
            "blorper": [entry("blorper", "noun", "ˈblɔːr.pɚ", ["爱碰东西的人"])],
            "zorp": [entry("zorp", "noun", "zɔːrp", ["小玩意"])],
            "zorpe": [entry("zorpe", "verb", "zɔːrp", ["摆弄"])],
            "zorps": [entry("zorps", "noun", "zɔːrps", ["一堆小玩意"])],
        })

    def heads(self, word, index):
        return [e["headword"] for e in core.lookup(word, self.dictionary, index)]

    def test_a_headword_gets_a_second_entry_only_for_a_verb_form(self):
        index = {"blorping": [["blorp", "i"]], "zorps": [["zorp", "s"], ["zorpe", "3"]]}
        self.assertEqual(self.heads("Blorping", index), ["blorping", "blorp"])
        self.assertEqual(self.heads("zorps", index), ["zorps", "zorpe"])              # 跳过只是复数的 zorp
        self.assertEqual(self.heads("zorps", {"zorps": [["zorp", "s"]]}), ["zorps"])

    def test_a_headword_the_table_does_not_know_is_not_guessed_at(self):
        # blorper 自己是词头；按词尾猜会猜出 blorp（真实词典里 mother 多出 moth 就是这么来的）
        self.assertEqual(self.heads("blorper", None), ["blorper", "blorp"])
        self.assertEqual(self.heads("blorper", {}), ["blorper"])

    def test_an_inflection_takes_the_first_listed_lemma_the_dictionary_has(self):
        # 按词尾猜会把 zorped 猜成 zorp（真实词典里 used 猜成 us）；表里说是 zorpe
        self.assertEqual(self.heads("zorped", None), ["zorp"])
        self.assertEqual(self.heads("zorped", {"zorped": [["zorpe", "pd"]]}), ["zorpe"])
        self.assertEqual(self.heads("zorped", {"zorped": [["quib", "pd"], ["zorpe", "pd"], ["zorp", "pd"]]}), ["zorpe"])
        self.assertEqual(self.heads("zorpier", {"zorpier": [["zorp", "r"]]}), ["zorp"])    # 不是词头时不挑种类

    def test_a_known_inflection_whose_lemma_the_dictionary_lacks_is_not_guessed_at(self):
        self.assertEqual(self.heads("blorped", {"blorped": [["quib", "pd"]]}), [])

    def test_an_unknown_inflection_falls_back_to_guessing(self):
        self.assertEqual(self.heads("blorped", {}), ["blorp"])
        self.assertEqual(self.heads("quibbed", {}), [])


class PopupLinesTest(unittest.TestCase):
    BLORP = {"headword": "blorp", "ipa": "blɔːrp", "src": "cambridge",
             "senses": [{"pos": "verb", "zh": "轻碰"}, {"pos": "phrasal verb", "zh": "打扰"},
                        {"pos": "", "zh": "烦扰"}, {"pos": "verb", "zh": "第四条"}]}
    BLORPING = {"headword": "blorping", "ipa": "ˈblɔːr.pɪŋ", "src": "cambridge",
                "senses": [{"pos": "adjective", "zh": "烦人的"}]}

    def test_word_only_while_the_dictionary_is_loading(self):
        self.assertEqual(core.popup_lines("blorped", [], None), [("head", "blorped")])

    def test_one_entry_shows_three_senses_and_the_subtitle(self):
        self.assertEqual(core.popup_lines("Blorped", [self.BLORP], "他轻轻碰了一下。"),
                         [("head", "Blorped → blorp   /blɔːrp/"), ("sense", "动词 · 轻碰"), ("sense", "短语动词 · 打扰"),
                          ("sense", "烦扰"), ("zh", "字幕：他轻轻碰了一下。")])

    def test_two_entries_show_two_senses_each(self):
        self.assertEqual(core.popup_lines("blorping", [self.BLORPING, self.BLORP], None),
                         [("head", "blorping   /ˈblɔːr.pɪŋ/"), ("sense", "形容词 · 烦人的"),
                          ("head", "blorp   /blɔːrp/"), ("sense", "动词 · 轻碰"), ("sense", "短语动词 · 打扰")])

    def test_no_arrow_when_the_clicked_form_is_the_headword(self):
        self.assertEqual(core.popup_lines("'Blorp'", [self.BLORP], None)[0], ("head", "'Blorp'   /blɔːrp/"))

    def test_ecdict_entry_has_no_ipa_and_maps_short_pos(self):
        found = [{"headword": "snarf", "ipa": None, "src": "ecdict",
                  "senses": [{"pos": "n.", "zh": "小玩意"}, {"pos": "x.", "zh": "别的"}]}]
        self.assertEqual(core.popup_lines("snarf", found, None),
                         [("head", "snarf"), ("sense", "名词 · 小玩意"), ("sense", "x. · 别的")])

    def test_long_sense_is_cut(self):
        found = [{"headword": "blorp", "ipa": None, "src": "cambridge", "senses": [{"pos": "verb", "zh": "长" * 60}]}]
        kind, text = core.popup_lines("blorp", found, None)[1]
        self.assertEqual((kind, len(text), text[-1]), ("sense", core.MAX_SENSE_CHARS, "…"))

    def test_subtitle_line_can_be_turned_off_and_failure_is_shown(self):
        self.assertEqual(core.popup_lines("blorp", [], "中文", show_zh=False), [("head", "blorp")])
        self.assertEqual(core.popup_lines("blorp", [], None, saved=False),
                         [("head", "blorp"), ("warn", "没记上（看 movie/capture.log）")])
        self.assertEqual(core.popup_lines(None, [], None), [("head", "（没取到词）")])


class CleanLineTest(unittest.TestCase):
    def test_sound_speaker_music_and_tags_are_dropped(self):
        self.assertEqual(core.clean_line("<i>GLIM: Did you</i> [DOOR BLORPS] blorp it? ♪"), "Did you blorp it?")
        self.assertEqual(core.clean_line("- [GASPS] - Zorp!"), "Zorp!")
        self.assertEqual(core.clean_line("Zorp! - [SIGHS]"), "Zorp!")
        self.assertEqual(core.clean_line("We're back. MAN ON TV: Hello."), "We're back. Hello.")
        self.assertEqual(core.clean_line("-Zorp it. -Snarf!"), "Zorp it. -Snarf!")       # 卡片上不留开头的横线
        self.assertEqual(core.clean_line("♫ La la zorp ♫"), "La la zorp")               # 歌词只去符号

    def test_the_clicked_annotation_is_kept(self):
        text = "[BLOWS ZORPBERRY] Hi. Hi."
        self.assertEqual(core.clean_line(text, core.locate(text, "zorpberry")), "[BLOWS ZORPBERRY] Hi. Hi.")
        self.assertEqual(core.clean_line(text), "Hi. Hi.")
        text = "[WHISTLE] Whistle, Fred! GLIM: Hi."
        self.assertEqual(core.clean_line(text, core.locate(text, "whistle", 0)), "[WHISTLE] Whistle, Fred! Hi.")
        self.assertEqual(core.clean_line(text, core.locate(text, "whistle", 1)), "Whistle, Fred! Hi.")
        self.assertEqual(core.clean_line(text, core.locate(text, "glim")), "Whistle, Fred! GLIM: Hi.")

    def test_lines_without_speech(self):
        for text in ("[DOOR BLORPS]", "♪ ♪", "GLIM:", "- [GASPS] -"):
            self.assertTrue(core.nonspeech(text), text)
        self.assertFalse(core.nonspeech("[GASPS] No."))

    def test_lyric_lines(self):
        self.assertTrue(core.lyric_only("♪ Zorp along ♪"))
        self.assertTrue(core.lyric_only("♫ Zorp along"))
        self.assertTrue(core.lyric_only("GLIM: ♪ Zorp along ♪"))       # 以 ♪ 结尾就算（同审核脚本）
        self.assertFalse(core.lyric_only("He sang ♪ zorp ♪ and left."))
        self.assertFalse(core.lyric_only("Zorp along."))

    def test_new_turn_and_unclear(self):
        self.assertTrue(core.new_turn("- Zorp it."))
        self.assertTrue(core.new_turn("[GASPS] -Zorp it."))
        self.assertTrue(core.new_turn("GLIM: Zorp it."))
        self.assertFalse(core.new_turn("zorp it, GLIM: Hi."))
        self.assertEqual(core.unclear("[GROANING I You will be zorped!"), ["方括号没闭合"])
        self.assertEqual(core.unclear("GLIM, FRED: Zorp!"), ["几个说话人写在一起"])
        self.assertEqual(core.unclear("MAN ON TV: : Zorp."), ["说话人后面多一个冒号"])
        self.assertEqual(core.unclear("[ZORPS] GLIM: Hi."), [])

    def test_tokens_follow_the_llplayer_rule(self):
        self.assertEqual(core.tokens("Don't blorp my mother-in-law, \"Fred\"!"),
                         ["don't", "blorp", "my", "mother-in-law", "fred"])
        self.assertEqual(core.word_spans("Hi, zorp!"), [(0, 2, "hi"), (4, 8, "zorp")])

    def test_which_occurrence_was_clicked(self):
        cue = "<i>Blorp</i> blorp blorp"          # LLPlayer 的位置把 <i> 也算进去，从 1 开始
        self.assertEqual([core.occurrence(cue, n, "blorp") for n in (4, 14, 20)], [0, 1, 2])
        self.assertEqual(core.occurrence(cue, 99, "blorp"), 0)
        self.assertEqual(core.locate("Blorp blorp blorp", "blorp", 2), (12, 17))
        self.assertEqual(core.locate("Blorp", "blorp", 5), (0, 5))
        self.assertIsNone(core.locate("Hi.", "blorp"))


def cues(*texts):
    return [{"start": i * 2.0, "end": i * 2.0 + 1.5, "text": t} for i, t in enumerate(texts)]


class SentenceTest(unittest.TestCase):
    def test_joins_until_sentence_end_at_most_two_each_way(self):
        c = cues("Well, we", "just zorped", "the whole thing.", "Next one.")
        self.assertEqual(core.sentence_span(c, 1), (0, 2))
        long = cues("a", "b", "c", "d", "e", "f.")
        self.assertEqual(core.sentence_span(long, 2), (0, 4))

    def test_a_cut_off_line_ends_the_sentence(self):
        self.assertEqual(core.sentence_span(cues("They didn't zorp-", "We're back."), 1), (1, 1))

    def test_sound_only_and_lyric_lines_are_breaks(self):
        c = cues("I was", "[DOOR BLORPS]", "zorping it.")
        self.assertEqual((core.sentence_span(c, 0), core.sentence_span(c, 1), core.sentence_span(c, 2)),
                         ((0, 0), (1, 1), (2, 2)))
        c = cues("I was", "♪ zorping along ♪", "home.")
        self.assertEqual((core.sentence_span(c, 0), core.sentence_span(c, 1)), ((0, 0), (1, 1)))

    def test_a_new_speaker_is_a_break(self):
        c = cues("I was", "- going home.", "GLIM: zorping", "home.")
        self.assertEqual([core.sentence_span(c, i) for i in range(4)], [(0, 0), (1, 1), (2, 3), (2, 3)])

    def test_an_ellipsis_followed_by_a_lowercase_line_goes_on(self):
        # 以 ... 结尾、下一条小写开头的是同一句（中文字幕常把后半句的中文放在前一条的时间里）
        c = cues("And he still zorps himself...", "before walking into the room...", "Knock, knock.")
        self.assertEqual([core.sentence_span(c, i) for i in range(3)], [(0, 1), (0, 1), (2, 2)])
        c = cues("I just don't want my kids…", "to zorp it.", "Wait...", "What?", "Well...", "- and then?")
        self.assertEqual([core.sentence_span(c, i) for i in range(6)], [(0, 1), (0, 1), (2, 2), (3, 3), (4, 4), (5, 5)])


class ZhNotesTest(unittest.TestCase):
    ZH = [{"start": 0.0, "end": 2.0, "text": "我们搞砸了"}, {"start": 0.5, "end": 1.5, "text": "[注：zorp 是虚构的词]"},
          {"start": 0.6, "end": 1.4, "text": "（双关）"}, {"start": 3.0, "end": 4.0, "text": "带上了[啤酒]"}]

    def test_whole_cue_notes_are_not_subtitles(self):
        self.assertEqual(core.zh_for(self.ZH, 0.0, 2.0), "我们搞砸了")
        self.assertEqual(core.notes_for(self.ZH, 0.0, 2.0), "[注：zorp 是虚构的词] （双关）")
        self.assertEqual(core.zh_for(self.ZH, 3.0, 4.0), "带上了[啤酒]")          # 台词中间的小注是台词的一部分
        self.assertIsNone(core.notes_for(self.ZH, 3.0, 4.0))

    def test_name_captions_and_credits_are_not_subtitles(self):
        # 中文轨里的人名条（画面上打的"某某&某某"）和字幕组信息不是台词的中文，也不是译注
        zh = [{"start": 0.0, "end": 6.0, "text": "格利姆&佐普"}, {"start": 1.0, "end": 3.0, "text": "我们想要个孩子"},
              {"start": 3.0, "end": 5.0, "text": "--&&本影片由某某字幕组校订&&--"},
              {"start": 6.0, "end": 8.0, "text": "我从小就喜欢听甲&乙唱的歌"}]
        self.assertEqual(core.zh_for(zh, 0.0, 6.0), "我们想要个孩子")
        self.assertIsNone(core.notes_for(zh, 0.0, 6.0))
        self.assertEqual(core.zh_for(zh, 6.0, 8.0), "我从小就喜欢听甲&乙唱的歌")      # 台词里的 & 照常
        self.assertEqual([core.zh_caption(z["text"]) for z in zh], [True, False, True, False])

    def test_the_popup_puts_a_note_on_its_own_line(self):
        lines = core.popup_lines("zorp", [], "我们搞砸了", note="[注：虚构的词]")
        self.assertEqual(lines[-2:], [("zh", "字幕：我们搞砸了"), ("note", "译注：[注：虚构的词]")])
        self.assertEqual(core.popup_lines("zorp", [], "我们搞砸了", show_zh=False, note="[注]"), [("head", "zorp")])


class EpisodeSubsTest(unittest.TestCase):
    def setUp(self):
        en = cues("We just", "zorped it.", "[DOOR BLORPS]", "Blorp!")
        zh = [{"start": 0.0, "end": 3.5, "text": "我们把它搞砸了"}, {"start": 2.1, "end": 3.4, "text": "[注：虚构的词]"},
              {"start": 6.0, "end": 7.5, "text": "打扰！"}]
        self.subs = core.EpisodeSubs(en, zh)

    def test_scene(self):
        s = self.subs.scene(1)
        self.assertEqual((s["cue"]["en"], s["cue"]["zh"], s["cue"]["notes"], s["cue"]["unclear"]),
                         ("zorped it.", "我们把它搞砸了", "[注：虚构的词]", []))
        self.assertEqual((s["sentence"]["en"], s["sentence"]["zh"], s["sentence"]["words"]),
                         ("We just zorped it.", "我们把它搞砸了", 4))
        self.assertEqual((s["prev"], s["next"]["en"]), (None, "Blorp!"))

    def test_the_clicked_annotation_stays_in_the_scene(self):
        s = self.subs.scene(2, keep=core.locate("[DOOR BLORPS]", "blorps"))
        self.assertEqual((s["cue"]["en"], s["sentence"]["en"]), ("[DOOR BLORPS]", "[DOOR BLORPS]"))

    def test_cover_is_the_share_of_cues_with_a_good_overlap(self):
        # 第 1、2 条和第一条中文的重叠比都不到 0.5；第 2 条和那条译注够；第 3 条没有中文；第 4 条正好对上：2/4
        self.assertEqual(self.subs.cover(), 0.5)
        self.assertIsNone(core.EpisodeSubs([], []).cover())
        self.assertIn("50%", core.cover_warning("S01E01", 0.5))


class ContextZhTest(unittest.TestCase):
    """听卡的上文：一条中文字幕常常跨两句英文，上一句的中文里可能就有这一句的翻译，要去掉。"""

    def test_the_line_before_loses_the_chinese_it_shares_with_this_one(self):
        en = cues("Come in.", "Sit down.", "We zorped it.")          # 0–1.5、2–3.5、4–5.5 秒
        zh = [{"start": 0.0, "end": 1.5, "text": "进来吧"}, {"start": 2.0, "end": 5.5, "text": "坐下 我们搞砸了"}]
        s = core.EpisodeSubs(en, zh).scene(2)
        self.assertEqual((s["prev"]["en"], s["prev"]["zh"], s["prev"]["ctx_zh"]), ("Sit down.", "坐下 我们搞砸了", None))
        s = core.EpisodeSubs(en, zh).scene(1)
        self.assertEqual((s["prev"]["en"], s["prev"]["ctx_zh"]), ("Come in.", "进来吧"))


class WordFormsTest(unittest.TestCase):
    def test_lemma_families(self):
        self.assertEqual(core.lemma_families({"zorped": [["zorp", "pd"]], "left": [["leave", "pd"], ["left", "r"]]}),
                         {"zorp": {"zorped"}, "leave": {"left"}, "left": {"left"}})

    def test_word_forms_come_from_the_table(self):
        families = core.lemma_families({"zorped": [["zorp", "pd"]], "zorps": [["zorp", "3"]]})
        self.assertEqual(core.word_forms("Zorp", families), {"zorp", "zorped", "zorps"})
        self.assertEqual(core.word_forms("blorp", {}), {"blorp"})          # 没有 ECDICT：只查这个词本身

    def test_season_counting_is_gone(self):
        # 本季台词出现几次不当学不学的依据，整季统计删掉
        for name in ("Season", "_matches", "_spread", "MAX_LINES"):
            self.assertFalse(hasattr(core, name), name)


class SubtlexTest(TempDirTest):
    def test_read_and_sum_a_family(self):
        path = self.write("subtlex.txt", "Word\tFREQcount\tCDcount\tFREQlow\tCdlow\tSUBTLWF\tLg10WF\tSUBTLCD\tLg10CD\n"
                                         "zorp\t100\t9\t90\t9\t9.0\t2\t2.5\t1\nzorped\t10\t1\t10\t1\t1.0\t1\t0.4\t0\n"
                                         "Glim\t50\t3\t0\t0\t5.0\t1\t0.1\t0\nbroken\tx\n")
        table = core.read_subtlex(path)
        self.assertEqual(set(table), {"zorp", "zorped", "glim"})
        self.assertEqual(core.subtlex_stats({"zorp", "zorped", "zorping"}, table),
                         {"per_million": 10.0, "zipf": 4.0, "cd_pct": 2.5, "lower_pct": 91, "forms": ["zorp", "zorped"]})
        self.assertEqual(core.subtlex_stats({"glim"}, table)["lower_pct"], 0)
        self.assertIsNone(core.subtlex_stats({"nope"}, table))
        self.assertIsNone(core.subtlex_stats({"zorp"}, None))
        self.assertIsNone(core.read_subtlex(os.path.join(self.root, "missing.txt")))


class FullSensesTest(unittest.TestCase):
    def test_full_senses_keep_senses_without_chinese_and_number_across_entries(self):
        body = ('<div class="def-block ddef_block"><div class="ddef_h"><div class="def ddef_d db">to ruin '
                '<span class="trans dtrans zh">搞砸</span></div></div></div>'
                '<div class="def-block ddef_block"><div class="ddef_h"><div class="def ddef_d db">to kick a zorpball'
                '</div></div></div>')
        d = fake_dictionary({"zorp": [page(section("cald4", block("zorp", ["verb"], us("zɔːrp"), body=body)))]})
        senses = core.full_senses("zorp", d)
        self.assertEqual([(s["pos"], s["zh"]) for s in senses], [("verb", "搞砸"), ("verb", None)])
        entries = core.number_senses([{"senses": senses}, {"senses": [{"zh": "x"}]}])
        self.assertEqual([s["n"] for e in entries for s in e["senses"]], [1, 2, 3])

    def test_ecdict_entry(self):
        e = core.ecdict_entry("glim", "n. 格利姆\n人名")
        self.assertEqual([(s["pos"], s["zh"]) for s in e["senses"]], [("n.", "格利姆"), (None, "人名")])
        self.assertIsNone(core.ecdict_entry("glim", ""))
        self.assertEqual(e["common"], {"i": 0, "example": None})             # ECDICT：第一行


# 一个虚构的词条：两条普通义项（第一条带两句例句，其中一句有注解）和一个标题带斜线的短语块
ZORP_SENSE = ('<div class="def-block ddef_block"><div class="ddef_h"><span class="epp-xref dxref B2">B2</span>'
              '<div class="def ddef_d db">to ruin <span class="trans dtrans zh">搞砸</span></div></div>'
              '<div class="def-body ddef_b">'
              '<div class="examp dexamp"><span class="eg deg">I zorped it (= ruined it).<span class="trans dtrans zh">我搞砸了。</span></span></div>'
              '<div class="examp dexamp"><span class="eg deg">Don\'t zorp the party.<span class="trans dtrans zh">别把聚会搞砸了。</span></span></div>'
              '</div></div>')
TIDY_SENSE = ('<div class="def-block ddef_block"><div class="ddef_h"><span class="epp-xref dxref A2">A2</span>'
              '<div class="def ddef_d db">to tidy <span class="trans dtrans zh">收拾</span></div></div></div>')


def phrase_block(title, level, zh):
    """词条里的一个短语块（同 test_dict_sense 的 PHRASES）：等级标在标题旁边，没有等级就不写。"""
    lv = f'<span class="epp-xref dxref {level}">{level}</span>' if level else ""
    return ('<div class="pr phrase-block dphrase-block"><div class="phrase-head dphrase_h">'
            f'<span class="phrase-title dphrase-title"><b>{title}</b></span><span class="phrase-info dphrase-info">{lv}</span></div>'
            '<div class="phrase-body dphrase_b"><div class="def-block ddef_block"><div class="ddef_h">'
            f'<div class="def ddef_d db">x <span class="trans dtrans zh">{zh}</span></div></div></div></div></div>')


ZORP_BODY = ZORP_SENSE + TIDY_SENSE + phrase_block("zorp/blorp it out", "B1", "硬撑下去")


def zorp_dictionary():
    return fake_dictionary({"zorp": [page(section("cald4", block("zorp", ["verb"], us("zɔːrp"), body=ZORP_BODY)))]})


class FullEntryTest(unittest.TestCase):
    def test_a_word_gets_its_phrase_senses_and_the_most_common_sense(self):
        d = zorp_dictionary()
        out = core.full_entry("zorp", d)
        self.assertEqual([(s["zh"], s["level"], s.get("phrase")) for s in out["senses"]],
                         [("搞砸", "B2", None), ("收拾", "A2", None), ("硬撑下去", "B1", "zorp/blorp it out")])
        # 有例句的优先（所以不是 A2 的"收拾"）；听写的例句跳过带注解的那句
        self.assertEqual(out["common"], {"i": 0, "example": {"en": "Don't zorp the party.", "zh": "别把聚会搞砸了。"}})
        self.assertEqual(len(out["senses"][0]["examples"]), 1)               # 整理文件里每条义项还是只带一句
        self.assertEqual(core.full_senses("zorp", d), out["senses"])

    def test_no_common_sense_without_chinese(self):
        body = '<div class="def-block ddef_block"><div class="ddef_h"><div class="def ddef_d db">to kick</div></div></div>'
        d = fake_dictionary({"zorp": [page(section("cald4", block("zorp", ["verb"], us("zɔːrp"), body=body)))]})
        self.assertIsNone(core.full_entry("zorp", d)["common"])

    def test_a_phrasal_verb_is_its_own_unit(self):
        # 这句里是短语动词时，最常见的意思按短语动词自己的义项挑
        out = core.full_entry("zorp out", fake_dictionary({"zorp out": [PV_PAGE]}))
        self.assertEqual(([s["zh"] for s in out["senses"]], out["common"]["i"]), (["彻底搞砸"], 0))
        self.assertEqual(out["common"]["example"]["en"], "We zorped it out.")

    def test_numbering_turns_the_common_index_into_a_sense_number(self):
        entries = core.number_senses([{"senses": [{"zh": "a"}], "common": None},
                                      {"senses": [{"zh": "b"}, {"zh": "c"}], "common": {"i": 1, "example": None}}])
        self.assertEqual(entries[1]["common"], {"n": 3, "example": None})

    def test_pull_entries_carry_the_common_sense(self):
        (e,) = core.pull_entries("zorp", zorp_dictionary())
        self.assertEqual((e["headword"], e["common"]["i"], len(e["senses"])), ("zorp", 0, 3))

    def test_the_popup_still_has_no_phrase_senses(self):
        (e,) = core.lookup("zorp", zorp_dictionary())
        self.assertEqual([s["zh"] for s in e["senses"]], ["搞砸", "收拾"])


def pv_page(title, level, zh):
    """一个虚构的短语动词页（同 test_dict_sense 的 PHRASAL）：等级标在义项上。"""
    lv = f'<span class="epp-xref dxref {level}">{level}</span>' if level else ""
    return ('<div class="pr dictionary" data-id="cald4"><div class="pr relativDiv"><div class="pv-block">'
            f'<div class="di-title"><h2 class="headword tw-bw dhw dpos-h_hw "><b>{title}</b></h2></div>'
            '<span class="di-info"><div class="pos-header dpos-h"><span class="pos dpos">phrasal verb</span></div></span>'
            '<span class="pv-body dpv-body"><div class="pr dsense "><div class="sense-body dsense_b">'
            f'<div class="def-block ddef_block "><div class="ddef_h">{lv}<div class="def ddef_d db">x '
            f'<span class="trans dtrans zh">{zh}</span></div></div></div></div></div></span></div></div></div>')


XREF_ZORP = ('<div class="xref phrasal_verbs hax"><div class="lcs">'
             '<div class="item"><a href="entry://zorp-out"><span class="x-h dx-h">zorp out</span></a></div>'
             '<div class="item"><a href="entry://zorp-up"><span class="x-h dx-h">zorp <span class="obj">something</span> up</span></a></div>'
             '</div></div>')


class MorePhrasesTest(unittest.TestCase):
    def setUp(self):
        body = (ZORP_SENSE + phrase_block("zorp/blorp it out", "B1", "硬撑下去") + phrase_block("zorp around", "A2", "瞎忙")
                + phrase_block("zorp it", None, "算了"))
        self.d = fake_dictionary({
            "zorp": [page(section("cald4", block("zorp", ["verb"], us("zɔːrp"), body=body), XREF_ZORP))],
            "zorp-out": [pv_page("zorp out", "A2", "退出")],
            "zorp-up": [pv_page("zorp something up", "C1", "弄乱")]})

    def test_leveled_phrases_and_phrasal_verbs_lowest_level_first_at_most_two(self):
        self.assertEqual(core.more_phrases("zorp", self.d), [
            {"hw": "zorp around", "pos": "verb", "level": "A2", "zh": "瞎忙"},
            {"hw": "zorp out", "pos": "phrasal verb", "level": "A2", "zh": "退出"}])

    def test_the_phrase_used_in_the_line_is_not_listed_again(self):
        self.assertEqual([m["hw"] for m in core.more_phrases("zorp", self.d, skip="Zorp Around")],
                         ["zorp out", "zorp/blorp it out"])

    def test_nothing_for_a_phrase_headword_or_without_a_dictionary(self):
        self.assertEqual(core.more_phrases("zorp out", self.d), [])
        self.assertEqual(core.more_phrases("zorp", None), [])


if __name__ == "__main__":
    unittest.main()
