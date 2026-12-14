"""tutor.py 的单测：剧名、台词、中文、词典内容都是虚构的。"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import tutor  # noqa: E402

SHOW = "Blorp Show"


def movie_card(word="blorp", surface=None, level="say", zh="打扰", en="Sorry to blorp you, Fred.",
               ex_zh="抱歉打扰你，弗雷德。", t=12.5, ep="S01E01", src="cambridge", show=SHOW):
    """一张虚构的词卡（tools/movie.py build 填的 card）。"""
    return {"word": word, "surface": surface or word, "pos": "verb", "level": level,
            "sense": {"zh": zh, "en": "to annoy someone", "gw": "ANNOY", "cefr": "B1", "src": src},
            "example": {"en": en, "zh": ex_zh}, "accept_zh": [zh, "烦扰"], "ipa_us": "blɔːrp",
            "origin": {"show": show, "ep": ep, "t": t}}


def dict_card(**kw):
    """念词典例句的卡：考最常见的意思，点的台词放在 line，这句里的用法放在 usage。"""
    card = movie_card(**kw)
    card.update(sense={"zh": "逗弄", "en": "to tease", "gw": None, "cefr": "B1", "src": "cambridge"}, accept_zh=["逗弄"],
                example={"en": "We blorp the cat every day.", "zh": "我们每天都逗猫。", "src": "cambridge"},
                line={"en": "Sorry to blorp you, Fred.", "zh": "抱歉打扰你，弗雷德。"},
                usage={"zh": "打扰", "en": "to annoy", "gw": None, "cefr": None, "src": "cambridge"},
                phrase={"hw": "blorp someone out", "zh": "把人烦走", "cefr": None, "src": "cambridge", "as": "blorp you"},
                more=[{"hw": "blorp around", "pos": "verb", "level": "B1", "zh": "闲逛"}])
    return card


def learn(key, ref=None, **card):
    item = {"key": key, "clicks": [f"c-{key}"], "word": card.get("surface") or card.get("word", "blorp"),
            "decision": "learn", "card": movie_card(**card)}
    if ref is not None:
        item["ref"] = ref
    return item


def click(word, cue, ep="S01E01", show=SHOW, ts="2026-11-12T20:00:00+08:00"):
    return {"v": 1, "id": f"{ep}-{word}-{ts[-14:-6]}", "ts": ts, "file": f"{show} {ep}.mkv", "show": show, "ep": ep,
            "word": word, "alt": None, "offset": 1, "cue": cue}


class TutorTestCase(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="tutor-test-")
        os.makedirs(os.path.join(self.home, "inbox"))

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def at(self, s):
        return datetime.fromisoformat(s)

    def run_cmd(self, argv, now="2026-10-16T20:00"):
        return tutor.run(argv, home=self.home, now=self.at(now))

    def write_inbox(self, name, obj, bom=False):
        path = os.path.join(self.home, "inbox", name)
        with open(path, "w", encoding="utf-8-sig" if bom else "utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        return path

    def items(self):
        return tutor.load_state(self.home).items

    def review_on(self, day, iid, ok):
        """在 day 这天记一次复习结果（batch 不经过 review 发题，只用来推排期）。"""
        return self.run_cmd(["record", f"t-{day}-{iid}", f"{iid}={1 if ok else 0}"], now=f"{day}T20:00")

    def log_path(self):
        return os.path.join(self.home, "state", "log.jsonl")


class MovieTestCase(TutorTestCase):
    def add_movie(self, items, ep="S01E01", batch="madd-1", now="2026-10-16T20:00", show=SHOW):
        path = self.write_inbox(f"{batch}.json", {"batch": batch, "show": show, "ep": ep, "items": items})
        return self.run_cmd(["add-movie", path], now=now)

    def start(self, *ids, batch="movie-s1", now="2026-10-16T20:30"):
        path = self.write_inbox(f"{batch}.json", {"batch": batch, "starts": list(ids)})
        return self.run_cmd(["record", path], now=now)

    def write_clicks(self, records, extra_lines=()):
        folder = os.path.join(self.home, "movie")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "clicks.jsonl"), "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            for line in extra_lines:
                f.write(line + "\n")

    def set_config(self, **movie):
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"movie": movie}, f)


class MovieKeyTest(unittest.TestCase):
    def test_key_ignores_tags_spacing_case_and_quotes(self):
        a = tutor.movie_key(SHOW, "S01E01", "<i>We just</i>  zorped it.", "Zorped")
        self.assertEqual(a, tutor.movie_key(SHOW, "S01E01", "We just zorped it.", "'zorped'"))

    def test_key_depends_on_episode_cue_and_word(self):
        a = tutor.movie_key(SHOW, "S01E01", "We just zorped it.", "zorped")
        self.assertNotEqual(a, tutor.movie_key(SHOW, "S01E02", "We just zorped it.", "zorped"))
        self.assertNotEqual(a, tutor.movie_key(SHOW, "S01E01", "We zorped it.", "zorped"))
        self.assertNotEqual(a, tutor.movie_key(SHOW, "S01E01", "We just zorped it.", "just"))


class ReadClicksTest(MovieTestCase):
    def test_bad_lines_and_records_without_a_file_are_skipped(self):
        no_file = dict(click("blorp", "Blorp it."), file=None, show=None)
        self.write_clicks([click("zorped", "We zorped it."), no_file], extra_lines=['{"v": 1, "cue": "half'])
        recs, skipped = tutor.read_clicks(self.home)
        self.assertEqual(([r["word"] for r in recs], skipped), (["zorped"], 2))

    def test_no_file_is_empty(self):
        self.assertEqual(tutor.read_clicks(self.home), ([], 0))


class ResolveEpisodeTest(unittest.TestCase):
    CHOICES = [(SHOW, "S01E01"), (SHOW, "S01E02"), (SHOW, "S02E01"), ("Other Show", "S01E01"), ("Home Video", None)]

    def test_full_short_and_number_forms(self):
        self.assertEqual(tutor.resolve_episode("S01E02", self.CHOICES), (SHOW, "S01E02"))
        self.assertEqual(tutor.resolve_episode("e2", self.CHOICES), (SHOW, "S01E02"))
        self.assertEqual(tutor.resolve_episode("2", self.CHOICES), (SHOW, "S01E02"))

    def test_recent_show_and_season_pick_among_several(self):
        self.assertEqual(tutor.resolve_episode("1", self.CHOICES, recent=(SHOW, "S02E05")), (SHOW, "S02E01"))
        self.assertEqual(tutor.resolve_episode("S01E01", self.CHOICES, recent=("Other Show", "S01E03")),
                         ("Other Show", "S01E01"))

    def test_ambiguous_or_unknown_lists_the_choices(self):
        with self.assertRaises(tutor.TutorError) as ctx:
            tutor.resolve_episode("1", self.CHOICES)
        self.assertIn("说不清", str(ctx.exception))
        self.assertIn("Other Show S01E01", str(ctx.exception))
        with self.assertRaises(tutor.TutorError) as ctx:
            tutor.resolve_episode("9", self.CHOICES)
        self.assertIn("找不到", str(ctx.exception))

    def test_a_video_without_an_episode_number_goes_by_name(self):
        self.assertEqual(tutor.resolve_episode("home video", self.CHOICES), ("Home Video", None))


class AddMovieTest(MovieTestCase):
    def test_learn_makes_a_waiting_card(self):
        out = self.add_movie([learn("k1"), {"key": "k2", "clicks": ["c2"], "decision": "skip"},
                              {"key": "k3", "clicks": ["c3"], "decision": "junk", "reason": "人名"}])
        self.assertEqual((out["learn"], out["skip"], out["junk"], out["cards"]), (1, 1, 1, ["MV.blorp"]))
        item = self.items()["MV.blorp"]
        self.assertEqual((item["kind"], item["mstate"], item["due"], item["episodes"]),
                         ("movie", "wait", None, [[SHOW, "S01E01"]]))
        self.assertEqual(set(self.run_cmd(["movie", "seen"])["keys"]), {"k1", "k2", "k3"})

    def test_taken_ids_get_a_suffix(self):
        self.add_movie([learn("k1")])
        out = self.add_movie([learn("k2", zh="惹恼"), learn("k3", zh="烦")], batch="madd-2")
        self.assertEqual(out["cards"], ["MV.blorp.2", "MV.blorp.3"])

    def test_link_adds_the_episode_to_an_existing_card(self):
        self.add_movie([learn("k1")])
        self.add_movie([{"key": "k2", "clicks": ["c2"], "decision": "link", "link": "MV.blorp"}], ep="S01E02",
                       batch="madd-2")
        self.assertEqual(self.items()["MV.blorp"]["episodes"], [[SHOW, "S01E01"], [SHOW, "S01E02"]])
        self.assertEqual(self.run_cmd(["movie", "seen"])["keys"]["k2"], {"decision": "link", "card": "MV.blorp"})

    def test_link_ref_points_at_a_card_made_in_the_same_file(self):
        out = self.add_movie([learn("k1", ref=1), {"key": "k2", "clicks": ["c2"], "decision": "link", "link_ref": 1}])
        self.assertEqual((out["learn"], out["link"]), (1, 1))
        self.assertEqual(self.run_cmd(["movie", "seen"])["keys"]["k2"]["card"], "MV.blorp")

    def test_problems_reject_the_whole_file_and_nothing_is_written(self):
        bad_card = learn("k1")
        bad_card["card"]["sense"]["src"] = "guess"
        cases = [
            [bad_card],
            [{"key": "k1", "clicks": [], "decision": "junk"}],                              # 筛掉要写原因
            [{"key": "k1", "clicks": [], "decision": "link", "link": "MV.nothere"}],
            [{"key": "k1", "clicks": [], "decision": "link", "link_ref": 7}],
            [{"key": "k1", "clicks": [], "decision": "maybe"}],
            [learn("k1"), learn("k1", zh="烦")],                                            # 键重复
        ]
        for n, items in enumerate(cases):
            with self.assertRaises(tutor.TutorError, msg=str(n)):
                self.add_movie(items, batch=f"madd-bad-{n}")
        self.assertFalse(os.path.exists(self.log_path()))

    def test_later_decision_turns_skip_into_learn_but_learn_is_final(self):
        self.add_movie([{"key": "k1", "clicks": ["c1"], "decision": "skip"}, learn("k2", word="snarf")])
        self.add_movie([learn("k1")], batch="madd-2")
        self.assertEqual(self.run_cmd(["movie", "seen"])["keys"]["k1"]["decision"], "learn")
        with self.assertRaises(tutor.TutorError) as ctx:
            self.add_movie([{"key": "k2", "clicks": ["c2"], "decision": "skip"}], batch="madd-3")
        self.assertIn("MV.snarf", str(ctx.exception))

    def test_undo_brings_the_clicks_back_and_removes_the_card(self):
        self.add_movie([learn("k1")])
        out = self.run_cmd(["undo", "madd-1"], now="2026-10-16T20:05")
        self.assertNotIn("MV.blorp", self.items())
        self.assertEqual(self.run_cmd(["movie", "seen"])["keys"], {})
        # 电影导入不是用新 id 重记，而是重新 build 一个文件再导入
        self.assertNotIn("rerecord_as", out)
        self.assertIn("tools/movie.py build", out["say"])

    def test_same_file_twice_is_skipped(self):
        self.add_movie([learn("k1")])
        self.assertTrue(self.add_movie([learn("k1")])["skipped"])


class MovieStatusTest(MovieTestCase):
    def test_unsorted_clicks_are_counted_per_episode_until_decided(self):
        cue = "We just zorped it."
        self.write_clicks([click("zorped", cue), click("zorped", cue), click("just", cue),
                           click("blorp", "Blorp!", ep="S01E02")])
        out = self.run_cmd(["movie"])
        self.assertEqual(out["unsorted"], [{"show": SHOW, "ep": "S01E01", "words": 2, "clicks": 3},
                                           {"show": SHOW, "ep": "S01E02", "words": 1, "clicks": 1}])
        key = tutor.movie_key(SHOW, "S01E01", cue, "zorped")
        self.add_movie([{"key": key, "clicks": [], "decision": "skip"}])
        self.assertEqual(self.run_cmd(["movie"])["unsorted"][0]["words"], 1)

    def test_status_fields_and_the_new_word_cap(self):
        out = self.run_cmd(["movie"])
        self.assertEqual((out["due"], out["wait"], out["learning"], out["new_today"], out["new_cap"]), (0, 0, 0, 0, 5))
        self.set_config(new_per_day=3)
        self.assertEqual(self.run_cmd(["movie"])["new_cap"], 3)
        self.set_config(new_per_day="3")
        with self.assertRaises(tutor.TutorError):
            self.run_cmd(["movie"])


class MovieNewTest(MovieTestCase):
    def setUp(self):
        super().setUp()
        self.add_movie([learn("k1", word="cloop", t=50.0, ep="S01E02"), learn("k2", word="blorp", t=10.0, ep="S01E02")],
                       ep="S01E02")
        self.add_movie([learn("k3", word="snarf", t=99.0)], ep="S01E01", batch="madd-2")
        self.add_movie([learn("k4", word="zib", t=1.0, show="Other Show")], ep="S01E01", batch="madd-3",
                       show="Other Show")

    def test_queue_order_is_show_then_episode_then_time(self):
        out = self.run_cmd(["movie", "new", "--more", "9"])
        self.assertEqual([w["word"] for w in out["words"]], ["snarf", "blorp", "cloop", "zib"])

    def test_say_words_come_first_within_an_episode(self):
        # 同一集里"要会说"的先学，再按台词的时间
        self.add_movie([learn("k5", word="glim", t=5.0, ep="S01E02", level="know")], ep="S01E02", batch="madd-4")
        out = self.run_cmd(["movie", "new", "--more", "9"])
        self.assertEqual([w["word"] for w in out["words"]], ["snarf", "blorp", "cloop", "glim", "zib"])

    def test_daily_cap_and_more(self):
        self.set_config(new_per_day=2)
        first = self.run_cmd(["movie", "new"])
        self.assertEqual(len(first["words"]), 2)
        self.start(*[w["id"] for w in first["words"]])
        out = self.run_cmd(["movie", "new"], now="2026-10-16T21:00")
        self.assertEqual((out["words"], out["new_today"]), ([], 2))
        self.assertIn("再来几个", out["say"])
        self.assertEqual(len(self.run_cmd(["movie", "new", "--more", "1"], now="2026-10-16T21:00")["words"]), 1)
        with self.assertRaises(tutor.TutorError):
            self.run_cmd(["movie", "new", "--more", "0"])

    def test_new_is_read_only_and_starts_begin_learning(self):
        self.assertEqual(self.run_cmd(["movie", "new"])["words"], self.run_cmd(["movie", "new"])["words"])
        out = self.start("MV.snarf")
        self.assertEqual(out["recorded"]["starts"], 1)
        item = self.items()["MV.snarf"]
        self.assertEqual((item["mstate"], item["stage"], item["due"]), ("learning", 0, date(2026, 10, 17)))
        self.assertEqual(self.run_cmd(["movie"], now="2026-10-16T21:00")["new_today"], 1)

    def test_starts_must_be_waiting_movie_cards(self):
        self.start("MV.snarf")
        for bad in ("MV.snarf", "MV.nothere"):
            with self.assertRaises(tutor.TutorError):
                self.start(bad, batch=f"movie-{bad}")
        path = self.write_inbox("s.json", {"batch": "s", "starts": ["V.blorp"]})
        with self.assertRaises(tutor.TutorError):
            self.run_cmd(["record", path])

    def test_undoing_the_record_puts_the_card_back_in_the_queue(self):
        self.start("MV.snarf")
        self.run_cmd(["undo", "movie-s1"], now="2026-10-16T20:40")
        self.assertEqual(self.items()["MV.snarf"]["mstate"], "wait")


class MovieReviewTest(MovieTestCase):
    def learning(self, *cards, now="2026-10-16T20:30"):
        self.add_movie([learn(f"k{i}", **c) for i, c in enumerate(cards)])
        ids = self.run_cmd(["movie", "new", "--more", "100"])["words"]
        self.start(*[w["id"] for w in ids], now=now)

    def test_listen_card_plays_the_word_and_the_line(self):
        self.learning({})
        item = self.run_cmd(["movie", "review"], now="2026-10-17T20:00")["items"][0]
        self.assertEqual((item["mode"], item["audio"]), ("listen", "blorp. Sorry to blorp you, Fred."))
        self.assertEqual((item["answer"], item["accept"]), ("打扰", ["打扰", "烦扰"]))

    def test_say_word_alternates_and_blanks_the_clicked_form(self):
        self.learning({"word": "zorp out", "surface": "zorped", "en": "We just zorped the whole thing out.",
                       "ex_zh": "我们把整件事搞砸了。", "zh": "搞砸"})
        self.review("2026-10-17", "MV.zorp-out", True)
        item = self.run_cmd(["movie", "review"], now="2026-10-20T20:00")["items"][0]
        self.assertEqual(item["mode"], "say")
        self.assertEqual(item["prompt"], "搞砸 ｜ We just ____ the whole thing out.（我们把整件事搞砸了。）")
        self.assertEqual((item["answer"], item["accept"]), ("zorped", ["zorped"]))

    def test_say_card_falls_back_to_the_headword_then_to_listening(self):
        self.learning({"word": "blorp", "surface": "blorped", "en": "Don't blorp me."},
                      {"word": "snarf", "surface": "snarfs", "en": "Nothing to see here.", "zh": "吞"})
        for iid in ("MV.blorp", "MV.snarf"):
            self.review("2026-10-17", iid, True)
        items = {i["id"]: i for i in self.run_cmd(["movie", "review"], now="2026-10-20T20:00")["items"]}
        self.assertEqual(items["MV.blorp"]["prompt"], "打扰 ｜ Don't ____ me.（抱歉打扰你，弗雷德。）")
        self.assertEqual(items["MV.snarf"]["mode"], "listen")

    def review(self, day, iid, ok):
        return self.run_cmd(["record", f"t-{day}-{iid}", f"{iid}={1 if ok else 0}"], now=f"{day}T20:00")

    def test_ladder_climbs_drops_half_and_stays_on_the_last_step(self):
        self.learning({})
        day = date(2026, 10, 17)
        for _ in range(9):
            self.review(day.isoformat(), "MV.blorp", True)
            day = self.items()["MV.blorp"]["due"]
        item = self.items()["MV.blorp"]
        self.assertEqual((item["stage"], item["retired"]), (len(tutor.LADDER) - 1, False))
        self.review(day.isoformat(), "MV.blorp", False)
        self.assertEqual(self.items()["MV.blorp"]["stage"], (len(tutor.LADDER) - 1) // 2)

    def test_waiting_card_cannot_be_reviewed(self):
        self.add_movie([learn("k1")])
        with self.assertRaises(tutor.TutorError) as ctx:
            self.review("2026-10-17", "MV.blorp", True)
        self.assertIn("排队", str(ctx.exception))

    def test_record_gives_the_next_movie_batch_and_show_repeats_it(self):
        self.learning(*[{"word": f"blorp{i}"} for i in range(12)])
        out = self.run_cmd(["movie", "review"], now="2026-10-17T20:00")
        self.assertEqual((out["batch"], len(out["items"])), ("mv-20261017-1", 10))
        self.assertEqual(self.run_cmd(["movie", "show", out["batch"]], now="2026-10-17T20:01")["items"], out["items"])
        again = self.run_cmd(["movie", "review"], now="2026-10-17T20:02")
        self.assertEqual((again["batch"], again["resent"]), (out["batch"], True))
        nxt = self.run_cmd(["record", out["batch"], *[f"{i['id']}=1" for i in out["items"]]],
                           now="2026-10-17T20:05")["next"]
        self.assertEqual((nxt["batch"], len(nxt["items"])), ("mv-20261017-2", 2))

    def test_daily_cap(self):
        self.learning(*[{"word": f"blorp{i}"} for i in range(65)])
        done = 0
        out = self.run_cmd(["movie", "review"], now="2026-10-17T20:00")
        while out["batch"]:
            done += len(out["items"])
            out = self.run_cmd(["record", out["batch"], *[f"{i['id']}=1" for i in out["items"]]],
                               now="2026-10-17T20:05")["next"]
        self.assertEqual(done, tutor.MOVIE_DAILY_CAP)

    def test_review_more_lifts_only_the_movie_cap(self):
        self.learning(*[{"word": f"blorp{i}"} for i in range(5)])
        day = date(2026, 10, 17)

        def drain(out):
            total = 0
            while out["batch"]:
                total += len(out["items"])
                out = self.run_cmd(["record", out["batch"], *[f"{i['id']}=1" for i in out["items"]]],
                                   now="2026-10-17T20:05")["next"]
            return total

        with mock.patch.object(tutor, "MOVIE_DAILY_CAP", 3):
            first = self.run_cmd(["movie", "review", "--more", "2"], now="2026-10-17T20:00")   # 上限没用完：不加
            self.assertEqual(drain(first), 3)
            self.assertEqual(tutor.load_state(self.home).extra[(day, "movie")], 0)
            self.assertIsNone(self.run_cmd(["movie", "review"], now="2026-10-17T20:06")["batch"])
            out = self.run_cmd(["movie", "review", "--more", "1"], now="2026-10-17T20:07")
            again = self.run_cmd(["movie", "review", "--more", "1"], now="2026-10-17T20:07")
            self.assertEqual((again["batch"], again["resent"]), (out["batch"], True))          # 再运行一次：原样重发
            self.assertEqual(drain(out), 1)
            self.assertIsNone(self.run_cmd(["movie", "review"], now="2026-10-17T20:08")["batch"])
            st = tutor.load_state(self.home)
            self.assertEqual((st.extra[day],), (1,))

    def test_review_more_takes_a_number_from_1_to_200(self):
        for args in (["--more"], ["--more", "0"], ["--more", "x"], ["junk"]):
            with self.assertRaises(tutor.TutorError, msg=args) as ctx:
                self.run_cmd(["movie", "review", *args], now="2026-10-17T20:00")
            self.assertIn("--more N", str(ctx.exception))

    def test_mistake_on_a_card_is_reviewed_with_it(self):
        self.learning({})
        path = self.write_inbox("mv-s.json", {"batch": "mv-s", "words": [{"id": "MV.blorp", "mine": "Don't blorp me.",
                                                                         "mine_zh": "别烦我。"}],
                                              "mistakes": [{"prompt": "别烦我。", "answer": "Don't blorp me.",
                                                            "cloze": "Don't ____ me.", "accept": ["blorp"],
                                                            "movie": "MV.blorp"}]})
        self.run_cmd(["record", path], now="2026-10-16T20:40")
        self.assertEqual(self.items()["MV.blorp"]["mine"], "Don't blorp me.")
        items = self.run_cmd(["movie", "review"], now="2026-10-17T20:00")["items"]
        self.assertEqual(len(items), 1)   # 同一个词的词卡和错句卡同一天只出一张
        self.assertEqual(self.run_cmd(["movie"], now="2026-10-17T20:00")["due"], 2)


    def test_mistake_needs_a_card(self):
        for extra in ({}, {"movie": "MV.nope"}):
            path = self.write_inbox("x.json", {"batch": "x", "mistakes": [{"prompt": "p", "answer": "a", **extra}]})
            with self.assertRaises(tutor.TutorError):
                self.run_cmd(["record", path])

    def test_mistake_card_moves_on_the_ladder_and_can_be_retired(self):
        self.learning({})
        path = self.write_inbox("m.json", {"batch": "m", "mistakes": [
            {"prompt": "别烦我。", "answer": "Don't blorp me.", "movie": "MV.blorp"}]})
        self.run_cmd(["record", path], now="2026-10-16T20:40")
        self.run_cmd(["record", "r1", "M.m.1=1"], now="2026-10-16T21:00")          # 提前答不算
        self.assertEqual(self.items()["M.m.1"]["due"], date(2026, 10, 17))
        self.run_cmd(["record", "r2", "M.m.1=1"], now="2026-10-17T20:00")
        self.assertEqual(self.items()["M.m.1"]["due"], date(2026, 10, 20))
        self.run_cmd(["record", "r3", "M.m.1=0:WC"], now="2026-10-20T20:00")
        self.assertEqual(self.items()["M.m.1"]["due"], date(2026, 10, 21))
        self.run_cmd(["record", self.write_inbox("rt.json", {"batch": "rt", "retire": ["M.m.1"]})])
        self.assertTrue(self.items()["M.m.1"]["retired"])

    def test_level_change_through_words(self):
        self.learning({"level": "know"})
        path = self.write_inbox("lv.json", {"batch": "lv", "words": [{"id": "MV.blorp", "level": "say"}]})
        self.run_cmd(["record", path], now="2026-10-16T20:40")
        self.assertEqual(self.items()["MV.blorp"]["level"], "say")


class MovieEpisodeTest(MovieTestCase):
    """第 N 集全部（设计第 7 节）。"""

    def setUp(self):
        super().setUp()
        self.add_movie([learn("k1", word="blorp", t=1.0), learn("k2", word="snarf", t=2.0),
                        learn("k3", word="zib", t=3.0)])
        self.add_movie([learn("k4", word="cloop", t=1.0, ep="S01E02"),
                        {"key": "k5", "clicks": [], "decision": "link", "link": "MV.blorp"}], ep="S01E02",
                       batch="madd-2")
        self.start("MV.blorp", "MV.snarf")                      # 10-16 开始学，10-17 到期

    def review(self, day, iid, ok, batch=None):
        return self.run_cmd(["record", batch or f"t-{day}-{iid}", f"{iid}={1 if ok else 0}"], now=f"{day}T20:00")

    def drill(self, now, ep="1"):
        return self.run_cmd(["movie", "episode", ep, "--drill"], now=now)

    def test_episode_lists_its_waiting_words_and_counts_the_learning_ones(self):
        out = self.run_cmd(["movie", "episode", "S01E01"], now="2026-10-17T20:00")
        self.assertEqual(([w["id"] for w in out["wait"]], out["learning"]), (["MV.zib"], 2))
        out = self.run_cmd(["movie", "episode", "2"], now="2026-10-17T20:00")    # 关联进来的 blorp 也算这一集
        self.assertEqual(([w["id"] for w in out["wait"]], out["learning"]), (["MV.cloop"], 1))
        with self.assertRaises(tutor.TutorError):
            self.run_cmd(["movie", "episode", "7"])

    def test_drill_gives_every_card_of_the_episode_once_a_day(self):
        first = self.drill("2026-10-18T20:00")
        self.assertEqual((first["batch"], [i["id"] for i in first["items"]]),
                         ("mve-20261018-1", ["MV.blorp", "MV.snarf", "MV.zib"]))
        self.assertEqual(self.drill("2026-10-18T20:01")["resent"], True)
        nxt = self.run_cmd(["record", first["batch"], "MV.blorp=1", "MV.snarf=1", "MV.zib=1"], now="2026-10-18T20:05")
        self.assertEqual((nxt["next"]["batch"], nxt["next"]["say"]), (None, "这一集的词今天都出过了。"))
        self.assertEqual(self.drill("2026-10-19T20:00")["batch"], "mve-20261019-1")

    def test_drill_batches_hold_ten(self):
        self.add_movie([learn(f"x{i}", word=f"blorp{i}", t=10.0 + i) for i in range(12)], batch="madd-3")
        out = self.drill("2026-10-18T20:00")
        self.assertEqual(len(out["items"]), 10)
        nxt = self.run_cmd(["record", out["batch"], *[f"{i['id']}=1" for i in out["items"]]], now="2026-10-18T20:05")
        self.assertEqual(len(nxt["next"]["items"]), 5)

    def test_scoring(self):
        self.review("2026-10-17", "MV.snarf", True)             # snarf：第 1 档，10-20 到期
        out = self.drill("2026-10-17T21:00")
        self.run_cmd(["record", out["batch"], "MV.blorp=1", "MV.snarf=0", "MV.zib=0"], now="2026-10-17T21:05")
        items = self.items()
        # blorp 当天到期：照常升档，日常复习里不再出
        self.assertEqual((items["MV.blorp"]["stage"], items["MV.blorp"]["due"]), (1, date(2026, 10, 20)))
        self.assertEqual(self.run_cmd(["movie", "review"], now="2026-10-17T21:10")["items"], [])
        # snarf 没到期、答错：退一半、第二天到期
        self.assertEqual((items["MV.snarf"]["stage"], items["MV.snarf"]["due"]), (0, date(2026, 10, 18)))
        # zib 还在排队：直接变成在学、第二天到期，算今天的新词
        self.assertEqual((items["MV.zib"]["mstate"], items["MV.zib"]["due"]), ("learning", date(2026, 10, 18)))
        self.assertEqual(self.run_cmd(["movie"], now="2026-10-17T21:10")["new_today"], 1)

    def test_not_due_and_right_changes_nothing_and_a_wrong_answer_drops_once_a_day(self):
        self.review("2026-10-17", "MV.blorp", True)
        self.review("2026-10-20", "MV.blorp", True)              # 第 2 档，10-27 到期
        out = self.drill("2026-10-21T20:00")
        self.run_cmd(["record", out["batch"], "MV.blorp=1", "MV.snarf=1", "MV.zib=1"], now="2026-10-21T20:05")
        self.assertEqual((self.items()["MV.blorp"]["stage"], self.items()["MV.blorp"]["due"]), (2, date(2026, 10, 27)))
        out = self.drill("2026-10-22T20:00")
        self.run_cmd(["record", out["batch"], "MV.blorp=0", "MV.snarf=1", "MV.zib=1"], now="2026-10-22T20:05")
        self.assertEqual((self.items()["MV.blorp"]["stage"], self.items()["MV.blorp"]["due"]), (1, date(2026, 10, 23)))
        tutor.append_events(tutor.Paths(self.home), [tutor.stamp(self.at("2026-10-22T20:10"), {
            "type": "issued", "batch": "mve-20261022-9", "ids": ["MV.blorp"], "busy": False, "module": "movie",
            "phase": "episode", "modes": {"MV.blorp": "listen"}, "ep": [SHOW, "S01E01"]})])
        self.run_cmd(["record", "mve-20261022-9", "MV.blorp=0"], now="2026-10-22T20:15")
        self.assertEqual(self.items()["MV.blorp"]["stage"], 1)    # 同一天第二次答错不再降

    def test_waiting_cards_still_cannot_go_into_a_daily_batch(self):
        with self.assertRaises(tutor.TutorError):
            self.review("2026-10-18", "MV.zib", True)


class MovieCardFieldsTest(MovieTestCase):
    def add(self, card, key="k1"):
        return self.add_movie([{"key": key, "clicks": [], "word": "blorp", "decision": "learn", "card": card}],
                              batch=f"madd-{key}")

    def test_a_dictionary_example_card_is_shown_with_its_line(self):
        self.add(dict_card())
        view = self.run_cmd(["movie", "new"])["words"][0]
        self.assertEqual((view["example"]["src"], view["line"]["en"], view["usage"]["zh"], view["phrase"]["hw"],
                          view["more"][0]["hw"]),
                         ("cambridge", "Sorry to blorp you, Fred.", "打扰", "blorp someone out", "blorp around"))

    def test_card_rules(self):
        def change(**fields):
            card = dict_card()
            for k, v in fields.items():
                if v is ...:
                    del card[k]
                else:
                    card[k] = v
            return card
        line_card = movie_card()
        line_card["usage"] = dict_card()["usage"]
        bad = [change(line=...),                                                   # 念词典例句要有台词
               change(prev_zh="进来吧"),                                           # 念词典例句没有上文
               line_card,                                                          # 念台词时没有"这句里的用法"
               change(example={"en": "x", "zh": None, "src": "guess"}),
               change(more=dict_card()["more"] * 3),                               # 最多 2 个
               change(phrase={"hw": "", "zh": "x"})]
        for n, card in enumerate(bad):
            with self.assertRaises(tutor.TutorError, msg=str(n)):
                self.add(card, key=f"bad{n}")

    def test_old_cards_without_the_new_fields_still_work(self):
        self.add(movie_card())
        view = self.run_cmd(["movie", "new"])["words"][0]
        self.assertEqual((view["line"], view["usage"], view["phrase"], view["more"]), (None, None, None, []))


class MovieListenTest(MovieTestCase):
    """听卡：念台词的卡给上一句的中文当上文，念词典例句的卡没有；都给整句的参考中文。"""

    def learning(self, card):
        self.add_movie([{"key": "k1", "clicks": [], "word": "blorp", "decision": "learn", "card": card}])
        self.start("MV.blorp")

    def first_item(self):
        return self.run_cmd(["movie", "review"], now="2026-10-17T20:00")["items"][0]

    def test_a_line_card_gives_the_chinese_of_the_line_before(self):
        card = movie_card()
        card.update(prev_zh="你先进来吧", example=dict(card["example"], src="line"))
        self.learning(card)
        item = self.first_item()
        self.assertEqual((item["mode"], item["context"], item["reference"], item["ref_src"], item["pos"]),
                         ("listen", "你先进来吧", "抱歉打扰你，弗雷德。", "line", "verb"))
        self.assertEqual(item["audio"], "blorp. Sorry to blorp you, Fred.")

    def test_a_dictionary_card_has_no_context_and_carries_the_line_for_feedback(self):
        self.learning(dict_card())
        item = self.first_item()
        self.assertEqual((item["context"], item["reference"], item["ref_src"]), (None, "我们每天都逗猫。", "cambridge"))
        self.assertEqual((item["audio"], item["answer"], item["line"]["en"], item["phrase"]["as"]),
                         ("blorp. We blorp the cat every day.", "逗弄", "Sorry to blorp you, Fred.", "blorp you"))

    def test_an_old_card_has_no_context(self):
        self.learning(movie_card())
        item = self.first_item()
        self.assertEqual((item["context"], item["ref_src"]), (None, "line"))


class MovieEditTest(MovieTestCase):
    """改卡（设计第 8 节）：换义项、可接受的中文，排期不动。"""

    def setUp(self):
        super().setUp()
        self.add_movie([learn("k1", level="know")])
        self.start("MV.blorp")
        self.run_cmd(["record", "t1", "MV.blorp=1"], now="2026-10-17T20:00")

    def edit(self, edits, batch="medit-1", now="2026-10-17T21:00"):
        path = self.write_inbox(f"{batch}.json", {"batch": batch, "edits": edits})
        return self.run_cmd(["add-movie", path], now=now)

    def test_sense_changes_and_the_schedule_stays(self):
        before = self.items()["MV.blorp"]
        out = self.edit([{"id": "MV.blorp", "card": {
            "sense": {"zh": "惹恼", "en": "to make someone cross", "gw": None, "cefr": "B2", "src": "cambridge"},
            "accept_zh": ["惹恼", "激怒"]}}])
        self.assertEqual((out["edit"], out["learn"]), (1, 0))
        after = self.items()["MV.blorp"]
        self.assertEqual((after["stage"], after["due"], after["level"]), (before["stage"], before["due"], before["level"]))
        self.assertEqual((after["card"]["sense"]["zh"], after["card"]["example"]), ("惹恼", before["card"]["example"]))
        item = self.run_cmd(["movie", "review"], now="2026-10-20T20:00")["items"][0]
        self.assertEqual((item["answer"], item["accept"]), ("惹恼", ["惹恼", "激怒"]))

    def test_bad_edits_are_rejected(self):
        good = {"sense": {"zh": "惹恼", "en": None, "gw": None, "cefr": None, "src": "model"}, "accept_zh": ["惹恼"]}
        for n, edits in enumerate([[{"id": "MV.nothere", "card": good}],
                                   [{"id": "MV.blorp", "card": {"sense": good["sense"]}}],
                                   [{"id": "MV.blorp", "card": {**good, "level": "know"}}],
                                   [{"id": "MV.blorp", "card": {**good, "accept_zh": []}}],
                                   [{"id": "MV.blorp", "card": {}}]]):
            with self.assertRaises(tutor.TutorError, msg=str(n)):
                self.edit(edits, batch=f"medit-bad-{n}")

    def test_new_fields_can_be_added_without_touching_the_sense(self):
        self.edit([{"id": "MV.blorp", "card": {"prev_zh": "你先进来吧", "more": []}}])
        card = self.items()["MV.blorp"]["card"]
        self.assertEqual((card["prev_zh"], card["sense"]["zh"]), ("你先进来吧", "打扰"))

    def test_switching_to_a_dictionary_example_needs_the_line_and_drops_the_context(self):
        self.edit([{"id": "MV.blorp", "card": {"prev_zh": "你先进来吧"}}], batch="medit-a")
        d = dict_card()
        self.edit([{"id": "MV.blorp", "card": {"sense": d["sense"], "accept_zh": d["accept_zh"], "example": d["example"],
                                                "line": d["line"], "usage": d["usage"], "prev_zh": None}}], batch="medit-b")
        card = self.items()["MV.blorp"]["card"]
        self.assertEqual((card["example"]["src"], card["line"]["en"], card["prev_zh"]),
                         ("cambridge", "Sorry to blorp you, Fred.", None))
        with self.assertRaises(tutor.TutorError):                      # 换回念台词时 usage 也得去掉
            self.edit([{"id": "MV.blorp", "card": {"example": {"en": "Sorry to blorp you, Fred.", "zh": None, "src": "line"},
                                                   "line": None}}], batch="medit-c")

    def test_undo_brings_the_old_sense_back(self):
        self.edit([{"id": "MV.blorp", "card": {
            "sense": {"zh": "惹恼", "en": None, "gw": None, "cefr": None, "src": "model"}, "accept_zh": ["惹恼"]}}])
        self.run_cmd(["undo", "medit-1"], now="2026-10-17T21:05")
        self.assertEqual(self.items()["MV.blorp"]["card"]["sense"]["zh"], "打扰")


if __name__ == "__main__":
    unittest.main()
