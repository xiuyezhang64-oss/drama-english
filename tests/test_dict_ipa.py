"""tools/dict_ipa.py 的单测：解析用自己拼的小段 HTML（词都是虚构的），不需要词典文件和 readmdict。

读真实词典的集成测试只在 book/cdepe.mdx 存在、而且 readmdict 能导入时才跑。
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import dict_ipa  # noqa: E402

MDX = os.path.join(ROOT, "book", "cdepe.mdx")


def us(*readings):
    """一个美式读音 span；每个读法一个 ipa span（剑桥偶尔在一个 span 里给两种）。"""
    ipas = ", ".join(f'<span class="ipa dipa lpr-2 lpl-1">{r}</span>' for r in readings)
    return (f'<span class="us dpron-i "><span class="region dreg">us</span><span class="daud"> </span>'
            f'<span class="pron dpron">/{ipas}/</span></span>')


def uk(reading):
    return (f'<span class="uk dpron-i "><span class="region dreg">uk</span>'
            f'<span class="pron dpron">/<span class="ipa dipa lpr-2 lpl-1">{reading}</span>/</span></span>')


def block(hw, poss, prons, extra="", body=""):
    """一个词性块：头部（词头、词性、额外的头部内容、读音），后面是释义部分。"""
    pos_html = ", ".join(f'<span class="pos dpos" title="A word">{p}</span>' for p in poss)
    return ('<div class="pr entry-body__el"><div class="cid"></div><div class="pos-header dpos-h">'
            f'<div class="di-title"><span class="headword hdb dhw"><span class="hw dhw">{hw}</span></span></div>'
            f'<div class="posgram dpos-g hdib lmr-5">{pos_html}</div> {extra} <div></div>{prons}</div>'
            f'<div class="pos-body"><div class="pr dsense "><h3 class="dsense_h"><span class="hw dsense_hw">{hw}</span>'
            f'<span class="pos dsense_pos">{poss[0] if poss else ""}</span></h3>{body}</div></div></div>')


def section(data_id, *blocks):
    return (f'<div class="pr dictionary" data-type="sorted" data-id="{data_id}" data-tab="ds-{data_id}" '
            f'role="tabpanel"><div class="link"><div class="pr di superentry"><div class="di-body"><div class="entry">'
            f'<div class="entry-body">{"".join(blocks)}</div></div></div></div></div></div>')


def page(*sections):
    return ('<body><body-content class="cdepe"><link href="cdepe.css" rel="stylesheet" type="text/css">'
            '<article id="page-content"><div class="page">' + "".join(sections) + "</div></article></body-content></body>")


SPELLVAR = ('<span class="spellvar dspellvar">(<span class="lab dlab">also</span> '
            '<span class="v dv lmr-0">blorpy</span>)</span>')
SPELLVAR_WITH_INFLECTIONS = (
    '<span class="spellvar dspellvar">(<span class="lab dlab">also</span> <span class="v dv ">blorpy</span> '
    '<span class="irreg-infls dinfls "><span class="inf-group dinfg "><span class="lab dlab">past tense</span> '
    '<b class="inf dinf">blorped</b></span></span>)</span>')

BLORP = page(
    section("cald4",
            block("blorp", ["noun"], uk("ˈblɒː.tə") + " " + us("ˈblɑːr.t̬ɚ.ʃ<span class=\"sp dsp\">ə</span>n"),
                  body=us("ˈwrong.body")),
            block("blorp", ["adjective", "adverb"], uk("blɔːp") + " " + us("blɔːrp"))),
    section("cacd", block("blorp", ["verb"], us("ˈblɑrp"))))


class UsIpaFromEntryTest(unittest.TestCase):
    def test_only_the_cald4_section_with_each_pos_of_a_block(self):
        self.assertEqual(dict_ipa.us_ipa_from_entry(BLORP),
                         [("noun", "ˈblɑːr.t̬ɚ.ʃᵊn"), ("adjective", "blɔːrp"), ("adverb", "blɔːrp")])

    def test_syllable_dots_and_flap_t_are_kept_as_written(self):
        reading = dict_ipa.us_ipa_from_entry(BLORP)[0][1]
        self.assertIn(".", reading)
        self.assertIn("t̬", reading)
        self.assertNotIn("/", reading)

    def test_a_us_span_in_the_definitions_is_not_the_headword_pronunciation(self):
        self.assertNotIn("ˈwrong.body", [ipa for _, ipa in dict_ipa.us_ipa_from_entry(BLORP)])

    def test_first_us_span_with_ipa_text_is_used_later_variants_ignored(self):
        silent = '<span class="us dpron-i "><span class="region dreg">us</span><span class="daud"> </span></span>'
        variant = '<span><span class="pron dpron">/<span class="ipa dipa">ˈblɔːrp.i</span>/</span></span>'
        html = page(section("cald4", block("blorp", ["noun"], silent + us("blɑːrp") + variant + us("blʌrp"))))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html), [("noun", "blɑːrp")])

    def test_two_readings_in_one_us_span_both_count(self):
        html = page(section("cald4", block("blorp", ["noun"], us("ˈblɑːr.p", "blɚˈp"))))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html), [("noun", "ˈblɑːr.p"), ("noun", "blɚˈp")])

    def test_block_without_pos_gets_an_empty_pos(self):
        html = page(section("cald4", block("blorps", [], us("blɑːrps"))))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html), [("", "blɑːrps")])

    def test_pos_text_is_stripped(self):
        html = page(section("cald4", block("blorp", ["noun "], us("blɑːrp"))))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html), [("noun", "blɑːrp")])

    def test_block_without_us_pronunciation_gives_nothing(self):
        html = page(section("cald4", block("blorp", ["noun"], uk("blɒːp"))))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html), [])

    def test_readings_with_slash_or_hash_are_data_errors_and_dropped(self):
        html = page(section("cald4", block("blorp", ["noun"], us("ˌblɑːr.pə/spl")),
                            block("blorp", ["verb"], us("ˌblɑːr#pə", "blɑːrp"))))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html), [("verb", "blɑːrp")])

    def test_outer_spaces_of_a_reading_are_stripped(self):
        html = page(section("cald4", block("blorp", ["noun"], us(" -blɑːrp "))))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html), [("noun", "-blɑːrp")])

    def test_html_entities_are_decoded(self):
        html = page(section("cald4", block("blorp", ["noun"], us("bl&#593;&#720;rp"))))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html), [("noun", "blɑːrp")])

    def test_run_on_entry_header_in_the_body_is_not_the_block_header(self):
        # 释义部分里的派生词（<div class="pr runon">）也有 pos-header：它的词性、读音不算这个块的
        runon = ('<div class="pr runon drunon"><span class="runon-head"><h3 class="runon-title"><span class="w dw">'
                 'blorpily</span></h3> <div class="pos-header dpos-h"><span class="pos dpos">adverb</span> '
                 + us("ˈblɔːr.pɪ.li") + '</div></span></div>')
        html = page(section("cald4", block("blorp", ["noun"], us("blɔːrp"), body=runon),
                            block("blorp", ["verb"], uk("blɔːp"), body=runon)))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html), [("noun", "blɔːrp")])

    def test_phrasal_verb_page_block_is_not_a_pos_block(self):
        # 短语动词页（blorp-on）：<div class="entry-body__el clrd ...">，头部写 "phrasal verb with blorp"，
        # 读音是 blorp 本身的，不是这个短语的
        pv = ('<div class="entry-body__el clrd js-share-holder"><div class="pv-block"><div class="di-title">'
              '<h2 class="headword dhw"><b>blorp on</b></h2></div><span class="di-info"><div class="pos-header dpos-h">'
              '<span class="anc-info-head"><span class="pos dpos">phrasal verb</span> with <span class="hw dhw">blorp'
              '</span></span><span class="pos dpos">verb</span> ' + us("blɑːrp") + '</div></span></div></div>')
        self.assertEqual(dict_ipa.us_ipa_from_entry(page(section("cald4", pv))), [])

    def test_no_cald4_section_gives_nothing(self):
        self.assertEqual(dict_ipa.us_ipa_from_entry(page(section("cacd", block("blorp", ["noun"], us("blɑrp"))))), [])
        self.assertEqual(dict_ipa.us_ipa_from_entry(""), [])


class HeadwordFilterTest(unittest.TestCase):
    """word 给了时只留词头（或头部的拼写变体）等于 word 的块：屈折形式跳到原形的页面，读音不是这个词的。"""

    BASE = page(section("cald4",
                        block("blorp", ["verb"], us("blɑːrp")),
                        block("-blorp", ["suffix"], us(" -blɑːrp")),
                        block("Blorp", ["noun"], us("ˈblɔːrp"))))

    def test_without_word_every_cald4_block_counts(self):
        self.assertEqual(len(dict_ipa.us_ipa_from_entry(self.BASE)), 3)

    def test_only_blocks_whose_headword_is_the_word(self):
        self.assertEqual(dict_ipa.us_ipa_from_entry(self.BASE, word="blorp"),
                         [("verb", "blɑːrp"), ("noun", "ˈblɔːrp")])

    def test_headword_match_ignores_case_and_extra_spaces(self):
        html = page(section("cald4", block("blorp  bag", ["noun"], us("ˈblɑːrp ˌbæɡ"))))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html, word="  Blorp bag "), [("noun", "ˈblɑːrp ˌbæɡ")])

    def test_an_inflection_landing_on_the_base_page_gets_nothing(self):
        self.assertEqual(dict_ipa.us_ipa_from_entry(self.BASE, word="blorps"), [])

    def test_header_spelling_variant_counts(self):
        html = page(section("cald4", block("blorp", ["adjective"], us("blɑːrp"), extra=SPELLVAR)))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html, word="blorpy"), [("adjective", "blɑːrp")])
        self.assertEqual(dict_ipa.us_ipa_from_entry(html, word="blorp"), [("adjective", "blɑːrp")])

    def test_irregular_inflections_in_the_header_do_not_count(self):
        html = page(section("cald4", block("blorp", ["verb"], us("blɑːrp"), extra=SPELLVAR_WITH_INFLECTIONS)))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html, word="blorped"), [])
        self.assertEqual(dict_ipa.us_ipa_from_entry(html, word="blorpy"), [("verb", "blɑːrp")])

    def test_spelling_variant_in_a_sense_does_not_count(self):
        sense_var = '<span class="var dvar">(<span class="v dv lmr-0">blorpy</span>)</span>' + SPELLVAR
        html = page(section("cald4", block("blorp", ["noun"], us("blɑːrp"), body=sense_var)))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html, word="blorpy"), [])


class SuperscriptTest(unittest.TestCase):
    def test_optional_sounds_become_superscript_letters(self):
        self.assertEqual(dict_ipa.superscript("ə"), "ᵊ")    # ᵊ
        self.assertEqual(dict_ipa.superscript("r"), "ʳ")    # ʳ
        self.assertEqual(dict_ipa.superscript("e"), "ᵉ")    # ᵉ
        self.assertEqual(dict_ipa.superscript("t"), "ᵗ")    # ᵗ

    def test_letters_not_in_the_table_are_written_in_brackets(self):
        self.assertEqual(dict_ipa.superscript("ʒ"), "(ʒ)")
        self.assertEqual(dict_ipa.superscript("ʒə"), "(ʒ)ᵊ")

    def test_combining_marks_stay_attached_to_the_sound_before(self):
        # t<span class="sp dsp">̬ə</span>l：̬ 属于前面的 t，写出来是 t̬ᵊl
        self.assertEqual(dict_ipa.superscript("̬ə"), "̬ᵊ")
        html = page(section("cald4", block("blorp", ["adjective"], us('ˈbloʊ.t<span class="sp dsp">̬ə</span>l'))))
        self.assertEqual(dict_ipa.us_ipa_from_entry(html), [("adjective", "ˈbloʊ.t̬ᵊl")])


class FakeMDX:
    """readmdict.MDX 的替身：只有 Dictionary 用到的几个属性。"""

    def __init__(self, path):
        self._key_list, self._record_block_offset = FAKE_KEYS, FAKE_OFFSET
        self._number_width, self._number_format, self._encoding = 8, ">Q", "UTF-8"


FAKE_KEYS, FAKE_OFFSET = [], 0


def write_fake_mdx(path, records, block_size=2):
    """按 MDX 2.0 的记录区格式写一个小文件：前面填几个字节当头部，记录按 block_size 条一块，
    第一块不压缩，其余用 zlib。返回 (key_list, record_block_offset)。"""
    import struct
    import zlib
    keys, blocks, offset = [], [], 0
    items = list(records)
    for k in range(0, len(items), block_size):
        raw = b""
        for key, text in items[k:k + block_size]:
            keys.append((offset + len(raw), key.encode("utf-8")))
            raw += text.encode("utf-8") + b"\x00"
        offset += len(raw)
        if k == 0:
            blocks.append((b"\x00\x00\x00\x00" + struct.pack(">I", zlib.adler32(raw)) + raw, len(raw)))
        else:
            blocks.append((b"\x02\x00\x00\x00" + struct.pack(">I", zlib.adler32(raw)) + zlib.compress(raw), len(raw)))
    head = b"HEADER--"
    info = b"".join(struct.pack(">QQ", len(c), d) for c, d in blocks)
    body = struct.pack(">QQQQ", len(blocks), len(keys), len(info), sum(len(c) for c, _ in blocks)) + info
    with open(path, "wb") as f:
        f.write(head + body + b"".join(c for c, _ in blocks))
    return keys, len(head)


class DictionaryTest(unittest.TestCase):
    """Dictionary 的记录读取用一个自己写的小 MDX 文件测，readmdict 换成 FakeMDX。"""

    def setUp(self):
        global FAKE_KEYS, FAKE_OFFSET
        self.dir = tempfile.mkdtemp(prefix="dict-ipa-test-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "fake.mdx")
        records = [
            ("blorp", page(section("cald4", block("blorp", ["noun"], us("blɑːrp")),
                                   block("blorp", ["verb"], us("blɑːrp", "blɚp"))))),
            ("blorp bag", "@@@LINK=blorp-bag\r\n"),
            ("blorp-bag", page(section("cald4", block("blorp bag", ["noun"], us("ˈblɑːrp ˌbæɡ"))))),
            ("blorps", "@@@LINK=blorp\r\n"),
            ("blorpy", "@@@LINK=snib\r\n"),
            ("loopy", "@@@LINK=loopy-two\r\n"),
            ("loopy-two", "@@@LINK=loopy\r\n"),
            ("snib", page(section("cald4", block("snib", ["adjective"], us("snɪb"), extra=SPELLVAR)))),
            ("zork", page(section("cald4", block("zork", ["noun"], us("zɔːrk"))))),
            ("zork", page(section("cald4", block("zork", ["verb"], us("zɔːrk", "zɝːk"))))),
        ]
        FAKE_KEYS, FAKE_OFFSET = write_fake_mdx(self.path, records)
        patcher = mock.patch.object(dict_ipa, "_import_readmdict",
                                    return_value=type("rm", (), {"MDX": FakeMDX}))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dic = dict_ipa.Dictionary(self.path)

    def test_lookup_groups_readings_by_pos(self):
        self.assertEqual(self.dic.lookup("blorp"), {"noun": ["blɑːrp"], "verb": ["blɑːrp", "blɚp"]})

    def test_lookup_ignores_case_and_outer_spaces(self):
        self.assertEqual(self.dic.lookup(" Blorp "), self.dic.lookup("blorp"))

    def test_link_is_followed_when_the_target_headword_is_the_word(self):
        self.assertEqual(self.dic.lookup("blorp bag"), {"noun": ["ˈblɑːrp ˌbæɡ"]})

    def test_link_from_an_inflection_to_the_base_page_gives_nothing(self):
        self.assertEqual(self.dic.lookup("blorps"), {})

    def test_link_to_a_page_listing_the_word_as_spelling_variant(self):
        self.assertEqual(self.dic.lookup("blorpy"), {"adjective": ["snɪb"]})

    def test_link_is_followed_at_most_once(self):
        self.assertEqual(self.dic.lookup("loopy"), {})

    def test_several_records_under_one_key_are_merged_without_duplicates(self):
        self.assertEqual(self.dic.lookup("zork"), {"noun": ["zɔːrk"], "verb": ["zɔːrk", "zɝːk"]})

    def test_unknown_word_gives_empty_dict(self):
        self.assertEqual(self.dic.lookup("nothere"), {})
        self.assertEqual(self.dic.lookup(""), {})


class OpenDefaultTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="dict-ipa-root-")
        self.addCleanup(shutil.rmtree, self.root, True)

    def put_book(self, content=b""):
        os.makedirs(os.path.join(self.root, "book"), exist_ok=True)
        with open(os.path.join(self.root, "book", "cdepe.mdx"), "wb") as f:
            f.write(content)

    def test_no_dictionary_file_gives_none(self):
        self.assertIsNone(dict_ipa.open_default(self.root))

    def test_readmdict_missing_gives_none(self):
        self.put_book()
        with mock.patch.object(dict_ipa, "_import_readmdict", side_effect=ImportError("no readmdict")):
            self.assertIsNone(dict_ipa.open_default(self.root))

    def test_readmdict_package_exiting_gives_none(self):
        # readmdict 0.1.1 的 __init__ 没装 python-lzo 时 raise SystemExit
        self.put_book()
        with mock.patch.object(dict_ipa, "_import_readmdict", side_effect=SystemExit("install python-lzo")):
            self.assertIsNone(dict_ipa.open_default(self.root))

    def test_broken_dictionary_file_gives_none(self):
        self.put_book(b"not a dictionary")
        with mock.patch.object(dict_ipa, "_import_readmdict",
                               return_value=type("rm", (), {"MDX": staticmethod(lambda p: 1 / 0)})):
            self.assertIsNone(dict_ipa.open_default(self.root))


class ImportShimTest(unittest.TestCase):
    """_import_readmdict 跳过包的 __init__（没装 python-lzo 会 SystemExit），而且导入时打的字不能漏到 stdout：
    pron.py 只能输出一行 JSON。这里用一个假的 readmdict 包，模仿 0.1.1 的这两个行为。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="fake-readmdict-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        pkg = os.path.join(self.dir, "readmdict")
        os.makedirs(pkg)
        with open(os.path.join(pkg, "__init__.py"), "w", encoding="utf-8") as f:
            f.write('raise SystemExit("Please install python-lzo first.")\n')
        with open(os.path.join(pkg, "readmdict.py"), "w", encoding="utf-8") as f:
            f.write('import sys\nprint("LZO compression support is not available")\n'
                    'print("noise", file=sys.stderr)\nclass MDX:\n    FAKE = True\n')
        saved = {k: sys.modules.pop(k) for k in ("readmdict", "readmdict.readmdict") if k in sys.modules}
        self.addCleanup(self.restore, saved)
        sys.path.insert(0, self.dir)
        import importlib
        importlib.invalidate_caches()

    def restore(self, saved):
        sys.path.remove(self.dir)
        for k in ("readmdict", "readmdict.readmdict"):
            sys.modules.pop(k, None)
        sys.modules.update(saved)

    def test_submodule_loads_without_the_package_init_and_prints_nothing(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rm = dict_ipa._import_readmdict()
        self.assertTrue(rm.MDX.FAKE)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))

    def test_missing_package_is_an_import_error(self):
        with mock.patch.object(dict_ipa.importlib.util, "find_spec", return_value=None):
            with self.assertRaises(ImportError):
                dict_ipa._import_readmdict()


def _real_dictionary():
    if not os.path.exists(MDX):
        return None
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        return dict_ipa.open_default(ROOT)


@unittest.skipUnless(os.path.exists(MDX), "没有 book/cdepe.mdx（只在仓库主人本地有）")
class RealDictionaryTest(unittest.TestCase):
    """读真实词典（剑桥原样）：只在本地有词典文件时跑，打开一次约 1 秒。"""

    @classmethod
    def setUpClass(cls):
        cls.dic = _real_dictionary()
        if cls.dic is None:
            raise unittest.SkipTest("book/cdepe.mdx 打不开（没装 readmdict==0.1.1？）")

    def test_garage_noun(self):
        self.assertEqual(self.dic.lookup("garage")["noun"], ["ɡəˈrɑːʒ"])

    def test_history_noun_keeps_dots_and_flap(self):
        self.assertEqual(self.dic.lookup("history")["noun"], ["ˈhɪs.t̬ɚ.i"])

    def test_record_verb(self):
        self.assertEqual(self.dic.lookup("record")["verb"], ["rɪˈkɔːrd"])

    def test_unknown_word(self):
        self.assertEqual(self.dic.lookup("zzxqvbnotaword"), {})

    def test_inflection_pages_give_nothing(self):
        self.assertEqual(self.dic.lookup("cars"), {})      # @@@LINK=car
        self.assertEqual(self.dic.lookup("talked"), {})    # 页面里是 talk 的块

    def test_pages(self):
        self.assertTrue(self.dic.pages("water"))
        self.assertEqual(self.dic.pages("zzzzqx"), [])


if __name__ == "__main__":
    unittest.main()
