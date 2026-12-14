"""dict_sense 单测：用自己构造的小段 HTML，词是虚构的。读真实词典的用例只在 book/cdepe.mdx 存在时跑。

ENTRY 照真实词条的嵌套写：义项的中文在 def 里面，例句的中文在 eg 里面，
指引词带括号；"更多例句"折叠区、短语块、SMART Vocabulary 都不该收进来。
"""
import contextlib
import io
import os
import re
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import dict_sense  # noqa: E402

ENTRY = """
<div class="pr dictionary" data-id="cald4">
 <div class="pr entry-body__el">
  <div class="pos-header dpos-h"><span class="headword dhw"><span class="hw dhw">blorp</span></span>
   <span class="pos dpos">verb</span></div>
  <div class="pos-body">
   <div class="pr dsense"><h3 class="dsense_h"><span class="hw dsense_hw">blorp</span> <span class="pos dsense_pos">verb</span>
     <span class="guideword dsense_gw">(<span>TOUCH</span>)</span></h3>
    <div class="sense-body dsense_b">
     <div class="def-block ddef_block">
      <div class="ddef_h"><span class="def-info ddef-info"><span class="epp-xref dxref B2">B2</span></span>
       <div class="def ddef_d db">to touch something <a href="#">lightly</a>: <span class="trans dtrans zh">轻碰；轻触</span></div></div>
      <div class="def-body ddef_b">
       <div class="examp dexamp"><span class="eg deg">She blorped the glass. <span class="trans dtrans zh">她轻碰了一下杯子。</span></span></div>
       <div class="daccord"><ul><li class="eg dexamp hax">They blorped it again.</li></ul>
        <span class="ti"><span class="example dexample">He blorped the door.</span>他轻碰了门。</span></div>
      </div>
     </div>
    </div>
   </div>
   <div class="pr dsense"><h3 class="dsense_h"><span class="guideword dsense_gw">(<span>ANNOY</span>)</span></h3>
    <div class="sense-body dsense_b">
     <div class="def-block ddef_block">
      <div class="ddef_h"><span class="def-info ddef-info"><span class="epp-xref dxref A2">A2</span></span>
       <div class="def ddef_d db">to <span class="nondv-xref dnondv-xref">annoy</span> someone <span class="trans dtrans zh">打扰，烦扰</span></div></div>
      <div class="def-body ddef_b">
       <div class="examp dexamp"><span class="eg deg">Sorry to blorp you.<span class="trans dtrans zh">抱歉打扰你。</span></span></div>
       <div class="examp dexamp"><span class="eg deg">Please don't blorp the people who are working very hard in the office today.</span></div>
      </div>
     </div>
     <div class="pr phrase-block dphrase-block"><div class="phrase-body dphrase_b"><div class="def-block ddef_block">
      <div class="ddef_h"><div class="def ddef_d db">to annoy someone a lot <span class="trans dtrans zh">烦死</span></div></div>
     </div></div></div>
    </div>
    <div class="smartt daccord"><span class="hw haf">snarf</span></div>
   </div>
   <div class="pr runon"><div class="def-block ddef_block"><div class="def ddef_d db">a person who blorps</div></div></div>
  </div>
 </div>
 <div class="pr entry-body__el">
  <div class="pos-header dpos-h"><span class="hw dhw">blorp</span> <span class="pos dpos">noun</span></div>
  <div class="pos-body"><div class="pr dsense dsense-noh"><div class="sense-body dsense_b"><div class="def-block ddef_block">
   <div class="ddef_h"><div class="def ddef_d db">a light touch<span class="trans dtrans zh">轻触（口语）</span></div></div>
  </div></div></div></div>
 </div>
 <div class="xref idioms"><div class="item"><span class="phrase">blorp around</span></div></div>
</div>
<div class="pr dictionary" data-id="cacd">
 <div class="pr entry-body__el"><div class="pos-header"><span class="hw dhw">blorp</span></div>
  <div class="def-block ddef_block"><div class="def ddef_d db">ignored</div></div></div>
</div>
"""

# 计划最初预期的写法：中文跟在 def、eg 后面，不在里面。两种都要能取。
SIBLINGS = """
<div class="pr dictionary" data-id="cald4"><div class="pr entry-body__el">
 <div class="pos-header"><span class="hw dhw">quib</span> <span class="pos dpos">noun</span></div>
 <div class="pr dsense"><div class="def-block ddef_block">
  <div class="ddef_h"><div class="def ddef_d db">a small box</div></div>
  <div class="def-body ddef_b"><span class="trans dtrans dtrans-se">小盒子</span>
   <div class="examp dexamp"><span class="eg deg">Put it in the quib.</span>
    <span class="trans dtrans dtrans-se hdb">把它放进小盒子。</span></div>
  </div>
 </div></div>
</div></div>
"""


# 跨词性块：第一块（形容词）是 A2，第二块（名词）是 A1。原来只看第一块，会挑到形容词。
CROSS = """
<div class="pr dictionary" data-id="cald4">
 <div class="pr entry-body__el"><div class="pos-header"><span class="hw dhw">zib</span> <span class="pos dpos">adjective</span></div>
  <div class="pr dsense"><div class="def-block ddef_block">
   <div class="ddef_h"><span class="epp-xref dxref A2">A2</span><div class="def ddef_d db">kind to people<span class="trans dtrans zh">和善的</span></div></div>
   <div class="def-body ddef_b"><div class="examp dexamp"><span class="eg deg">She is very zib.<span class="trans dtrans zh">她很和善。</span></span></div></div>
  </div></div></div>
 <div class="pr entry-body__el"><div class="pos-header"><span class="hw dhw">zib</span> <span class="pos dpos">noun</span></div>
  <div class="pr dsense"><div class="def-block ddef_block">
   <div class="ddef_h"><span class="epp-xref dxref A1">A1</span><div class="def ddef_d db">a type of thing<span class="trans dtrans zh">种类</span></div></div>
   <div class="def-body ddef_b"><div class="examp dexamp"><span class="eg deg">What zib of music?<span class="trans dtrans zh">什么类型的音乐？</span></span></div></div>
  </div></div></div>
</div>
"""

# 短语块：标题里有 obj 这种内层 span，标题后面跟着标签（informal），标签不算标题。
PHRASES = """
<div class="pr dictionary" data-id="cald4">
 <div class="pr entry-body__el"><div class="pos-header"><span class="hw dhw">zob</span> <span class="pos dpos">noun</span></div>
  <div class="pr dsense"><span class="guideword dsense_gw">(<span>AMOUNT</span>)</span>
   <div class="def-block ddef_block">
    <div class="ddef_h"><div class="def ddef_d db">a set of things<span class="trans dtrans zh">一批</span></div></div>
    <div class="def-body ddef_b"><div class="examp dexamp"><span class="eg deg">One zob of washing.<span class="trans dtrans zh">一批要洗的衣服。</span></span></div></div>
   </div>
   <div class="pr phrase-block dphrase-block"><div class="phrase-head dphrase_h">
     <span class="phrase-title dphrase-title"><b>a zob <span class="obj dobj">of</span></b></span>
     <span class="phrase-info dphrase-info"><span class="lab dlab"><span class="usage dusage">informal</span></span></span></div>
    <div class="phrase-body dphrase_b"><div class="def-block ddef_block">
     <div class="ddef_h"><span class="epp-xref dxref A1">A1</span><div class="def ddef_d db">a large amount<span class="trans dtrans zh">大量，许多</span></div></div>
     <div class="def-body ddef_b"><div class="examp dexamp"><span class="eg deg">She eats zobs of fruit.<span class="trans dtrans zh">她吃很多水果。</span></span></div></div>
    </div></div></div>
   <div class="def-block ddef_block">
    <div class="ddef_h"><div class="def ddef_d db">a piece of land<span class="trans dtrans zh">一块地</span></div></div>
   </div>
   <div class="pr phrase-block dphrase-block"><div class="phrase-head dphrase_h">
     <span class="phrase-title dphrase-title"><b>zob it</b></span>
     <span class="phrase-info dphrase-info"><span class="epp-xref dxref B2">B2</span> <span class="lab dlab">UK</span></span></div>
    <div class="phrase-body dphrase_b"><div class="def-block ddef_block">
     <div class="ddef_h"><div class="def ddef_d db">said to agree<span class="trans dtrans zh">行吧</span></div></div>
    </div></div></div>
  </div></div>
</div>
"""

# 短语动词：剑桥里是 pv-block，词头写在 h2 里，外面的 entry-body__el 不带 pr。
PHRASAL = """
<div class="pr dictionary" data-id="cald4"><div class="entry-body"><div class="entry-body__el clrd"><div class="pr relativDiv">
 <div class="pv-block">
  <div class="di-title"><h2 class="headword tw-bw dhw dpos-h_hw"><b>zob up for <span class="obj dobj">something</span></b></h2></div>
  <span class="di-info"><div class="pos-header dpos-h"><span class="pos dpos">phrasal verb</span> with <span class="hw dhw">zob</span></div></span>
  <div class="pos-body"><div class="pr dsense"><div class="def-block ddef_block">
   <div class="ddef_h"><span class="epp-xref dxref B2">B2</span><div class="def ddef_d db">to make something better<span class="trans dtrans zh">弥补</span></div></div>
   <div class="def-body ddef_b"><div class="examp dexamp"><span class="eg deg">Nothing can zob up for it.</span></div></div>
  </div></div></div>
 </div>
</div></div></div></div>
"""


class PhraseAndCrossBlockTest(unittest.TestCase):
    def test_choose_looks_at_every_part_of_speech_block(self):
        block, sense = dict_sense.choose_sense(dict_sense.senses_from_entry(CROSS, word="zib"))
        self.assertEqual((block["pos"], sense["zh"]), (["noun"], "种类"))

    def test_without_examples_the_lowest_level_across_blocks_wins(self):
        entry = re.sub(r'<div class="def-body ddef_b">.*?</div></div>', "", CROSS)
        _, sense = dict_sense.choose_sense(dict_sense.senses_from_entry(entry, word="zib"))
        self.assertEqual(sense["zh"], "种类")

    def test_a_sense_with_an_example_beats_a_lower_level_one_without(self):
        entry = CROSS.replace('<div class="examp dexamp"><span class="eg deg">What zib of music?'
                              '<span class="trans dtrans zh">什么类型的音乐？</span></span></div>', "")
        _, sense = dict_sense.choose_sense(dict_sense.senses_from_entry(entry, word="zib"))
        self.assertEqual(sense["zh"], "和善的")

    def test_phrase_blocks_are_off_by_default(self):
        (block,) = dict_sense.senses_from_entry(PHRASES, word="zob")
        self.assertEqual([s["zh"] for s in block["senses"]], ["一批", "一块地"])
        self.assertEqual([s["phrase"] for s in block["senses"]], [None, None])
        self.assertEqual(dict_sense.senses_from_entry(PHRASAL), [])

    def test_phrase_senses_carry_the_phrase_title(self):
        (block,) = dict_sense.senses_from_entry(PHRASES, word="zob", phrases=True)
        self.assertEqual([(s["zh"], s["phrase"]) for s in block["senses"]],
                         [("一批", None), ("大量，许多", "a zob of"), ("一块地", None), ("行吧", "zob it")])
        phrase = block["senses"][1]
        self.assertEqual((phrase["gw"], phrase["level"]), ("AMOUNT", "A1"))
        self.assertEqual(phrase["examples"], [{"en": "She eats zobs of fruit.", "zh": "她吃很多水果。"}])

    def test_a_phrase_level_next_to_the_title_goes_to_its_senses(self):
        (block,) = dict_sense.senses_from_entry(PHRASES, word="zob", phrases=True)
        self.assertEqual([s["level"] for s in block["senses"]], [None, "A1", None, "B2"])

    def test_phrasal_verb_pages(self):
        (block,) = dict_sense.senses_from_entry(PHRASAL, phrases=True)
        self.assertEqual((block["hw"], block["pos"]), ("zob up for something", ["phrasal verb"]))
        (sense,) = block["senses"]
        self.assertEqual((sense["level"], sense["zh"], sense["examples"][0]["en"]), ("B2", "弥补", "Nothing can zob up for it."))
        self.assertEqual(dict_sense.senses_from_entry(PHRASAL, word="zob", phrases=True), [])

    def test_choose_can_pick_a_phrase_sense(self):
        _, sense = dict_sense.choose_sense(dict_sense.senses_from_entry(PHRASES, word="zob", phrases=True))
        self.assertEqual((sense["zh"], sense["phrase"]), ("大量，许多", "a zob of"))

    def test_phrases_add_to_accept_zh(self):
        blocks = dict_sense.senses_from_entry(ENTRY, word="blorp", phrases=True)
        self.assertEqual(len(blocks[0]["senses"]), 3)                      # runon 照旧不收
        self.assertEqual(dict_sense.accept_zh(blocks), ["轻碰", "轻触", "打扰", "烦扰", "烦死"])
        self.assertEqual(blocks[0]["senses"][2]["phrase"], "")              # 这个短语块没写标题：空字符串，不是 None
        self.assertIsNone(blocks[0]["senses"][0]["phrase"])

    def test_sense_list_numbers_senses_with_chinese_in_dictionary_order(self):
        entry = ENTRY.replace('<span class="trans dtrans zh">轻碰；轻触</span>', "")
        listed = dict_sense.sense_list(dict_sense.senses_from_entry(entry, word="blorp", phrases=True))
        self.assertEqual([(n, s["zh"]) for n, _, s in listed], [(1, "打扰，烦扰"), (2, "烦死"), (3, "轻触（口语）")])
        self.assertEqual(listed[2][1]["pos"], ["noun"])


class SensesTest(unittest.TestCase):
    def setUp(self):
        self.blocks = dict_sense.senses_from_entry(ENTRY, word="blorp")

    def test_only_cald4_blocks_in_order(self):
        self.assertEqual([b["pos"] for b in self.blocks], [["verb"], ["noun"]])

    def test_sense_fields(self):
        touch, annoy = self.blocks[0]["senses"]
        self.assertEqual((touch["gw"], touch["level"], touch["en"], touch["zh"]),
                         ("TOUCH", "B2", "to touch something lightly", "轻碰；轻触"))
        self.assertEqual(touch["examples"], [{"en": "She blorped the glass.", "zh": "她轻碰了一下杯子。"}])
        self.assertEqual(annoy["examples"][1]["zh"], None)

    def test_runon_senses_are_skipped(self):
        self.assertEqual(len(self.blocks[0]["senses"]), 2)

    def test_other_headwords_are_filtered_out(self):
        self.assertEqual(dict_sense.senses_from_entry(ENTRY, word="blorps"), [])

    def test_choose_lowest_level_sense_with_an_example(self):
        block, sense = dict_sense.choose_sense(self.blocks)
        self.assertEqual((block["pos"], sense["gw"]), (["verb"], "ANNOY"))

    def test_choose_first_sense_when_no_examples(self):
        block, sense = dict_sense.choose_sense(self.blocks[1:])
        self.assertEqual(sense["en"], "a light touch")
        self.assertIsNone(dict_sense.pick_example(sense))

    def test_choose_skips_senses_without_chinese(self):
        entry = ENTRY.replace('<span class="trans dtrans zh">打扰，烦扰</span>', "")
        _, sense = dict_sense.choose_sense(dict_sense.senses_from_entry(entry, word="blorp"))
        self.assertEqual(sense["gw"], "TOUCH")       # ANNOY 等级更低，但没有中文
        no_zh = [{"pos": ["verb"], "senses": [{"gw": None, "level": "A1", "en": "x", "zh": None, "examples": []}]}]
        self.assertIsNone(dict_sense.choose_sense(no_zh))

    def test_pick_short_example(self):
        _, sense = dict_sense.choose_sense(self.blocks)
        self.assertEqual(dict_sense.pick_example(sense)["en"], "Sorry to blorp you.")

    def test_accept_zh_splits_and_dedups(self):
        self.assertEqual(dict_sense.accept_zh(self.blocks), ["轻碰", "轻触", "打扰", "烦扰"])

    def test_only_the_outer_brackets_of_a_guideword_are_removed(self):
        entry = ENTRY.replace("(<span>TOUCH</span>)", "(<span>OBJECT(S)</span>)")
        self.assertEqual(dict_sense.senses_from_entry(entry, word="blorp")[0]["senses"][0]["gw"], "OBJECT(S)")

    def test_accept_zh_keeps_a_meaning_that_is_all_in_brackets(self):
        blocks = [{"senses": [{"zh": "（某个词的口语写法）"}, {"zh": "小盒子（口语）"}]}]
        self.assertEqual(dict_sense.accept_zh(blocks), ["某个词的口语写法", "小盒子"])

    def test_text_inside_other_spans_stays_in_the_definition(self):
        self.assertEqual(self.blocks[0]["senses"][1]["en"], "to annoy someone")
        self.assertIsNone(self.blocks[1]["senses"][0]["gw"])

    def test_translation_after_the_definition_and_example_also_works(self):
        (block,) = dict_sense.senses_from_entry(SIBLINGS, word="quib")
        (sense,) = block["senses"]
        self.assertEqual((sense["en"], sense["zh"]), ("a small box", "小盒子"))
        self.assertEqual(sense["examples"], [{"en": "Put it in the quib.", "zh": "把它放进小盒子。"}])


@unittest.skipUnless(os.path.isfile(os.path.join(ROOT, "book", "cdepe.mdx")), "没有本地剑桥词典")
class RealDictionaryTest(unittest.TestCase):
    """读真实词典：只在本地有词典文件时跑。只检查结构，不比对词典原文。"""

    @classmethod
    def setUpClass(cls):
        import dict_ipa
        with contextlib.redirect_stdout(io.StringIO()):
            cls.dic = dict_ipa.open_default(ROOT)
        if cls.dic is None:
            raise unittest.SkipTest("book/cdepe.mdx 打不开（没装 readmdict==0.1.1？）")

    def blocks(self, word, phrases=False):
        return [b for page in self.dic.pages(word)
                for b in dict_sense.senses_from_entry(page, word=word, phrases=phrases)]

    def test_phrase_blocks_come_out_with_titles_when_asked(self):
        plain = [s for b in self.blocks("lot") for s in b["senses"]]
        rich = [s for b in self.blocks("lot", phrases=True) for s in b["senses"]]
        self.assertFalse(any(s["phrase"] for s in plain))
        self.assertTrue(any(s["phrase"] and s["zh"] and s["level"] for s in rich))
        self.assertGreater(len(rich), len(plain))

    def test_phrasal_verb_pages_have_their_own_headword(self):
        blocks = [b for page in self.dic.pages("make up for") for b in dict_sense.senses_from_entry(page, phrases=True)]
        pv = [b for b in blocks if (b["hw"] or "").startswith("make up for")]
        self.assertTrue(pv)
        self.assertTrue(any("phrasal verb" in b["pos"] for b in pv))
        self.assertTrue(any(s["zh"] for b in pv for s in b["senses"]))

    def test_a_common_word_has_senses_with_chinese(self):
        blocks = self.blocks("water")
        self.assertTrue(any(s["zh"] for b in blocks for s in b["senses"]))
        self.assertIsNotNone(dict_sense.choose_sense(blocks))

    def test_guidewords_and_examples_come_out_clean(self):
        blocks = self.blocks("bank")
        senses = [s for b in blocks for s in b["senses"]]
        self.assertTrue(any(s["gw"] for s in senses))
        self.assertFalse(any("(" in (s["gw"] or "") for s in senses))                     # 指引词去掉了括号
        self.assertGreater(sum(1 for s in senses if s["zh"]), len(senses) // 2)          # 有的义项词典里本来没中文
        self.assertTrue(dict_sense.choose_sense(blocks)[1]["zh"])
        examples = [e for s in senses for e in s["examples"]]
        self.assertTrue(examples)
        self.assertFalse(any(re.search(r"[一-鿿]", e["en"]) for e in examples))   # 例句中文没拼进英文
        self.assertTrue(any(e["zh"] for e in examples))

    def test_slash_phrase_titles_are_found(self):
        # spirit 词条里的短语标题写成 enter/get into the spirit，原来两种写法都查不到
        for phrase in ("get into the spirit", "enter into the spirit"):
            found = [b for page in self.dic.pages(phrase) for b in dict_sense.phrase_senses(page, phrase)]
            self.assertTrue(found, phrase)
            self.assertTrue(any(s["zh"] for b in found for s in b["senses"]))

    def test_phrasal_verb_links_open_their_pages(self):
        links = [link for page in self.dic.pages("come") for link in dict_sense.phrasal_verb_links(page)]
        self.assertGreater(len(links), 20)
        self.assertTrue(any(dict_sense.phrase_senses(p, title)
                            for key, title in links[:5]
                            for p in self.dic.pages(key) or self.dic.pages(key.replace("-", " "))))


# 照真实的短语页写：短语动词是 pv-block，词头在 h2 里，
# 词性在 pos-header 里；习语和固定短语是外层 pr idiom-block 套里层 idiom-block，词性在 di-info 里。
# 词条里的短语块、短语动词的简单写法用上面的 PHRASES、PHRASAL。
PV_PAGE = """<div class="pr dictionary" data-id="cald4"><div class="pr relativDiv"><div class="pv-block">
 <div class="di-title"><h2 class="headword tw-bw dhw dpos-h_hw "><b>zorp <span class="obj">something/someone</span> out</b></h2></div>
 <span class="di-info"><div class="pos-header dpos-h"><span class="anc-info-head danc-info-head"><span class="pos dpos">phrasal verb</span>
 with <span class="hw dhw">zorp</span></span><span class="pos dpos">verb</span></div></span>
 <span class="pv-body dpv-body"><div class="pr dsense "><h3 class="dsense_h"><span class="guideword dsense_gw"> (<span>RUIN</span>) </span></h3>
  <div class="sense-body dsense_b"><div class="def-block ddef_block "><div class="ddef_h"><div class="def ddef_d db">to ruin something
  completely: <span class="trans dtrans zh">彻底搞砸</span></div></div><div class="def-body ddef_b"><div class="examp dexamp">
  <span class="eg deg">We zorped it out.<span class="trans dtrans zh">我们把它彻底搞砸了。</span></span></div></div></div></div></div>
  <div class="smartt daccord"><ul><li><span class="results"><span class="hw haf">blorp</span> <span class="pos">idiom</span></span></li></ul></div>
 </span></div></div></div>"""
IDIOM_PAGE = """<div class="pr dictionary" data-id="cald4"><div class="pr idiom-block"><div class="idiom-block">
 <div class="di-title"><h2 class="headword tw-bw dhw dpos-h_hw "><b>a blorp (of)</b></h2></div>
 <span class="di-info"><span class="pos dpos">phrase</span></span>
 <span class="phrase-di-body dphrase-di-body"><div class="def-block ddef_block "><div class="ddef_h"><span class="def-info ddef-info">
 <span class="epp-xref dxref A2">A2</span></span><div class="def ddef_d db">a large number: <span class="trans dtrans zh">大量</span></div></div>
 </div></span></div></div></div>"""


class PhraseSensesTest(unittest.TestCase):
    def test_phrasal_verb_page(self):
        (b,) = dict_sense.phrase_senses(PV_PAGE, "zorp out")
        self.assertEqual((b["hw"], b["pos"][0]), ("zorp something/someone out", "phrasal verb"))
        (s,) = b["senses"]
        self.assertEqual((s["gw"], s["en"], s["zh"]), ("RUIN", "to ruin something completely", "彻底搞砸"))
        self.assertEqual(s["examples"], [{"en": "We zorped it out.", "zh": "我们把它彻底搞砸了。"}])

    def test_idiom_page_matches_with_and_without_the_bracketed_word(self):
        for phrase in ("a blorp", "a blorp of", "A  Blorp (of)"):
            (b,) = dict_sense.phrase_senses(IDIOM_PAGE, phrase)
            self.assertEqual((b["pos"], b["senses"][0]["zh"], b["senses"][0]["level"]), (["phrase"], "大量", "A2"))
        self.assertEqual(dict_sense.phrase_senses(IDIOM_PAGE, "blorp of"), [])

    def test_phrase_blocks_in_a_word_entry_are_grouped_by_title(self):
        (b,) = dict_sense.phrase_senses(PHRASES, "a zob of")
        self.assertEqual((b["hw"], b["pos"]), ("a zob of", ["noun"]))
        self.assertEqual([(s["zh"], s["level"], s["gw"]) for s in b["senses"]], [("大量，许多", "A1", "AMOUNT")])
        (b,) = dict_sense.phrase_senses(PHRASES, "zob it")
        self.assertEqual([s["zh"] for s in b["senses"]], ["行吧"])
        self.assertEqual(dict_sense.phrase_senses(PHRASES, "zob"), [])     # 词性块本身的义项不在这里

    def test_phrasal_verbs_come_from_the_words_module_parser(self):
        (b,) = dict_sense.phrase_senses(PHRASAL, "zob up for")
        self.assertEqual((b["hw"], [s["zh"] for s in b["senses"]]), ("zob up for something", ["弥补"]))
        self.assertEqual(dict_sense.phrase_senses(PHRASAL, "zob up"), [])

    def test_word_pages_are_read_as_before(self):
        self.assertEqual(dict_sense.senses_from_entry(IDIOM_PAGE, word="a blorp"), [])
        self.assertEqual(dict_sense.senses_from_entry(IDIOM_PAGE, phrases=True), [])
        self.assertEqual(dict_sense.senses_from_entry(PV_PAGE, word="zorp out"), [])
        self.assertEqual(dict_sense.phrase_senses(ENTRY, "blorp"), [])     # 词条页的词性块不归它管


# 短语标题里斜线连着的实词（剑桥写成 enter/get into the spirit）：两种写法都要对得上
SLASH_PHRASES = """
<div class="pr dictionary" data-id="cald4">
 <div class="pr entry-body__el"><div class="pos-header"><span class="hw dhw">zib</span> <span class="pos dpos">noun</span></div>
  <div class="pr dsense">
   <div class="def-block ddef_block"><div class="ddef_h"><div class="def ddef_d db">a feeling<span class="trans dtrans zh">心情</span></div></div></div>
   <div class="pr phrase-block dphrase-block"><div class="phrase-head dphrase_h">
     <span class="phrase-title dphrase-title"><b>enter/get into the zib</b></span></div>
    <div class="phrase-body dphrase_b"><div class="def-block ddef_block">
     <div class="ddef_h"><div class="def ddef_d db">to take part with energy<span class="trans dtrans zh">全心投入</span></div></div>
    </div></div></div>
  </div></div>
</div>
"""

# 词条页的"Phrasal verbs"一栏（照真实的 flip 词条写）：只收剑桥高阶段里这一栏的链接
XREF = """<div class="pr dictionary" data-id="cald4"><div class="pr entry-body__el">
 <div class="xref phrasal_verbs hax dxref-w lmt-25 lmb-25"><h3 class="bb"><strong class="xref-title dxref-t">Phrasal verbs</strong></h3>
  <div class="hax lp-10 lb lb-cm lbt0"><div class="lcs">
   <div class="item lc lc1" data-position="1"><a href="entry://zorp-off" title="meaning of zorp someone off"><span class="x-h dx-h">zorp <span class="obj dobj">someone</span> off</span></a></div>
   <div class="item lc lc1" data-position="2"><a href="entry://zorp-out" title="meaning of zorp out"><span class="x-h dx-h">zorp out</span></a></div>
  </div></div></div>
 <div class="xref idioms hax"><div class="item"><a href="entry://zorp-the-zib"><span class="x-h dx-h">zorp the zib</span></a></div></div>
</div></div>
<div class="pr dictionary" data-id="cacd"><div class="xref phrasal_verbs"><div class="item"><a href="entry://zorp-up"><span class="x-h">zorp up</span></a></div></div></div>"""


class SlashPhraseTest(unittest.TestCase):
    def test_slash_alternatives_in_a_title_each_match(self):
        for phrase in ("get into the zib", "enter into the zib", "enter/get into the zib"):
            (b,) = dict_sense.phrase_senses(SLASH_PHRASES, phrase)
            self.assertEqual((b["hw"], b["senses"][0]["zh"]), ("enter/get into the zib", "全心投入"))
        self.assertEqual(dict_sense.phrase_senses(SLASH_PHRASES, "get the zib"), [])

    def test_placeholders_are_still_dropped_and_several_slashes_combine(self):
        self.assertIn("zorp out", dict_sense._phrase_forms("zorp something/someone out"))
        self.assertTrue({"zorp in", "zorp together"} <= dict_sense._phrase_forms("zorp in/together"))
        self.assertTrue({"a b d", "a c e"} <= dict_sense._phrase_forms("a b/c d/e"))


class PhrasalVerbLinksTest(unittest.TestCase):
    def test_only_the_phrasal_verbs_list_of_the_cald4_section(self):
        self.assertEqual(dict_sense.phrasal_verb_links(XREF), [("zorp-off", "zorp someone off"), ("zorp-out", "zorp out")])
        self.assertEqual(dict_sense.phrasal_verb_links(ENTRY), [])


class ListenExampleTest(unittest.TestCase):
    @staticmethod
    def sense(*ens):
        return {"examples": [{"en": e, "zh": "中文"} for e in ens]}

    def test_short_clean_example_first(self):
        s = self.sense("I've got to zorp (= fix) it.", "We zorp it every single day of the week and then some more.",
                       "Zorp it.")
        self.assertEqual(dict_sense.pick_listen_example(s), {"en": "Zorp it.", "zh": "中文"})

    def test_a_longer_clean_example_when_there_is_no_short_one(self):
        long = "We zorp it every single day of the week and then we zorp it again."      # 15 个词
        self.assertEqual(dict_sense.pick_listen_example(self.sense("high/low zorps", long))["en"], long)

    def test_none_when_nothing_fits(self):
        self.assertIsNone(dict_sense.pick_listen_example(self.sense("a [zorp]", " ".join(["zorp"] * 21), "")))
        self.assertIsNone(dict_sense.pick_listen_example({"examples": []}))


if __name__ == "__main__":
    unittest.main()
