"""movie.py 整理命令（pull、lookup、build）的单测：临时目录当项目根目录，剧名、台词、中文字幕、词典、词频都是
虚构的。词典用假的替身，不开真的剑桥词典；字幕已经"导出"好，不调用 ffmpeg。"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import dict_ipa  # noqa: E402
import movie  # noqa: E402
import tutor  # noqa: E402
from test_dict_ipa import block, page, section, us  # noqa: E402
from test_movie_core import TempDirTest, entry  # noqa: E402

SHOW = "Blorp Show"
NOW = datetime(2026, 11, 13, 21, 30, 5)
EN1 = ("1\n00:00:01,000 --> 00:00:03,000\n<i>We just zorped</i>\n\n"
       "2\n00:00:03,100 --> 00:00:05,000\nthe whole thing, Fred.\n\n"
       "3\n00:00:06,000 --> 00:00:07,000\n[DOOR BLORPS]\n\n"
       "4\n00:00:08,000 --> 00:00:10,000\nGLIM: Did you blorp the zib?\n\n"
       "5\n00:00:10,500 --> 00:00:12,000\n- Kind of. - Snarf off!\n")
ZH1 = ("1\n00:00:01,000 --> 00:00:05,000\n我们把整件事搞砸了，弗雷德\n\n"
       "2\n00:00:08,000 --> 00:00:10,000\n你打扰兹布了吗\n\n"
       "3\n00:00:08,200 --> 00:00:09,800\n[兹布是一种虚构的动物]\n\n"
       "4\n00:00:10,500 --> 00:00:12,000\n算是吧 走开\n")
EN2 = ("1\n00:00:01,000 --> 00:00:02,000\nStop zorping around.\n\n"
       "2\n00:00:03,000 --> 00:00:04,000\nHe zorps every day.\n\n"
       "3\n00:00:05,000 --> 00:00:06,000\nKind of weird.\n")
ZH2 = "1\n00:00:01,000 --> 00:00:06,000\n别瞎折腾了\n"
ECDICT = ("word,phonetic,definition,translation,pos,collins,oxford,tag,bnc,frq,exchange,detail,audio\n"
          'zorp,,,v. 搞砸,,,,,,500,p:zorped/d:zorped/i:zorping/3:zorps,,\n'
          'blorp,,,v. 打扰,,,,,,800,3:blorps,,\n'
          'glim,,,n. 格利姆（虚构的名字）,,,,,,,,,\n')
SUBTLEX = ("Word\tFREQcount\tCDcount\tFREQlow\tCdlow\tSUBTLWF\tLg10WF\tSUBTLCD\tLg10CD\n"
           "zorp\t510\t40\t500\t39\t10.00\t2.7\t0.48\t1.6\n"
           "zorped\t51\t5\t51\t5\t1.00\t1.7\t0.06\t0.7\n"
           "Fred\t2000\t300\t0\t0\t39.20\t3.3\t3.58\t2.4\n")


def phrase_page(title, zh, pos="idiom"):
    """虚构的短语页（照真实的 idiom-block 写）：外层 pr idiom-block，里层 idiom-block，词头在 h2 里。"""
    body = (f'<div class="pr dsense dsense-noh"><div class="sense-body dsense_b"><div class="def-block ddef_block ">'
            f'<div class="ddef_h"><div class="def ddef_d db">used when not exact: <span class="trans dtrans zh">{zh}</span>'
            f'</div></div><div class="def-body ddef_b"><div class="examp dexamp"><span class="eg deg">It was kind of odd.'
            f'<span class="trans dtrans zh">有点怪。</span></span></div></div></div></div></div>')
    return page(section("cald4", f'<div class="pr idiom-block"><div class="idiom-block"><div class="di-title">'
                                 f'<h2 class="headword tw-bw dhw dpos-h_hw "><b>{title}</b></h2></div>'
                                 f'<span class="di-info"><span class="pos dpos">{pos}</span></span>'
                                 f'<span class="idiom-body didiom-body">{body}</span></div></div>'))


class FakeDictionary:
    """假的剑桥词典：pages 同 dict_ipa.Dictionary.pages，lookup 用 dict_ipa 从这些页里取美式音标。"""

    def __init__(self, pages):
        self._pages = pages

    def pages(self, word):
        return self._pages.get(" ".join(word.lower().split()), [])

    def lookup(self, word):
        out = {}
        for p in self.pages(word):
            for pos, reading in dict_ipa.us_ipa_from_entry(p, word=" ".join(word.lower().split())):
                out.setdefault(pos, []).append(reading)
        return out


DICTIONARY = FakeDictionary({
    "zorp": [entry("zorp", "verb", "zɔːrp", ["搞砸", "弄坏"])],
    "blorp": [entry("blorp", "verb", "blɔːrp", ["打扰；烦扰"])],
    "kind": [entry("kind", "adjective", "kaɪnd", ["善良的"])],
    "of": [entry("of", "preposition", "əv", ["……的"])],
    "kind of": [phrase_page("kind of", "有点儿")],
    "snarf": [page(section("cald4", block("snarf", ["verb"], us("snɑːrf"))))],   # 有词条，但义项没有中文
})


def click(word, cue, ep="S01E01", n=1):
    return {"v": 1, "id": f"{ep}-{word}-{n}", "ts": f"2026-11-12T20:00:0{n}+08:00", "file": f"{SHOW} {ep}.mkv",
            "show": SHOW, "ep": ep, "word": word, "alt": None, "offset": 1, "cue": cue}


CLICKS = [click("zorped", "<i>We just zorped</i>"), click("zorped", "<i>We just zorped</i>", n=2),
          click("Fred", "the whole thing, Fred."), click("BLORPS", "[DOOR BLORPS]"),
          click("GLIM", "GLIM: Did you blorp the zib?"), click("blorp", "GLIM: Did you blorp the zib?"),
          click("Kind", "- Kind of. - Snarf off!"), click("Snarf", "- Kind of. - Snarf off!"),
          click("nope", "Not in these subtitles."), click("zorping", "Stop zorping around.", ep="S01E02")]


class SortTestCase(TempDirTest):
    """一个虚构的项目根目录：点词记录、两集导出好的字幕、ECDICT、SUBTLEX-US、NGSL。"""

    def setUp(self):
        super().setUp()
        lines = [json.dumps(c, ensure_ascii=False) for c in CLICKS] + ['{"v": 1, "cue": "half a line']
        self.write("movie/clicks.jsonl", "\n".join(lines) + "\n")
        for ep, en, zh in (("S01E01", EN1, ZH1), ("S01E02", EN2, ZH2)):
            self.write(f"movie/subs/blorp-show/{ep}.en.srt", en)
            self.write(f"movie/subs/blorp-show/{ep}.zh.srt", zh)
        self.write("book/ecdict.csv", ECDICT)
        self.write("book/subtlex-us/SUBTLEXus74286wordstextversion.txt", SUBTLEX)
        self.write("wordlists/ngsl-1.2.csv", "Lemma,SFI Rank\nkind,1\nblorp,2\n")
        self.write("wordlists/ngsl-spoken-1.2.csv", "Lemma,Rank\nkind,40\n")

    def call(self, *argv, **kwargs):
        """运行一条命令：返回结果，并确认 stdout 上正好是这一行 JSON。"""
        if argv[0] in ("pull", "lookup", "build"):
            kwargs.setdefault("open_dictionary", lambda root: DICTIONARY)
            kwargs.setdefault("now", NOW)
        buf = io.StringIO()
        with redirect_stdout(buf):
            out = movie.main(list(argv), root=self.root, **kwargs)
        lines = buf.getvalue().splitlines()
        self.assertEqual(len(lines), 1, buf.getvalue())
        self.assertEqual(json.loads(lines[0]), out)
        return out

    def read(self, rel):
        with open(os.path.join(self.root, rel), encoding="utf-8") as f:
            return json.load(f)

    def tutor(self, *argv):
        return tutor.run(list(argv), home=self.root, now=datetime(2026, 11, 13, 21, 0))

    @staticmethod
    def n_of(items, word):
        return items[word]["n"]

    def pulled(self, *args):
        out = self.call("pull", *args)
        return out, {it["word"]: it for it in self.read(out["file"])["items"]}


class PullTest(SortTestCase):
    def test_earliest_episode_grouped_by_cue_and_word(self):
        out, items = self.pulled()
        self.assertEqual((out["ep"], out["items"], out["clicks"], out["unmatched"], out["more"], out["skipped_lines"]),
                         ("S01E01", 8, 9, 1, ["S01E02"], 1))
        self.assertEqual(out["file"], "inbox/movie-pull-S01E01-20261113-213005.json")
        self.assertEqual((items["zorped"]["count"], items["zorped"]["clicks"]), (2, ["S01E01-zorped-1", "S01E01-zorped-2"]))
        self.assertEqual([it["n"] for it in items.values()], list(range(1, 9)))

    def test_a_badly_aligned_episode_is_reported_but_still_pulled(self):
        out, _ = self.pulled()
        self.assertEqual(out["zh_cover"], 0.6)                        # 5 条英文里 3 条的重叠比到 0.5
        self.assertTrue(any("60%" in w for w in out["warn"]))

    def test_scene_lines_are_cleaned_and_the_sentence_takes_its_chinese_by_time(self):
        _, items = self.pulled()
        z = items["zorped"]
        self.assertEqual((z["match"], z["cue"]["en"], z["cue"]["raw"]), ("ok", "We just zorped", "We just zorped"))
        self.assertEqual((z["sentence"]["en"], z["sentence"]["zh"], z["sentence"]["words"]),
                         ("We just zorped the whole thing, Fred.", "我们把整件事搞砸了，弗雷德", 7))
        self.assertEqual(z["next"]["en"], "Did you blorp the zib?")       # 跳过只有声音说明的那一条
        g = items["GLIM"]                                               # 点的就是说话人标签：标签留着
        self.assertEqual((g["cue"]["en"], g["cue"]["raw"], g["cue"]["zh"], g["cue"]["notes"]),
                         ("GLIM: Did you blorp the zib?", "GLIM: Did you blorp the zib?", "你打扰兹布了吗", "[兹布是一种虚构的动物]"))
        self.assertEqual(items["blorp"]["cue"]["en"], "Did you blorp the zib?")
        self.assertEqual(g["prev"]["en"], "We just zorped the whole thing, Fred.")

    def test_entries_have_numbered_senses_and_subtlex_but_no_season(self):
        out, items = self.pulled()
        (e,) = items["zorped"]["entries"]
        self.assertEqual((e["headword"], e["ipa"], e["src"]), ("zorp", "zɔːrp", "cambridge"))
        self.assertEqual([(s["n"], s["zh"]) for s in e["senses"]], [(1, "搞砸"), (2, "弄坏")])
        self.assertNotIn("season", e)
        self.assertEqual((e["subtlex"]["per_million"], e["subtlex"]["forms"]), (11.0, ["zorp", "zorped"]))
        self.assertNotIn("lemma", self.read(out["file"]))

    def test_entries_carry_the_most_common_sense(self):
        _, items = self.pulled()
        (e,) = items["zorped"]["entries"]
        self.assertEqual(e["common"], {"n": 1, "example": None})     # 假词典的义项没有例句
        self.assertEqual(items["GLIM"]["entries"][0]["common"], {"n": 1, "example": None})


    def test_flags_for_names_sounds_speakers_and_word_lists(self):
        _, items = self.pulled()
        flags = {w: it["flags"] for w, it in items.items()}
        self.assertTrue(flags["Fred"]["cap_mid"])
        self.assertEqual((flags["BLORPS"]["upper"], flags["BLORPS"]["in_brackets"]), (True, True))
        self.assertEqual((flags["GLIM"]["speaker"], flags["GLIM"]["upper"]), (True, True))
        self.assertFalse(flags["Kind"]["cap_mid"])                        # 对话破折号后面的第一个词
        self.assertEqual((flags["Kind"]["ngsl"], flags["Kind"]["spoken"]), (1, True))
        self.assertEqual(flags["blorp"]["same_as"], [self.n_of(items, "BLORPS")])   # BLORPS 也是 blorp
        self.assertEqual(items["Fred"]["subtlex"]["lower_pct"], 0)

    def test_ecdict_when_cambridge_has_nothing(self):
        _, items = self.pulled()
        self.assertEqual([(e["headword"], e["src"], e["senses"][0]["zh"]) for e in items["GLIM"]["entries"]],
                         [("glim", "ecdict", "格利姆（虚构的名字）")])
        self.assertEqual(items["Fred"]["entries"], [])
        self.assertNotIn("season", items["Fred"])

    def test_unmatched_cue_keeps_the_line_as_clicked(self):
        _, items = self.pulled()
        self.assertEqual((items["nope"]["match"], items["nope"]["sentence"], items["nope"]["cue"]),
                         ("unmatched", None, {"en": "Not in these subtitles.", "raw": "Not in these subtitles.",
                                              "unclear": []}))

    def test_existing_cards_are_flagged(self):
        card = {"word": "zorp out", "surface": "zorp", "pos": "phrasal verb", "level": "know",
                "sense": {"zh": "搞砸", "en": None, "gw": None, "cefr": None, "src": "model"},
                "example": {"en": "Zorp it out.", "zh": None}, "accept_zh": ["搞砸"], "ipa_us": None,
                "origin": {"show": SHOW, "ep": "S01E09", "t": 1.0}}
        self.write("inbox/a.json", json.dumps({"batch": "madd-x", "show": SHOW, "ep": "S01E09", "items": [
            {"key": "k-x", "clicks": [], "decision": "learn", "card": card}]}))
        self.tutor("add-movie", os.path.join(self.root, "inbox", "a.json"))
        _, items = self.pulled()
        self.assertEqual([c["id"] for c in items["zorped"]["flags"]["movie_cards"]], ["MV.zorp-out"])
        self.assertEqual(items["Kind"]["flags"]["movie_cards"], [])

    def test_decided_clicks_are_left_out_and_all_brings_them_back(self):
        out, items = self.pulled()
        self.write("inbox/a.json", json.dumps({"batch": "madd-1", "show": SHOW, "ep": "S01E01", "items": [
            {"key": items["zorped"]["key"], "clicks": [], "decision": "skip"}]}))
        self.tutor("add-movie", os.path.join(self.root, "inbox", "a.json"))
        out, items = self.pulled()
        self.assertNotIn("zorped", items)
        out, items = self.pulled("1", "--all")
        self.assertEqual(items["zorped"]["prior"], {"decision": "skip", "card": None})

    def test_episode_argument(self):
        out, items = self.pulled("2")
        self.assertEqual((out["ep"], list(items)), ("S01E02", ["zorping"]))
        self.assertFalse(self.call("pull", "9")["ok"])
        self.assertFalse(self.call("pull", "1", "2")["ok"])

    def test_nothing_left(self):
        os.remove(os.path.join(self.root, "movie", "clicks.jsonl"))
        self.assertEqual(self.call("pull")["items"], 0)


class LookupTest(SortTestCase):
    def test_phrase_page(self):
        out = self.call("lookup", "kind  of")
        self.assertEqual((out["file"], out["entries"], out["senses"], out["src"]),
                         ("inbox/movie-lookup-kind-of.json", ["kind of"], 1, ["cambridge"]))
        (e,) = self.read(out["file"])["entries"]
        self.assertEqual((e["ipa"], e["senses"][0]["n"], e["senses"][0]["zh"], e["senses"][0]["pos"]),
                         ("kaɪnd əv", 1, "有点儿", "idiom"))

    def test_a_phrase_lookup_has_its_own_most_common_sense(self):
        (e,) = self.read(self.call("lookup", "kind of")["file"])["entries"]
        self.assertEqual(e["common"], {"n": 1, "example": {"en": "It was kind of odd.", "zh": "有点怪。"}})

    def test_word_and_ecdict_and_nothing(self):
        self.assertEqual(self.call("lookup", "zorped")["entries"], ["zorp"])
        self.assertEqual(self.call("lookup", "glim")["src"], ["ecdict"])
        self.assertFalse(self.call("lookup", "qwxz")["ok"])
        self.assertFalse(self.call("lookup")["ok"])


class FreqGoneTest(SortTestCase):
    def test_freq_is_no_longer_a_command(self):
        out = self.call("freq", "zorp")
        self.assertFalse(out["ok"])
        self.assertNotIn("freq", out["msg"])


class BuildTest(SortTestCase):
    def setUp(self):
        super().setUp()
        self.pull_file = self.call("pull")["file"]
        self.items = {it["word"]: it for it in self.read(self.pull_file)["items"]}

    def decide(self, items, name="inbox/movie-decide-S01E01-test.json"):
        rest = [{"n": it["n"], "decision": "skip"} for w, it in self.items.items()
                if it["n"] not in {d["n"] for d in items}]
        self.write(name, json.dumps({"pull": self.pull_file, "items": items + rest}, ensure_ascii=False))
        return self.call("build", name)

    def n(self, word):
        return self.items[word]["n"]

    def built(self, out):
        return {row["word"]: row for row in self.read(out["file"])["items"]}

    def test_cards_copy_the_dictionary_and_the_subtitles(self):
        out = self.decide([{"n": self.n("zorped"), "decision": "learn", "level": "say", "sense": 1}])
        self.assertEqual((out["ok"], out["learn"], out["skip"], out["batch"]), (True, 1, 7, "madd-S01E01-20261113-213005"))
        row = self.built(out)["zorped"]
        self.assertEqual((row["ref"], row["clicks"], row["key"]), (self.n("zorped"), ["S01E01-zorped-1", "S01E01-zorped-2"],
                                                                  self.items["zorped"]["key"]))
        self.assertEqual(row["card"], {
            "word": "zorp", "surface": "zorped", "pos": "verb", "level": "say",
            "sense": {"zh": "搞砸", "en": "meaning 0", "gw": None, "cefr": None, "src": "cambridge"},
            "example": {"en": "We just zorped the whole thing, Fred.", "zh": "我们把整件事搞砸了，弗雷德", "src": "line"},
            "accept_zh": ["搞砸"], "ipa_us": "zɔːrp", "origin": {"show": SHOW, "ep": "S01E01", "t": 1.0},
            "prev_zh": None, "more": []})

    def test_span_cue_splits_accept_and_bracketed_words_keep_the_raw_line(self):
        out = self.decide([{"n": self.n("blorp"), "decision": "learn", "level": "know", "sense": 1, "span": "cue"},
                           {"n": self.n("BLORPS"), "decision": "learn", "level": "know", "sense": 1}])
        rows = self.built(out)
        self.assertEqual((rows["blorp"]["card"]["accept_zh"], rows["blorp"]["card"]["example"]),
                         (["打扰", "烦扰"], {"en": "Did you blorp the zib?", "zh": "你打扰兹布了吗", "src": "line"}))
        self.assertEqual(rows["BLORPS"]["card"]["example"]["en"], "[DOOR BLORPS]")

    def test_gloss_and_a_phrase_from_lookup(self):
        lookup = self.call("lookup", "kind of")["file"]
        out = self.decide([
            {"n": self.n("Fred"), "decision": "learn", "level": "know", "headword": "Fred",
             "gloss": {"zh": "弗雷德（人名）", "pos": "noun", "accept_zh": ["弗雷德"]}},
            {"n": self.n("Kind"), "decision": "learn", "level": "say", "headword": "kind of", "lookup": lookup,
             "sense": 1}])
        rows = self.built(out)
        self.assertEqual((rows["Fred"]["card"]["sense"]["src"], rows["Fred"]["card"]["ipa_us"]), ("model", None))
        kind = rows["Kind"]["card"]
        self.assertEqual((kind["word"], kind["surface"], kind["pos"], kind["sense"]["zh"], kind["ipa_us"]),
                         ("kind of", "Kind", "idiom", "有点儿", "kaɪnd əv"))

    def test_links_to_an_existing_card_or_to_a_card_in_the_same_file(self):
        out = self.decide([{"n": self.n("blorp"), "decision": "learn", "level": "know", "sense": 1},
                           {"n": self.n("BLORPS"), "decision": "link", "link": self.n("blorp")},
                           {"n": self.n("GLIM"), "decision": "junk", "reason": "人名"}])
        rows = self.built(out)
        self.assertEqual((rows["BLORPS"].get("link_ref"), rows["GLIM"]["reason"]), (self.n("blorp"), "人名"))
        self.assertEqual(self.tutor("add-movie", os.path.join(self.root, out["file"]))["cards"], ["MV.blorp"])
        self.assertEqual(self.tutor("movie", "seen")["keys"][self.items["BLORPS"]["key"]]["card"], "MV.blorp")

    def test_every_problem_is_listed_and_no_file_is_written(self):
        name = "inbox/movie-decide-bad.json"
        self.write(name, json.dumps({"pull": self.pull_file, "items": [
            {"n": self.n("zorped"), "decision": "learn", "level": "say", "sense": 9},
            {"n": self.n("Snarf"), "decision": "learn", "level": "say", "sense": 1},
            {"n": self.n("Fred"), "decision": "learn", "level": "know",
             "gloss": {"zh": "弗雷德", "pos": "noun", "accept_zh": []}},
            {"n": self.n("blorp"), "decision": "learn", "sense": 1},
            {"n": self.n("GLIM"), "decision": "junk"},
            {"n": self.n("BLORPS"), "decision": "link", "link": "MV.nothere"},
            {"n": 99, "decision": "skip"}]}))
        out = self.call("build", name)
        self.assertFalse(out["ok"])
        self.assertEqual(len(out["problems"]), 9)       # 7 处写错，加 Kind、nope 两条没有决定
        self.assertFalse(any(f.startswith("movie-add") for f in os.listdir(os.path.join(self.root, "inbox"))))

    def test_a_decided_learn_cannot_be_changed(self):
        out = self.decide([{"n": self.n("zorped"), "decision": "learn", "level": "say", "sense": 1}])
        self.tutor("add-movie", os.path.join(self.root, out["file"]))
        pulled = self.call("pull", "1", "--all")["file"]
        self.write("inbox/d2.json", json.dumps({"pull": pulled, "items": [
            {"n": next(it["n"] for it in self.read(pulled)["items"] if it["word"] == "zorped"), "decision": "skip"}]}))
        out = self.call("build", "inbox/d2.json")
        self.assertIn("MV.zorp", out["problems"][0])

    def test_end_to_end_into_tutor(self):
        out = self.decide([{"n": self.n("zorped"), "decision": "learn", "level": "say", "sense": 1}])
        self.tutor("add-movie", os.path.join(self.root, out["file"]))
        card = self.tutor("movie", "new")["words"][0]
        self.assertEqual((card["id"], card["surface"], card["ipa"], card["example"]["zh"]),
                         ("MV.zorp", "zorped", "zɔːrp", "我们把整件事搞砸了，弗雷德"))
        self.assertEqual(self.tutor("movie")["unsorted"], [{"show": SHOW, "ep": "S01E02", "words": 1, "clicks": 1}])
        self.assertEqual(self.call("pull")["ep"], "S01E02")


def sense_html(zh, level=None, examples=()):
    lv = f'<span class="epp-xref dxref {level}">{level}</span>' if level else ""
    egs = "".join(f'<div class="examp dexamp"><span class="eg deg">{en}<span class="trans dtrans zh">{ezh}</span></span></div>'
                  for en, ezh in examples)
    return (f'<div class="def-block ddef_block"><div class="ddef_h">{lv}<div class="def ddef_d db">meaning '
            f'<span class="trans dtrans zh">{zh}</span></div></div><div class="def-body ddef_b">{egs}</div></div>')


def phrase_html(title, zh, level=None):
    lv = f'<span class="epp-xref dxref {level}">{level}</span>' if level else ""
    return ('<div class="pr phrase-block dphrase-block"><div class="phrase-head dphrase_h">'
            f'<span class="phrase-title dphrase-title"><b>{title}</b></span><span class="phrase-info dphrase-info">{lv}</span></div>'
            f'<div class="phrase-body dphrase_b">{sense_html(zh)}</div></div>')


# zorp 的最常见意思是"糊弄"（有例句），台词里是"搞砸"，还用到了固定搭配 zorp/blorp the whole thing
RICH = FakeDictionary({**DICTIONARY._pages, "zorp": [page(section("cald4", block("zorp", ["verb"], us("zɔːrp"), body=(
    sense_html("糊弄", "B1", [("Don't zorp the party.", "别糊弄聚会。")]) + sense_html("搞砸")
    + phrase_html("zorp/blorp the whole thing", "全搞砸") + phrase_html("zorp around", "瞎忙", "A2")))))]})


class CommonSenseBuildTest(SortTestCase):
    """最常见的意思、念哪句、这句里的用法、固定搭配。"""

    def setUp(self):
        super().setUp()
        self.pull_file = self.call("pull", open_dictionary=lambda root: RICH)["file"]
        self.items = {it["word"]: it for it in self.read(self.pull_file)["items"]}

    def build(self, *decisions):
        done = {d["n"] for d in decisions}
        rest = [{"n": it["n"], "decision": "skip"} for it in self.items.values() if it["n"] not in done]
        self.write("inbox/d.json", json.dumps({"pull": self.pull_file, "items": list(decisions) + rest}, ensure_ascii=False))
        return self.call("build", "inbox/d.json", open_dictionary=lambda root: RICH)

    def card(self, out, word):
        return next(r["card"] for r in self.read(out["file"])["items"] if r["word"] == word)

    def test_the_pull_file_marks_the_most_common_sense(self):
        (e,) = self.items["zorped"]["entries"]
        self.assertEqual(e["common"]["n"], 1)
        self.assertEqual(e["common"]["example"], {"en": "Don't zorp the party.", "zh": "别糊弄聚会。"})
        self.assertEqual(e["senses"][2]["phrase"], "zorp/blorp the whole thing")

    def test_learning_the_common_sense_reads_the_dictionary_example_and_keeps_the_line(self):
        n = self.items["zorped"]["n"]
        out = self.build({"n": n, "decision": "learn", "level": "know", "sense": 1, "example": "dict",
                          "usage": {"sense": 2}, "phrase": {"sense": 3, "as": "zorped the whole thing"}})
        self.assertEqual(self.card(out, "zorped"), {
            "word": "zorp", "surface": "zorped", "pos": "verb", "level": "know",
            "sense": {"zh": "糊弄", "en": "meaning", "gw": None, "cefr": "B1", "src": "cambridge"},
            "example": {"en": "Don't zorp the party.", "zh": "别糊弄聚会。", "src": "cambridge"},
            "line": {"en": "We just zorped the whole thing, Fred.", "zh": "我们把整件事搞砸了，弗雷德"},
            "usage": {"zh": "搞砸", "en": "meaning", "gw": None, "cefr": None, "src": "cambridge"},
            "phrase": {"hw": "zorp/blorp the whole thing", "zh": "全搞砸", "cefr": None, "src": "cambridge",
                       "as": "zorped the whole thing"},
            "more": [{"hw": "zorp around", "pos": "verb", "level": "A2", "zh": "瞎忙"}],
            "accept_zh": ["糊弄"], "ipa_us": "zɔːrp", "origin": {"show": SHOW, "ep": "S01E01", "t": 1.0}})
        self.assertEqual(self.tutor("add-movie", os.path.join(self.root, out["file"]))["cards"], ["MV.zorp"])

    def test_a_line_card_carries_the_chinese_of_the_line_before(self):
        out = self.build({"n": self.items["blorp"]["n"], "decision": "learn", "level": "know", "sense": 1})
        card = self.card(out, "blorp")
        self.assertEqual((card["example"]["src"], card["prev_zh"]), ("line", "我们把整件事搞砸了，弗雷德"))
        self.assertNotIn("line", card)

    def test_the_rules_are_checked(self):
        n, b = self.items["zorped"]["n"], self.items["blorp"]["n"]
        cases = [
            {"n": n, "decision": "learn", "level": "know", "sense": 2, "example": "dict"},          # 不是最常见的意思
            {"n": n, "decision": "learn", "level": "know", "sense": 1, "usage": {"sense": 2}},      # 念台词不写 usage
            {"n": n, "decision": "learn", "level": "know", "sense": 2, "phrase": {"sense": 3, "as": "nope"}},
            {"n": n, "decision": "learn", "level": "know", "sense": 2, "phrase": {"sense": 1, "as": "zorped"}},  # 不是短语
            {"n": n, "decision": "learn", "level": "know", "sense": 2, "example": "both"},
            {"n": b, "decision": "learn", "level": "know", "sense": 1, "example": "dict"},          # 最常见的意思没有例句
            {"n": self.items["Fred"]["n"], "decision": "learn", "level": "know",
             "gloss": {"zh": "弗雷德", "accept_zh": ["弗雷德"]}},                                      # gloss 要写词性
        ]
        for i, d in enumerate(cases):
            out = self.build(d)
            self.assertFalse(out["ok"], i)
            self.assertEqual(len(out["problems"]), 1, (i, out["problems"]))


class HyphenPullTest(SortTestCase):
    """字幕把破折号写成不带空格的横线（nutrients-some），LLPlayer 把整块当成一个词。"""

    def setUp(self):
        super().setUp()
        cue = "We keep the zorps-some sort of thing."
        self.write("movie/subs/blorp-show/S01E03.en.srt", f"1\n00:00:01,000 --> 00:00:03,000\n{cue}\n")
        self.write("movie/subs/blorp-show/S01E03.zh.srt", "1\n00:00:01,000 --> 00:00:03,000\n我们留着那些小玩意\n")
        with open(os.path.join(self.root, "movie", "clicks.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(click("zorps-some", cue, ep="S01E03"), ensure_ascii=False) + "\n")

    def test_the_halves_are_looked_up_and_the_card_uses_the_half_that_was_learned(self):
        out, items = self.pulled("S01E03")
        it = items["zorps-some"]
        self.assertEqual([(e["headword"], e.get("part")) for e in it["entries"]], [("zorp", "zorps")])
        n = it["entries"][0]["senses"][0]["n"]
        self.write("inbox/movie-decide-S01E03-test.json", json.dumps(
            {"pull": out["file"], "items": [{"n": it["n"], "decision": "learn", "level": "say", "sense": n}]}))
        built = self.read(self.call("build", "inbox/movie-decide-S01E03-test.json")["file"])
        card = built["items"][0]["card"]
        self.assertEqual((card["word"], card["surface"], card["example"]["en"]),
                         ("zorp", "zorps", "We keep the zorps-some sort of thing."))


class EditBuildTest(SortTestCase):
    """改卡：build 认决定文件里的 edits（设计第 8 节）。"""

    def setUp(self):
        super().setUp()
        pull = self.call("pull")["file"]
        items = {it["word"]: it for it in self.read(pull)["items"]}
        decide = [{"n": it["n"], "decision": "skip"} for w, it in items.items() if w not in ("Kind", "zorped")]
        decide += [{"n": items["Kind"]["n"], "decision": "learn", "level": "know", "sense": 1},
                   {"n": items["zorped"]["n"], "decision": "learn", "level": "say", "sense": 1}]
        self.write("inbox/d.json", json.dumps({"pull": pull, "items": decide}))
        self.tutor("add-movie", os.path.join(self.root, self.call("build", "inbox/d.json")["file"]))

    def edit(self, *edits, **kw):
        self.write("inbox/e.json", json.dumps({"edits": list(edits)}, ensure_ascii=False))
        return self.call("build", "inbox/e.json", **kw)

    def card(self, cid):
        return next(w for w in self.tutor("movie", "new", "--more", "9")["words"] if w["id"] == cid)

    def test_a_phrase_sense_from_lookup_changes_the_headword_too(self):
        lookup = self.call("lookup", "kind of")["file"]
        out = self.edit({"edit": "MV.kind", "lookup": lookup, "sense": 1})
        self.assertEqual((out["ok"], out["edit"], out["learn"], out["batch"]), (True, 1, 0, "medit-20261113-213005"))
        (edit,) = self.read(out["file"])["edits"]
        self.assertEqual(edit, {"id": "MV.kind", "card": {
            "sense": {"zh": "有点儿", "en": "used when not exact", "gw": None, "cefr": None, "src": "cambridge"},
            "accept_zh": ["有点儿"], "word": "kind of", "ipa_us": "kaɪnd əv", "pos": "idiom",
            "prev_zh": "你打扰兹布了吗", "more": []}})
        before = self.card("MV.kind")
        self.tutor("add-movie", os.path.join(self.root, out["file"]))
        after = self.card("MV.kind")
        self.assertEqual((after["word"], after["sense"]["zh"], after["example"]), ("kind of", "有点儿", before["example"]))

    def test_a_gloss_only_changes_the_meaning(self):
        out = self.edit({"edit": "MV.zorp", "gloss": {"zh": "糊弄过去", "accept_zh": ["糊弄"]}})
        (edit,) = self.read(out["file"])["edits"]
        self.assertEqual(edit["card"], {"sense": {"zh": "糊弄过去", "en": None, "gw": None, "cefr": None, "src": "model"},
                                        "accept_zh": ["糊弄"], "prev_zh": None, "more": []})

    def test_span_takes_the_line_again_from_the_subtitles(self):
        self.assertEqual(self.card("MV.zorp")["example"]["en"], "We just zorped the whole thing, Fred.")
        out = self.edit({"edit": "MV.zorp", "gloss": {"zh": "搞砸", "accept_zh": ["搞砸"]}, "span": "cue"})
        (edit,) = self.read(out["file"])["edits"]
        self.assertEqual(edit["card"]["example"], {"en": "We just zorped", "zh": "我们把整件事搞砸了，弗雷德", "src": "line"})

    def test_problems_are_listed_and_no_file_is_written(self):
        out = self.edit({"edit": "MV.nothere", "gloss": {"zh": "x", "accept_zh": ["x"]}},
                        {"edit": "MV.zorp", "sense": 1},
                        {"edit": "MV.zorp", "lookup": self.call("lookup", "zorp")["file"], "sense": 7},
                        {"edit": "MV.zorp", "gloss": {"zh": "x", "accept_zh": ["x"]}, "span": "all"})
        self.assertEqual((out["ok"], len(out["problems"])), (False, 4))
        self.assertFalse(any(f.startswith("movie-add-edit") for f in os.listdir(os.path.join(self.root, "inbox"))))

    def old_card(self):
        """11-16 建的卡：example 没有 src，没有 prev_zh、more。"""
        card = {"word": "blorp", "surface": "blorp", "pos": "verb", "level": "know",
                "sense": {"zh": "打扰；烦扰", "en": None, "gw": None, "cefr": None, "src": "cambridge"},
                "example": {"en": "Did you blorp the zib?", "zh": "你打扰兹布了吗"}, "accept_zh": ["打扰"],
                "ipa_us": "blɔːrp", "origin": {"show": SHOW, "ep": "S01E01", "t": 8.0}}
        self.write("inbox/old.json", json.dumps({"batch": "madd-old", "show": SHOW, "ep": "S01E01", "items": [
            {"key": "k-old", "clicks": [], "decision": "learn", "card": card}]}, ensure_ascii=False))
        self.tutor("add-movie", os.path.join(self.root, "inbox", "old.json"))

    def test_an_edit_with_nothing_else_brings_an_old_card_up_to_date(self):
        self.old_card()
        out = self.edit({"edit": "MV.blorp"})
        (edit,) = self.read(out["file"])["edits"]
        self.assertEqual(edit["card"], {"example": {"en": "Did you blorp the zib?", "zh": "你打扰兹布了吗", "src": "line"},
                                        "prev_zh": "我们把整件事搞砸了，弗雷德", "more": []})
        self.tutor("add-movie", os.path.join(self.root, out["file"]))
        card = self.card("MV.blorp")
        self.assertEqual((card["sense"]["zh"], card["example"]["src"]), ("打扰；烦扰", "line"))

    def test_switching_to_the_most_common_sense_and_its_dictionary_example(self):
        rich = lambda root: RICH  # noqa: E731
        f = self.call("lookup", "zorp", open_dictionary=rich)["file"]
        out = self.edit({"edit": "MV.zorp", "lookup": f, "sense": 1, "example": "dict", "usage": {"lookup": f, "sense": 2},
                         "phrase": {"lookup": f, "sense": 3, "as": "zorped the whole thing"}}, open_dictionary=rich)
        (edit,) = self.read(out["file"])["edits"]
        c = edit["card"]
        self.assertEqual((c["sense"]["zh"], c["example"], c["line"], c["prev_zh"]),
                         ("糊弄", {"en": "Don't zorp the party.", "zh": "别糊弄聚会。", "src": "cambridge"},
                          {"en": "We just zorped the whole thing, Fred.", "zh": "我们把整件事搞砸了，弗雷德"}, None))
        self.assertEqual((c["usage"]["zh"], c["phrase"]["hw"], [m["hw"] for m in c["more"]]),
                         ("搞砸", "zorp/blorp the whole thing", ["zorp around"]))
        self.tutor("add-movie", os.path.join(self.root, out["file"]))
        view = self.card("MV.zorp")
        self.assertEqual((view["example"]["src"], view["line"]["en"]), ("cambridge", "We just zorped the whole thing, Fred."))

    def test_edit_rules(self):
        rich = lambda root: RICH  # noqa: E731
        f = self.call("lookup", "zorp", open_dictionary=rich)["file"]
        out = self.edit({"edit": "MV.zorp", "lookup": f, "sense": 2, "example": "dict"},          # 不是最常见的意思
                        {"edit": "MV.zorp", "example": "dict"},                                    # 没换意思
                        {"edit": "MV.zorp", "usage": {"lookup": f, "sense": 2}},                   # 念台词时不能写 usage
                        {"edit": "MV.zorp", "phrase": {"lookup": f, "sense": 3, "as": "nope"}},    # as 不在台词里
                        {"edit": "MV.zorp", "example": "dict", "span": "cue", "lookup": f, "sense": 1},  # span 只管台词
                        open_dictionary=rich)
        self.assertEqual((out["ok"], len(out["problems"])), (False, 5))

    def test_decide_file_needs_a_pull_or_edits(self):
        self.write("inbox/none.json", "{}")
        self.assertFalse(self.call("build", "inbox/none.json")["ok"])


if __name__ == "__main__":
    unittest.main()
