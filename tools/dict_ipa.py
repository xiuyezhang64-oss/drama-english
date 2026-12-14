#!/usr/bin/env python3
"""剑桥在线英汉双解词典（本地 book/cdepe.mdx，要自己准备，本仓库不带）→ 按词性分组的美式音标，剑桥原样。

- us_ipa_from_entry(html, word=None)：从一个词条的 HTML 里取"剑桥高阶"段（data-id="cald4"）每个词性块头部的美式音标，
  只用标准库。保留音节点 .、闪音 t̬ 和重音符号；上标的可省略音（<span class="sp dsp">ə</span>）写成上标字母 ᵊ。
  给了 word 时，只留词头或头部拼写变体（also okay、US usually gray）等于 word 的块：屈折形式（cars、printers）
  在词典里跳到原形的页面，talked 这样的页面里也是 talk 的块，那些读音不是这个词的。
- Dictionary(path).lookup(word)：{词性: [音标, ...]}，查不到是 {}；键是 @@@LINK= 的跟着跳一次。
  只按记录块偏移解压需要的那一块，不整本解码。Dictionary(path).pages(word)：词条 HTML 原样，给 dict_sense 用。
- open_default(root)：打开 <root>/book/cdepe.mdx；没有文件、没装 readmdict、文件坏了都返回 None。

需要 readmdict==0.1.1，只在打开词典时才导入。它的包 __init__ 没装 python-lzo 就 SystemExit，
这里先登记一个空包再导入子模块 readmdict.readmdict；导入时它会往 stdout 打一行字，要收掉（每个命令只能输出一行 JSON）。
"""
import bisect
import contextlib
import html.parser
import importlib
import importlib.util
import io
import os
import struct
import sys
import types
import unicodedata
import zlib

SECTION_ID = "cald4"          # 剑桥高阶；cacd（剑桥美语学术）写法不同，不取
DEFAULT_PATH = ("book", "cdepe.mdx")
LINK = "@@@LINK="
BAD_CHARS = "/#"              # 词典自己的录入错误（multichannel 的 ...spə/spl、peer-reviewed 的 #）：这样的读法不要
SUPERSCRIPT = {"ə": "ᵊ", "r": "ʳ", "j": "ʲ", "t": "ᵗ", "d": "ᵈ", "n": "ⁿ",
               "h": "ʰ", "w": "ʷ", "l": "ˡ", "s": "ˢ", "k": "ᵏ", "p": "ᵖ",
               "i": "ⁱ", "ɪ": "ᶦ", "e": "ᵉ"}    # ᵊ ʳ ʲ ᵗ ᵈ ⁿ ʰ ʷ ˡ ˢ ᵏ ᵖ ⁱ ᶦ ᵉ
BLOCK_CACHE = 8


def superscript(text):
    """可省略音 → 上标字母；表里没有的写成 (x)。附加符号（t<sp>̬ə</sp> 里的 ̬）属于前一个音，原样留着。"""
    out, unknown = [], ""
    for ch in text:
        if ch in SUPERSCRIPT or unicodedata.combining(ch):
            if unknown:
                out.append(f"({unknown})")
                unknown = ""
            out.append(SUPERSCRIPT.get(ch, ch))
        elif not ch.isspace():
            unknown += ch
    if unknown:
        out.append(f"({unknown})")
    return "".join(out)


def _norm(text):
    return " ".join((text or "").split()).lower()


class _EntryParser(html.parser.HTMLParser):
    """逐个收 cald4 段里的词性块：词头、头部拼写变体、词性、头部第一个有音标的美式读音。

    段、块、头部都按 div 的嵌套深度判断起止；头部到 <div class="pos-body"> 为止，释义里的读音不算。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.divs = []        # 每个打开的 div：("section", id) / ("block", None) / ("header", None) / None
        self.spans = []       # 每个打开的 span：角色名或 None
        self.block = None
        self.header = False
        self.buf = {}
        self.capturing = False
        self.readings = []

    # ---- 当前在哪 ----
    def _section(self):
        return next((d[1] for d in reversed(self.divs) if d and d[0] == "section"), None)

    def _in(self, role):
        return role in self.spans

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = set((a.get("class") or "").split())
        if tag == "div":
            role = None
            if "dictionary" in cls and "data-id" in a:
                role = ("section", a["data-id"])
                self.block, self.header, self.capturing = None, False, False
            elif {"pr", "entry-body__el"} <= cls and self._section() == SECTION_ID:
                # 只认 <div class="pr entry-body__el">：短语动词页的 <div class="entry-body__el clrd ...">
                # 头部是 "phrasal verb with 原形"，读音是原形动词的
                self.block = {"hw": None, "vars": [], "pos": [], "us": None, "headed": False}
                self.blocks.append(self.block)
                self.header, self.capturing = False, False
                role = ("block", None)
            elif "pos-header" in cls and self.block is not None and not self.block["headed"]:
                # 只认块里的第一个 pos-header：释义里的派生词（pr runon）也有 pos-header，那是别的词
                self.header = self.block["headed"] = True
                role = ("header", None)
            elif "pos-body" in cls:
                self.header = False
            self.divs.append(role)
            return
        if tag != "span":
            return
        role = None
        if self.header:
            if {"hw", "dhw"} <= cls and self.block["hw"] is None:
                role = "hw"
            elif {"pos", "dpos"} <= cls:
                role = "pos"
            elif "spellvar" in cls:
                role = "spellvar"
            elif "irreg-infls" in cls:
                role = "infls"
            elif {"v", "dv"} <= cls and self._in("spellvar") and not self._in("infls"):
                role = "var"
            elif {"us", "dpron-i"} <= cls and self.block["us"] is None and not self.capturing:
                role, self.capturing, self.readings = "us", True, []
            elif "ipa" in cls and self.capturing:
                role = "ipa"
            elif {"sp", "dsp"} <= cls and self._in("ipa"):
                role = "sp"
        if role:
            self.buf[role] = ""
        self.spans.append(role)

    def handle_endtag(self, tag):
        if tag == "div":
            if not self.divs:
                return
            role = self.divs.pop()
            if role and role[0] == "header":
                self.header = False
            elif role and role[0] in ("block", "section"):
                self.block, self.header = None, False
            return
        if tag != "span" or not self.spans:
            return
        role = self.spans.pop()
        if not role or self.block is None:
            return
        text = self.buf.pop(role, "")
        if role == "hw":
            self.block["hw"] = text
        elif role == "pos":
            if text.strip():
                self.block["pos"].append(text.strip())
        elif role == "var":
            self.block["vars"].append(text)
        elif role == "sp":
            self.buf["ipa"] = self.buf.get("ipa", "") + superscript(text)
        elif role == "ipa":
            if text.strip():
                self.readings.append(text.strip())
        elif role == "us":
            self.capturing = False
            if self.readings:
                self.block["us"] = self.readings

    def handle_data(self, data):
        if not self.header:
            return
        for role in ("sp", "ipa", "var", "pos", "hw"):    # 最里层的角色先收：sp 在 ipa 里面
            if role in self.buf and self._in(role):
                self.buf[role] += data
                return


def us_ipa_from_entry(html_text, word=None):
    """[(词性, 美式音标), ...]，只来自 cald4 段，按出现顺序；一个块头部有几个词性就各出一条，没有词性的是 ""。
    word 不为 None 时，只留词头或头部拼写变体（spellvar 里的 v）等于 word 的块（不分大小写、空白压成一个）；
    不规则变化（irreg-infls）和释义里的变体不算。带 / 或 # 的读法是词典的录入错误，丢掉。"""
    parser = _EntryParser()
    parser.feed(html_text or "")
    parser.close()
    want = None if word is None else _norm(word)
    out = []
    for b in parser.blocks:
        if not b["us"]:
            continue
        if want is not None and want not in {_norm(b["hw"]), *(_norm(v) for v in b["vars"])}:
            continue
        readings = [r for r in b["us"] if not any(c in r for c in BAD_CHARS)]
        for pos in b["pos"] or [""]:
            out += [(pos, r) for r in readings]
    return out


# ---------- 读 MDX：readmdict 只用来读键表，记录按块解压 ----------

def _import_readmdict():
    """导入 readmdict.readmdict（跳过包的 __init__）。导入时它打的字收掉，不让漏到 stdout / stderr。"""
    mod = sys.modules.get("readmdict.readmdict")
    if mod is not None:
        return mod
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        shim = None
        if "readmdict" not in sys.modules:
            spec = importlib.util.find_spec("readmdict")
            if spec is None or not spec.submodule_search_locations:
                raise ImportError("没装 readmdict：python -m pip install readmdict==0.1.1")
            shim = types.ModuleType("readmdict")
            shim.__path__ = list(spec.submodule_search_locations)
            sys.modules["readmdict"] = shim
        try:
            return importlib.import_module("readmdict.readmdict")
        except BaseException:
            if shim is not None and sys.modules.get("readmdict") is shim:
                del sys.modules["readmdict"]
            raise


class Dictionary:
    def __init__(self, path):
        rm = _import_readmdict()
        with contextlib.redirect_stdout(io.StringIO()):    # 读键表出错时 readmdict 会 print
            mdx = rm.MDX(path)
        self.path = path
        self._encoding = mdx._encoding or "UTF-8"
        width, fmt = mdx._number_width, mdx._number_format
        keys = mdx._key_list
        self._offsets = [off for off, _ in keys]
        self._index = {}
        for i, (_, key) in enumerate(keys):
            self._index.setdefault(_norm(key.decode("utf-8", "ignore")), []).append(i)
        with open(path, "rb") as f:
            f.seek(mdx._record_block_offset)
            head = f.read(4 * width)
            n_blocks = struct.unpack(fmt, head[:width])[0]
            pair = fmt + fmt[1:]
            info = f.read(n_blocks * 2 * width)
            pos = f.tell()
        self._blocks, start = [], 0
        for comp, decomp in struct.iter_unpack(pair, info):
            self._blocks.append((pos, comp, start, decomp))
            pos += comp
            start += decomp
        self._starts = [b[2] for b in self._blocks]
        self._cache = {}

    def _block(self, n):
        if n not in self._cache:
            pos, comp, _, _ = self._blocks[n]
            with open(self.path, "rb") as f:
                f.seek(pos)
                data = f.read(comp)
            kind = data[:4]
            if kind == b"\x02\x00\x00\x00":
                raw = zlib.decompress(data[8:])
            elif kind == b"\x00\x00\x00\x00":
                raw = data[8:]
            else:
                raise ValueError(f"不支持的记录块压缩方式 {kind!r}（只支持 zlib 和不压缩）")
            if len(self._cache) >= BLOCK_CACHE:
                self._cache.pop(next(iter(self._cache)))
            self._cache[n] = raw
        return self._cache[n]

    def _record(self, i):
        off = self._offsets[i]
        n = bisect.bisect_right(self._starts, off) - 1
        start = self._blocks[n][2]
        data = self._block(n)
        end = self._offsets[i + 1] - start if i + 1 < len(self._offsets) else len(data)
        return data[off - start:min(end, len(data))].decode(self._encoding, "ignore").strip("\x00").strip()

    def _pages(self, key, hops=1):
        for i in self._index.get(key, []):
            rec = self._record(i)
            if rec.startswith(LINK):
                if hops:
                    yield from self._pages(_norm(rec[len(LINK):]), hops - 1)
            else:
                yield rec

    def pages(self, word):
        """这个词的词条 HTML（键是 @@@LINK= 的跟着跳一次），给 dict_sense 用；查不到是 []。"""
        key = _norm(word)
        return list(self._pages(key)) if key else []

    def lookup(self, word):
        """{词性: [美式音标, ...]}，同一词性里去重、保持顺序；查不到是 {}。"""
        key = _norm(word)
        out = {}
        if not key:
            return out
        for page in self._pages(key):
            for pos, ipa in us_ipa_from_entry(page, word=key):
                readings = out.setdefault(pos, [])
                if ipa not in readings:
                    readings.append(ipa)
        return out


def open_default(root):
    """打开 <root>/book/cdepe.mdx。文件不存在、readmdict 导入失败、文件读不了，都返回 None（这时没有剑桥音标）。"""
    path = os.path.join(root, *DEFAULT_PATH)
    if not os.path.isfile(path):
        return None
    try:
        return Dictionary(path)
    except (Exception, SystemExit):    # readmdict 的包 __init__ 会 SystemExit；词典坏了是各种异常
        return None
