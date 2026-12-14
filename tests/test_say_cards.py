"""tools/say_cards.py 的单测：不联网、不出声，朗读用替身。"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import say_cards  # noqa: E402
from test_tutor import MovieTestCase, learn  # noqa: E402


class SayCardsTest(MovieTestCase):
    def setUp(self):
        super().setUp()
        self.add_movie([learn("k1"), learn("k2", word="snarf", en="We snarfed it.")])
        self.start("MV.blorp", "MV.snarf")
        self.batch = self.run_cmd(["movie", "review"], now="2026-10-17T20:00")["batch"]
        self.said = []

    def call(self, *argv, speak=None):
        buf = io.StringIO()
        with redirect_stdout(buf):
            out = say_cards.main(list(argv), root=self.home, speak=speak or (lambda *a: self.said.append(a)))
        return out, buf.getvalue()

    def test_reads_every_listen_card_and_never_prints_the_text(self):
        out, printed = self.call(self.batch)
        self.assertEqual(out, {"ok": True, "played": [1, 2]})
        self.assertEqual(self.said[1][0], "Number 2. snarf. We snarfed it.")
        self.assertNotIn("snarf", printed)

    def test_only_the_asked_numbers(self):
        self.assertEqual(self.call(self.batch, "2")[0]["played"], [2])

    def test_voice_off_bad_batch_and_failure(self):
        self.assertEqual(self.call("mv-nope")[0]["code"], "no_batch")
        self.assertEqual(self.call()[0]["code"], "usage")

        def broken(*_):
            raise OSError("no sound")
        self.assertEqual(self.call(self.batch, speak=broken)[0]["code"], "tts")
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"voice": False}, f)
        self.assertEqual(self.call(self.batch)[0]["code"], "voice_off")

    def test_rates(self):
        self.assertEqual([say_cards.rate_value(v) for v in (-20, 999, -90, True, "x")], [-20, 100, -50, 0, 0])
        self.assertEqual([say_cards.sapi_rate(v) for v in (0, -50, 100)], [0, -6, 6])


if __name__ == "__main__":
    unittest.main()
