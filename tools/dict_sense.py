#!/usr/bin/env python3
"""剑桥词条（本地 book/cdepe.mdx，经 dict_ipa.Dictionary.pages 取出）→ 义项。只用标准库。

- senses_from_entry(html, word=None, phrases=False)：剑桥高阶段（data-id="cald4"）每个词性块里的义项：指引词、CEFR 等级、
  英文释义、中文、例句（英文和中文）、phrase（短语块里的义项是短语标题，没写标题是 ""；不在短语块里是 None）。
  派生词（pr runon）、习语块不收；
  短语块（a lot (of) 这种）默认也不收，phrases=True 才收（整理时用；小窗用默认）。
  word 的过滤同 dict_ipa.us_ipa_from_entry。
- choose_sense(blocks)：挑一个义项；sense_list(blocks)：带中文的义项编号；pick_example(sense)：挑一个例句；
  accept_zh(blocks)：判听卡用的中文。
- phrase_senses(html, phrase)：短语（带空格的词）的义项，结构同 senses_from_entry；整理时用。
  短语动词、短语块照 phrases=True 取，习语块（phrases=True 也不收）另外读；词性块本身的义项不在里面。
- phrasal_verb_links(html)：词条页"Phrasal verbs"一栏列的短语动词 [(链接的键, 标题)]，讲词时找有等级的搭配用。
- pick_listen_example(sense)：念给用户听写的词典例句（没有括号、斜线这类注解），没有合适的返回 None。
类名见 CLS、SKIP，在真实词条上确认过：义项的中文在 def 里面、例句的中文在 eg 里面，
所以文字归最里层的角色；指引词带括号，取出来去掉。"更多例句"折叠区（example dexample、li 里的 eg）不收。
"""
import html.parser
import re

SECTION_ID = "cald4"
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
CLS = {
    "block": {"pr", "entry-body__el"}, "header": {"pos-header"}, "group": {"dsense"},
    "sense": {"def-block", "ddef_block"}, "def": {"def", "ddef_d"}, "examp": {"examp", "dexamp"},
    "hw": {"hw", "dhw"}, "pos": {"pos", "dpos"}, "var": {"v", "dv"}, "gw": {"guideword", "dsense_gw"},
    "level": {"epp-xref", "dxref"}, "trans": {"trans", "dtrans"}, "eg": {"eg", "deg"},
}
SKIP = ("runon", "phrase-block", "idiom-block")
ZH_SPLIT = re.compile(r"[；;，,、/]")
ZH_NOTE = re.compile(r"[（(][^）)]*[）)]")
MAX_EXAMPLE_WORDS = 12
LISTEN_LIMITS = (12, 20)                    # 听写用的例句：先找不超过 12 个词的，没有再找不超过 20 个词的
LISTEN_BAD = re.compile(r"[()\[\]/=]")      # 念出来是乱的：(= wash) 这类注解、high/low 这类二选一


def _norm(text):
    return " ".join((text or "").split()).lower()


def _unwrap(text):
    """去掉最外层的一对括号：(MONEY) → MONEY，(THING(S)) → THING(S)。"""
    text = text.strip()
    if text[:1] in "(（" and text[-1:] in ")）":
        text = text[1:-1].strip()
    return text


class _SenseParser(html.parser.HTMLParser):
    """div、span 各一个栈，结束标签按栈弹出；角色是 None 的标签只占位。"""

    def __init__(self, phrases=False):
        super().__init__(convert_charrefs=True)
        self.phrases = phrases
        self.skip = tuple(s for s in SKIP if not (phrases and s == "phrase-block"))
        self.blocks, self.divs, self.spans, self.buf = [], [], [], {}
        self.block = self.sense = self.example = self.gw = self.phrase = self.phrase_level = None
        self.pv = False                       # 当前块是短语动词（pv-block）：词头在 h2 里

    def _inside(self, name):
        return any(r and r[0] == name for r in self.divs)

    def _section(self):
        return next((r[1] for r in reversed(self.divs) if r and r[0] == "section"), None)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = set((a.get("class") or "").split())
        if tag == "div":
            self.divs.append(self._div_role(a, cls))
        elif tag == "h2" and self.pv and "headword" in cls and self.block is not None and self.block["hw"] is None:
            self.buf["pvhw"] = ""                 # 短语动词的词头：<h2 class="headword"><b>make up for <span>something</span></b>
        elif tag == "span":
            role = self._span_role(cls)
            if role:
                self.buf[role] = ""
            self.spans.append(role)

    def _div_role(self, a, cls):
        if "dictionary" in cls and "data-id" in a:
            self.block = self.sense = self.example = None
            return ("section", a["data-id"])
        if self._section() != SECTION_ID or self._inside("skip"):
            return None
        if any(s in cls for s in self.skip):
            return ("skip", None)
        if "phrase-block" in cls and self.block is not None:    # 只有 phrases=True 才走到这里
            self.phrase, self.phrase_level = "", None
            return ("phrase", None)
        pv = self.phrases and "pv-block" in cls                 # 短语动词页：外面的 entry-body__el 不带 pr
        if CLS["block"] <= cls or pv:
            self.block = {"hw": None, "vars": [], "pos": [], "senses": []}
            self.blocks.append(self.block)
            self.sense = self.example = self.gw = None
            self.pv = pv
            return ("block", None)
        if self.block is None:
            return None
        if CLS["header"] <= cls and not self.block["senses"]:
            return ("header", None)
        if CLS["group"] <= cls:
            self.gw = None
            return ("group", None)
        if CLS["sense"] <= cls:
            self.sense = {"gw": self.gw, "level": None, "en": "", "zh": None, "examples": [],
                          "phrase": self.phrase}         # 不在短语块里是 None；短语块没写标题是 ""
            self.block["senses"].append(self.sense)
            self.example = None
            return ("sense", None)
        if CLS["def"] <= cls and self.sense is not None:
            self.buf["def"] = ""
            return ("def", None)
        if CLS["examp"] <= cls and self.sense is not None:
            self.example = {"en": "", "zh": None}
            self.sense["examples"].append(self.example)
            return ("examp", None)
        return None

    def _span_role(self, cls):
        if self.block is None or self._section() != SECTION_ID or self._inside("skip"):
            return None
        if self._inside("header"):
            if CLS["hw"] <= cls and self.block["hw"] is None:
                return "hw"
            if CLS["pos"] <= cls:
                return "pos"
            if "spellvar" in cls:
                return "spellvar"
            if CLS["var"] <= cls and "spellvar" in self.spans:
                return "var"
            return None
        if CLS["gw"] <= cls:
            return "gw"
        if "phrase-title" in cls and self._inside("phrase"):
            return "ptitle"
        if CLS["level"] <= cls and self.sense is None and self._inside("phrase"):
            level = next((c for c in cls if c in LEVELS), None)     # fair enough 的 B2 标在标题旁边
            self.phrase_level = self.phrase_level or level
            return None
        if self.sense is None:
            return None
        if CLS["level"] <= cls:
            level = next((c for c in cls if c in LEVELS), None)
            if level and self.sense["level"] is None:
                self.sense["level"] = level
            return None
        if CLS["trans"] <= cls:
            return "trans"
        if CLS["eg"] <= cls and self.example is not None:
            return "eg"
        return None

    def handle_endtag(self, tag):
        if tag == "div":
            role = self.divs.pop() if self.divs else None
            if not role:
                return
            if role[0] == "def" and self.sense is not None:
                self.sense["en"] = " ".join(self.buf.pop("def", "").split()).rstrip(":").strip()
            elif role[0] == "examp":
                self.example = None
            elif role[0] == "sense":
                if self.sense is not None and self.sense["level"] is None and self._inside("phrase"):
                    self.sense["level"] = self.phrase_level        # 义项自己没标等级，用短语标题旁边的
                self.sense = self.example = None
            elif role[0] == "phrase":
                self.phrase = self.phrase_level = None
            elif role[0] in ("block", "section"):
                self.block = self.sense = self.example = None
                self.pv = False
            return
        if tag == "h2" and "pvhw" in self.buf:
            text = " ".join(self.buf.pop("pvhw").split())
            if self.block is not None and text:
                self.block["hw"] = text
            return
        if tag != "span" or not self.spans:
            return
        role = self.spans.pop()
        if not role or self.block is None:
            return
        text = " ".join(self.buf.pop(role, "").split())
        if role == "hw":
            self.block["hw"] = text
        elif role == "pos" and text:
            self.block["pos"].append(text)
        elif role == "var":
            self.block["vars"].append(text)
        elif role == "gw":
            self.gw = _unwrap(text) or None                  # 真实词条写成 (<span>MONEY</span>)
        elif role == "ptitle":
            self.phrase = text                               # 标题里的 <b>、obj 这些内层标签的文字都收进来
        elif role == "trans" and text and self.sense is not None:
            if self.example is not None:
                self.example["zh"] = self.example["zh"] or text
            elif self.sense["zh"] is None:
                self.sense["zh"] = text
        elif role == "eg" and self.example is not None:
            self.example["en"] = text

    def handle_data(self, data):
        for role in reversed(self.spans):    # 最里层的角色先收：例句的中文 trans 嵌在 eg 里面
            if role and role in self.buf:
                self.buf[role] += data
                return
        if "pvhw" in self.buf:
            self.buf["pvhw"] += data
            return
        if "def" in self.buf and self._inside("def"):
            self.buf["def"] += data


def senses_from_entry(html_text, word=None, phrases=False):
    parser = _SenseParser(phrases)
    parser.feed(html_text or "")
    parser.close()
    want = None if word is None else _norm(word)
    return [b for b in parser.blocks
            if want is None or want in {_norm(b["hw"]), *(_norm(v) for v in b["vars"])}]


def _rank(sense):
    return LEVELS.index(sense["level"]) if sense["level"] in LEVELS else len(LEVELS)


def choose_sense(blocks):
    """只看带中文的义项（单词卡要中文；词典里有的义项没有中文，比如 bank 动词的 IN SPORT）。
    在全部词性块里挑：有例句的优先，
    CEFR 等级最低（没标等级的排最后），同级按词典顺序。返回 (块, 义项)；没有带中文的义项返回 None。"""
    pool = [(block, sense) for block in blocks for sense in block["senses"] if sense["zh"]]
    if not pool:
        return None
    with_eg = [(block, sense) for block, sense in pool if any(e["en"] for e in sense["examples"])]
    return min(with_eg or pool, key=lambda pair: _rank(pair[1]))


def sense_list(blocks):
    """带中文的义项按词典顺序从 1 编号：[(n, 块, 义项), …]。lookup.py 列给用户挑、vocab.py redo 词:编号 按它取，两边编号一致。"""
    out = []
    for block in blocks:
        for sense in block["senses"]:
            if sense["zh"]:
                out.append((len(out) + 1, block, sense))
    return out


def pick_example(sense):
    """不超过 12 个词的例句里取第一个；都太长就取第一个；没有例句返回 None。"""
    examples = [e for e in sense["examples"] if e["en"]]
    short = [e for e in examples if len(e["en"].split()) <= MAX_EXAMPLE_WORDS]
    return (short or examples or [None])[0]


def accept_zh(blocks):
    """所有义项的中文：去掉括号里的注释，按 ；;，,、/ 拆开，去重、保持顺序。
    整条中文都在括号里的（gonna 这类），去掉括号用整条。"""
    out = []
    for block in blocks:
        for sense in block["senses"]:
            zh = sense["zh"] or ""
            parts = [p.strip() for p in ZH_SPLIT.split(ZH_NOTE.sub("", zh))]
            if not any(parts):
                parts = [_unwrap(zh)]
            for part in parts:
                if part and part not in out:
                    out.append(part)
    return out


# ---------- 短语（整理时用） ----------

PLACEHOLDERS = {"someone", "something", "someone's", "something's", "somebody", "somewhere", "sb", "sth"}


class _IdiomParser(_SenseParser):
    """剑桥的习语页：外层 pr idiom-block 套里层 idiom-block，词头在 di-title 的 h2 里（同短语动词，所以借 pv 那条路收），
    词性在 di-info 的 pos 里（不在 pos-header 里）。phrases=True 不收习语块，所以这里另外读。
    只收习语块：词条页的词性块、短语动词页都不在这里收，免得和 senses_from_entry 重复。"""

    def _div_role(self, a, cls):
        if self._section() == SECTION_ID and not self._inside("skip") and "idiom-block" in cls:
            if "pr" in cls:
                return None                       # 外层的 pr idiom-block：块是里面那层
            self.block = {"hw": None, "vars": [], "pos": [], "senses": []}
            self.blocks.append(self.block)
            self.sense = self.example = self.gw = None
            self.pv = True                        # 词头在 h2 里，同短语动词
            return ("block", None)
        if CLS["block"] <= cls:
            return None                           # 词条页的词性块不收：那是 senses_from_entry 的事
        return super()._div_role(a, cls)

    def _span_role(self, cls):
        if (self.block is not None and self._section() == SECTION_ID and not self._inside("skip")
                and not self._inside("header") and CLS["pos"] <= cls and not self.block["senses"]
                and not self.block["pos"]):
            return "pos"
        return super()._span_role(cls)


def _alternatives(text):
    """标题里斜线连着的实词拆成几种写法：enter/get into the spirit → enter into the spirit、get into the spirit
    。几处斜线就排列组合。占位词（someone/something）不在这里拆，_phrase_forms
    会把它们去掉。"""
    out = [[]]
    for w in text.split():
        parts = [p for p in w.split("/") if p]
        if len(parts) > 1 and not set(parts) <= PLACEHOLDERS:
            out = [o + [p] for o in out for p in parts]
        else:
            out = [o + [w] for o in out]
    return {" ".join(o) for o in out}


def _phrase_forms(hw):
    """短语词头能对上的写法：a lot (of) 对得上 a lot (of)、a lot of、a lot；figure something/someone out 对得上
    figure out；enter/get into the spirit 对得上 enter into the spirit、get into the spirit。"""
    hw, forms = _norm(hw), set()
    for base in _alternatives(hw) | {hw}:                 # 原样（带斜线的）也算
        forms |= {base, _norm(re.sub(r"[()]", "", base)), _norm(re.sub(r"\([^)]*\)", "", base))}
    return forms | {" ".join(w for w in f.split() if not set(w.split("/")) <= PLACEHOLDERS) for f in forms}


def phrase_senses(html_text, phrase):
    """词头对得上 phrase 的短语：[{"hw", "vars", "pos", "senses"}]，义项的结构同 senses_from_entry。
    - 短语动词（pv-block）和词条里的短语块（phrase-block）照 senses_from_entry(phrases=True) 取：
      短语动词是整块（里面嵌的小短语，比如 give up hope，也收进来）；短语块按标题归成一块，词性用它所在的词性块的
      （同 sense_list）。
    - 习语（idiom-block）phrases=True 也不收，用 _IdiomParser 另外读，排在后面（同一页上 hold on 的习语在短语动词后面）。
    词条页的词性块本身（义项的 phrase 是 None 的）不在这里，所以和 senses_from_entry 的默认结果不重复。"""
    want = _norm(phrase)
    out = []
    for b in senses_from_entry(html_text, phrases=True):
        if b["pos"][:1] == ["phrasal verb"]:
            if b["hw"] and want in _phrase_forms(b["hw"]):
                out.append(b)
            continue
        group = None
        for s in b["senses"]:
            if not s["phrase"] or want not in _phrase_forms(s["phrase"]):
                group = None
                continue
            if group is None or group["hw"] != s["phrase"]:
                group = {"hw": s["phrase"], "vars": [], "pos": list(b["pos"]), "senses": []}
                out.append(group)
            group["senses"].append(s)
    parser = _IdiomParser()
    parser.feed(html_text or "")
    parser.close()
    return out + [b for b in parser.blocks if b["hw"] and want in _phrase_forms(b["hw"])]


# ---------- 讲词、听卡用 ----------

class _XrefParser(html.parser.HTMLParser):
    """词条页"Phrasal verbs"一栏（div class="xref phrasal_verbs …"）里的链接：<a href="entry://flip-off"> 里是
    <span class="x-h">flip <span class="obj">someone</span> off</span>。只看剑桥高阶段（cald4）。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.divs, self.links, self.href, self.text = [], [], None, None

    def _section(self):
        return next((r[1] for r in reversed(self.divs) if r and r[0] == "section"), None)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = set((a.get("class") or "").split())
        if tag == "div":
            if "dictionary" in cls and "data-id" in a:
                self.divs.append(("section", a["data-id"]))
            elif {"xref", "phrasal_verbs"} <= cls:
                self.divs.append(("pv", None))
            else:
                self.divs.append(None)
        elif (tag == "a" and self._section() == SECTION_ID and any(r and r[0] == "pv" for r in self.divs)
              and (a.get("href") or "").startswith("entry://")):
            self.href, self.text = a["href"][len("entry://"):], ""

    def handle_endtag(self, tag):
        if tag == "div" and self.divs:
            self.divs.pop()
        elif tag == "a" and self.href is not None:
            title = " ".join(self.text.split())
            if title:
                self.links.append((self.href, title))
            self.href = self.text = None

    def handle_data(self, data):
        if self.href is not None:
            self.text += data


def phrasal_verb_links(html_text):
    """词条页"Phrasal verbs"一栏列的短语动词：[(链接的键, 标题)]，键可以直接拿去 Dictionary.pages 查。"""
    parser = _XrefParser()
    parser.feed(html_text or "")
    parser.close()
    return parser.links


def pick_listen_example(sense):
    """听卡念的词典例句：没有括号、方括号、斜线、等号的里面，先取不超过 12 个词的第一个，没有再取不超过
    20 个词的第一个；都没有返回 None（这时听卡念台词）。"""
    clean = [e for e in sense["examples"] if e["en"] and not LISTEN_BAD.search(e["en"])]
    for limit in LISTEN_LIMITS:
        for e in clean:
            if len(e["en"].split()) <= limit:
                return dict(e)
    return None
