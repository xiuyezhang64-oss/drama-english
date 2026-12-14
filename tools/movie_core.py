#!/usr/bin/env python3
"""看剧学英语的纯逻辑：不开窗口、不联网；除了 export_subs 调 ffmpeg 以外，只读写本地文件。
只用标准库和本目录的 dict_ipa、dict_sense、words（它们导入时也只用标准库）。

- 采集用：read_frame、parse_message、clicked_word、file_from_title、episode_from_file、click_record、append_line
- 字幕用：parse_srt、read_srt、norm_text、find_cue、zh_for、looks_english、looks_chinese、subs_paths、
  list_videos、export_subs、ensure_subs
- 原形用：build_lemma_index、lemma_index_path、read_lemma_index、refresh_lemma_index、lemmas
- 小窗用：lookup、ecdict_rows、lookup_ecdict、popup_lines；中文字幕里的译注另取：notes_for
- 整理用：clean_line、word_spans、tokens、occurrence、locate、nonspeech、lyric_only、new_turn、unclear、
  sentence_span、EpisodeSubs、cover_warning、lemma_families、word_forms、read_subtlex、subtlex_stats、full_entry、
  full_senses、pull_entries、ecdict_entry、number_senses、more_phrases
"""
import bisect
import csv
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import time
import unicodedata

import dict_ipa
import dict_sense
import words

PREFIX = "p:Dictionary,PopupSearch3,"
MAX_FRAME = 1000000
TITLE_SUFFIX = " - LLPlayer"
VIDEO_EXT = (".mkv", ".mp4", ".avi", ".mov", ".webm", ".m4v", ".ts", ".wmv", ".flv")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0     # CREATE_NO_WINDOW：从采集程序里调 ffmpeg 时不闪黑窗口
EP_RE = re.compile(r"S(\d{1,2})\s*E(\d{1,3})", re.I)
LINE_RE = re.compile(r"\r\n|\n|\r")
TS_RE = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
TAG_RE = re.compile(r"<[^>]+>|\{\\[^}]*\}")
MAX_SENSES = 3
MAX_SENSE_CHARS = 40
POS_ZH = {
    "noun": "名词", "verb": "动词", "adjective": "形容词", "adverb": "副词", "phrasal verb": "短语动词",
    "preposition": "介词", "pronoun": "代词", "conjunction": "连词", "exclamation": "感叹词",
    "determiner": "限定词", "modal verb": "情态动词", "auxiliary verb": "助动词", "idiom": "习语", "number": "数词",
    "n.": "名词", "v.": "动词", "vt.": "动词", "vi.": "动词", "a.": "形容词", "adj.": "形容词", "adv.": "副词",
    "prep.": "介词", "pron.": "代词", "conj.": "连词", "int.": "感叹词",
}
# ECDICT 的 exchange 列里变形的种类：p 过去式、d 过去分词、i 现在分词、3 第三人称单数、s 复数、r 比较级、t 最高级
LEMMA_KINDS = "pdi3srt"
VERB_KINDS = frozenset("pdi3")
LEMMA_INDEX_VERSION = 1
NO_RANK = 10 ** 9


# ---------- 消息 ----------

def read_frame(stream):
    """读一条消息：4 字节小端长度，后面是 UTF-8 正文。流正常结束返回 None；头或正文不完整、长度不合法抛 ValueError。"""
    head = stream.read(4)
    if not head:
        return None
    if len(head) < 4:
        raise ValueError("消息头不完整")
    (n,) = struct.unpack("<i", head)
    if n < 0 or n > MAX_FRAME:
        raise ValueError(f"消息长度不合法：{n}")
    body = b""
    while len(body) < n:
        chunk = stream.read(n - len(body))
        if not chunk:
            raise ValueError("消息正文不完整")
        body += chunk
    return body.decode("utf-8", errors="replace")


def parse_message(text):
    """("click", 位置, 这条字幕) 或 ("other", 去掉外层引号的原文)。
    LLPlayer 在消息外面套一对引号，里面不转义：字幕里可以有引号、逗号、换行。"""
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1]
    if text.startswith(PREFIX):
        off, sep, cue = text[len(PREFIX):].partition(",")
        if sep and off.strip().isdigit():
            return ("click", int(off), cue)
    return ("other", text)


# ---------- 取词 ----------

def is_sep(ch):
    """LLPlayer 的分词：空白，或者除 ' 和 - 以外的标点，都是分隔符。"""
    return ch.isspace() or (ch not in "'-" and unicodedata.category(ch).startswith("P"))


def _u16len(text):
    return sum(2 if ord(ch) > 0xFFFF else 1 for ch in text)


def _py_index(text, units):
    """C# 的字符串下标按 UTF-16 码元数：换成 Python 的下标。越界或落在一个字符中间返回 -1。"""
    n = 0
    for i, ch in enumerate(text):
        if n == units:
            return i
        n += 2 if ord(ch) > 0xFFFF else 1
    return -1


def _word_from(text, i):
    """text[i] 起到下一个分隔符为止；i 不是一个词的开头返回 None。"""
    if i < 0 or i >= len(text) or is_sep(text[i]) or (i > 0 and not is_sep(text[i - 1])):
        return None
    j = i
    while j < len(text) and not is_sep(text[j]):
        j += 1
    return text[i:j]


def _word_around(text, i):
    """包含 text[i] 的那个词；i 越界或落在分隔符上返回 None。"""
    if i < 0 or i >= len(text) or is_sep(text[i]):
        return None
    a = b = i
    while a > 0 and not is_sep(text[a - 1]):
        a -= 1
    while b < len(text) and not is_sep(text[b]):
        b += 1
    return text[a:b]


def _in_lines(cue, units, pick):
    """位置不算换行符的数法（屏幕字幕控件）：一行一行往下数，落在哪一行就在那一行里取。"""
    for line in LINE_RE.split(cue):
        size = _u16len(line)
        if units < size:
            return pick(line, _py_index(line, units))
        units -= size
    return None


def _untag(word):
    """去掉粘在词上的标记；什么都不剩就不算词（None）。有的字幕轨把斜体直接写成文字里的 <i>…</i>，LLPlayer 原样显示，
    位置也把它们算进去；而 < 和 > 不是标点、不断词，所以它眼里的"词"是 "<i>Hello"、"there<"（后面的 /i> 被 / 断开了）、
    "i>Hello" 这样的。"""
    if not word:
        return None
    return TAG_RE.sub("", word).rpartition(">")[2].partition("<")[0] or None


def clicked_word(cue, offset):
    """LLPlayer 给的位置（从 1 开始）→ (word, alt)。
    屏幕字幕控件的位置不算换行符，侧边栏控件的位置算换行符，而采集程序不知道自己是哪个实例，所以两种都试：
    只有一种落在词的开头就用它；两种都落在词的开头而且不同，word 是不算换行的那个、alt 是算换行的那个；
    都不是词的开头，就取不算换行时包含这个位置的词；还取不到是 (None, None)。单行字幕两种数法相同。
    位置按 LLPlayer 发来的原文数（标记也算），取出来的词再去掉粘着的标记（_untag）。"""
    units = offset - 1
    flat = _untag(_in_lines(cue, units, _word_from))
    raw = _untag(_word_from(cue, _py_index(cue, units)))
    if flat and raw and flat != raw:
        return flat, raw
    if flat or raw:
        return flat or raw, None
    return _untag(_in_lines(cue, units, _word_around)), None


# ---------- 哪一集 ----------

def file_from_title(title):
    """LLPlayer 主窗口的标题"文件名 - LLPlayer"→ 文件名；不是这种标题返回 None。"""
    if title and title.endswith(TITLE_SUFFIX) and len(title) > len(TITLE_SUFFIX):
        return title[:-len(TITLE_SUFFIX)]
    return None


def episode_from_file(name):
    """文件名 → (剧名, 集号)。集号是 S01E02 这种写法；文件名里没有就是 None，剧名用去掉视频扩展名的文件名。"""
    stem = name[:name.rfind(".")] if name.lower().endswith(VIDEO_EXT) else name
    m = EP_RE.search(stem)
    if not m:
        return stem.strip(), None
    show = stem[:m.start()].strip(" -_.") or stem.strip()
    return show, f"S{int(m.group(1)):02d}E{int(m.group(2)):02d}"


def show_slug(show):
    """剧名 → 目录名：小写，非字母数字换成 -。全是中文这类转不出来的，用内容的哈希。"""
    slug = re.sub(r"[^a-z0-9]+", "-", (show or "").lower()).strip("-")
    return slug or "show-" + hashlib.sha1((show or "").encode("utf-8")).hexdigest()[:8]


# ---------- 点词记录 ----------

def click_id(ts, file, offset, cue):
    raw = "\x1f".join([ts, file or "", str(offset), cue])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def click_record(ts, file, offset, cue):
    """一条点词记录。ts 是带时区的 ISO 时间；file 是窗口标题里的文件名，认不出来时是 None。只记事实，不做判断。"""
    word, alt = clicked_word(cue, offset)
    show, ep = episode_from_file(file) if file else (None, None)
    return {"v": 1, "id": click_id(ts, file, offset, cue), "ts": ts, "file": file, "show": show, "ep": ep,
            "word": word, "alt": alt, "offset": offset, "cue": cue}


def append_line(path, line, timeout=2.0):
    """加锁往 path 追加一行。屏幕字幕和侧边栏各有一个采集实例，会同时写同一个文件：Python 的追加模式在
    Windows 上不是原子的，同一瞬间写会互相覆盖，所以先锁住同名 .lock 文件的第一个字节。
    等锁超过 timeout 秒抛 TimeoutError。"""
    import msvcrt

    os.makedirs(os.path.dirname(path), exist_ok=True)
    deadline = time.monotonic() + timeout
    with open(os.path.splitext(path)[0] + ".lock", "a+b") as lock:
        while True:
            try:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"等 {os.path.basename(path)} 的文件锁超时")
                time.sleep(0.02)
        try:
            with open(path, "ab") as f:
                f.write(line.rstrip("\r\n").encode("utf-8") + b"\n")
                f.flush()
                os.fsync(f.fileno())
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def load_config(home):
    """config.json 的 movie 段；没有文件、不是合法 JSON、没有这一段，都返回 {}。"""
    try:
        with open(os.path.join(home, "config.json"), encoding="utf-8-sig") as f:
            cfg = json.load(f).get("movie")
    except (OSError, ValueError, AttributeError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


# ---------- 字幕 ----------

def norm_text(text):
    return " ".join((text or "").split())


def parse_srt(text):
    """SRT 的文字 → [{"start": 秒, "end": 秒, "text": 文字}]，按文件顺序。去掉 <i>、<font …>、{\\an8} 这类标记，
    文字里的换行保留；去掉标记以后是空的字幕条不要。"""
    cues = []
    for block in re.split(r"\n\s*\n", LINE_RE.sub("\n", text)):
        lines = block.split("\n")
        for i, line in enumerate(lines):
            m = TS_RE.search(line)
            if not m:
                continue
            g = [int(x) for x in m.groups()]
            body = TAG_RE.sub("", "\n".join(x for x in lines[i + 1:] if x.strip())).strip()
            if body:
                cues.append({"start": g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000,
                             "end": g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000, "text": body})
            break
    return cues


def read_srt(path):
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return parse_srt(f.read())


def find_cue(cues, text, near=None):
    """点的是哪一条：(下标, ambiguous)。去掉标记、空白压成一个空格以后比文字；找不到是 (None, False)。
    text 是 LLPlayer 发来的那条字幕，可能带着轨里原样写的 <i>…</i>（这部剧的英文轨 17.5% 的字幕带）；
    cues 是 parse_srt 的结果，标记已经去掉了。
    同一集里有几条文字相同时 ambiguous 是 True：取 near（上一次对上的下标）之后最近的一条，后面没有就取最后一条；
    没给 near 取第一条。"""
    want = norm_text(TAG_RE.sub("", text or ""))
    hits = [i for i, c in enumerate(cues) if norm_text(c["text"]) == want] if want else []
    if not hits:
        return None, False
    if len(hits) == 1:
        return hits[0], False
    if near is None:
        return hits[0], True
    later = [i for i in hits if i >= near]
    return (later[0] if later else hits[-1]), True


# 中文轨里整条在括号里的是字幕组的译注（解释双关这类，第 1 季 53 条），不是这句台词的中文。台词中间的括号小注
# （比如"[啤酒]"）是台词的一部分，不动。
ZH_NOTE_RE = re.compile(r"^\s*[\[【（(].*[\]】）)]\s*$", re.S)
# 中文轨里画面上打的人名条（"张三&李四"：几个短的中文名用 & 连起来，一季有 5 条）和字幕组信息（一季有 3 条）不是
# 台词的中文，也不是译注，取中文时都跳过。台词里的 &（"我从小就喜欢听甲&乙唱的歌"）不算。
ZH_NAMES_RE = re.compile(r"^[一-鿿·・]{1,6}(?:\s*&\s*[一-鿿·・]{1,6})+$")
ZH_CREDIT_RE = re.compile(r"字幕组|QQ群|本影片由")


def zh_caption(text):
    """这条中文字幕是画面上的人名条或字幕组信息，不是台词。"""
    t = norm_text(TAG_RE.sub("", text or ""))
    return bool(ZH_NAMES_RE.match(t) or ZH_CREDIT_RE.search(t))


def _overlap_idx(zh_cues, start, end, notes):
    """和 [start, end] 时间重叠的中文字幕的下标（规则见 zh_for）。"""
    out = []
    for i, z in enumerate(zh_cues):
        if bool(ZH_NOTE_RE.match(z["text"])) != notes or zh_caption(z["text"]):
            continue
        overlap = min(end, z["end"]) - max(start, z["start"])
        if overlap > 0 and (overlap >= 0.5 * (z["end"] - z["start"]) or overlap >= 0.5 * (end - start)):
            out.append(i)
    return out


def _overlapping(zh_cues, start, end, notes, skip=()):
    texts = [norm_text(zh_cues[i]["text"]) for i in _overlap_idx(zh_cues, start, end, notes) if i not in skip]
    return " ".join(t for t in texts if t) or None


def zh_for(zh_cues, start, end):
    """和英文字幕 [start, end] 时间重叠的中文字幕：重叠要占其中一条时长的一半以上；几条就用空格连起来。
    没有返回 None。中英文分句不一样，所以可能多半句或少半句。整条在括号里的译注不算（混进来的译注有的不是那一句的），要看用 notes_for。"""
    return _overlapping(zh_cues, start, end, notes=False)


def notes_for(zh_cues, start, end):
    """同一段时间里字幕组的译注（整条在括号里的中文字幕），规则同 zh_for；没有返回 None。"""
    return _overlapping(zh_cues, start, end, notes=True)


def _ratio(cues, pred):
    chars = [ch for c in cues for ch in c["text"] if not ch.isspace()]
    return sum(1 for ch in chars if pred(ch)) / len(chars) if chars else 0.0


def looks_english(cues):
    return _ratio(cues, lambda ch: ch.isascii()) >= 0.9


def looks_chinese(cues):
    return _ratio(cues, lambda ch: "一" <= ch <= "鿿") >= 0.5


def subs_paths(home, file):
    """这个视频的英文、中文字幕导出到哪：movie/subs/<剧名的目录名>/<集号>.en.srt 和 .zh.srt；
    没有集号时用文件名转成的短名。"""
    show, ep = episode_from_file(file)
    base = os.path.join(home, "movie", "subs", show_slug(show), ep or show_slug(show))
    return base + ".en.srt", base + ".zh.srt"


def list_videos(dirs):
    out = []
    for d in dirs or []:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        out += [os.path.join(d, n) for n in names if n.lower().endswith(VIDEO_EXT)]
    return out


def find_video(dirs, file):
    for d in dirs or []:
        path = os.path.join(d, file)
        if os.path.isfile(path):
            return path
    return None


def export_subs(video, en_path, zh_path, en_stream=4, zh_stream=3, run=subprocess.run):
    """用 ffmpeg 把视频里的两条字幕轨导出成 SRT。成功返回 None，失败返回一句原因，不抛异常。
    先导到临时文件，检查英文那份像英文、中文那份像中文，才改成正式的名字：不会留下导错轨的文件。"""
    os.makedirs(os.path.dirname(en_path), exist_ok=True)
    tag = f".tmp{os.getpid()}.srt"
    en_tmp, zh_tmp = en_path[:-len(".srt")] + tag, zh_path[:-len(".srt")] + tag
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", video,
           "-map", f"0:{en_stream}", en_tmp, "-map", f"0:{zh_stream}", zh_tmp]
    try:
        # stdin 给空的：采集程序的 stdin 是 LLPlayer 发消息的管道，ffmpeg 继承了它会卡到下一条消息来为止，
        # 再读走消息里的一个字节，采集程序读到坏的消息长度就退出了
        proc = run(cmd, capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except OSError as e:
        return f"运行不了 ffmpeg：{e}"
    try:
        if proc.returncode != 0 or not (os.path.isfile(en_tmp) and os.path.isfile(zh_tmp)):
            err = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            return "ffmpeg 导出失败：" + (err[-1] if err else f"退出码 {proc.returncode}")
        if not looks_english(read_srt(en_tmp)):
            return f"第 {en_stream} 条轨不像英文字幕：检查 config.json 的 movie.en_stream"
        if not looks_chinese(read_srt(zh_tmp)):
            return f"第 {zh_stream} 条轨不像中文字幕：检查 config.json 的 movie.zh_stream"
        os.replace(en_tmp, en_path)
        os.replace(zh_tmp, zh_path)
        return None
    finally:
        for tmp in (en_tmp, zh_tmp):
            if os.path.exists(tmp):
                os.remove(tmp)


def ensure_subs(home, cfg, file, run=subprocess.run):
    """(英文字幕路径, 中文字幕路径, 问题)。导出过就直接给路径；没导出过就在 cfg["video_dirs"] 里按文件名找视频来导。
    导不了时两个路径是 None，问题是一句原因。"""
    en_path, zh_path = subs_paths(home, file)
    if os.path.isfile(en_path) and os.path.isfile(zh_path):
        return en_path, zh_path, None
    video = find_video(cfg.get("video_dirs"), file)
    if video is None:
        return None, None, f"在 config.json 的 movie.video_dirs 里找不到 {file}"
    problem = export_subs(video, en_path, zh_path, cfg.get("en_stream", 4), cfg.get("zh_stream", 3), run=run)
    return (None, None, problem) if problem else (en_path, zh_path, None)


# ---------- 原形："变形 → 原形"的反查表 ----------

def _rank(row):
    """ECDICT 一行的词频排名 (frq, bnc)：frq 是当代语料库的，bnc 是英国国家语料库的；数字越小越常用，没有的记 NO_RANK。"""
    out = []
    for key in ("frq", "bnc"):
        try:
            n = int(row.get(key) or 0)
        except ValueError:
            n = 0
        out.append(n if n > 0 else NO_RANK)
    return tuple(out)


def build_lemma_index(ecdict_path):
    """扫一遍 ECDICT 的 csv（约 2 秒，只在后台线程里调），把 exchange 列反过来：{变形: [[原形, 种类], …]}，都是小写。
    种类是 LEMMA_KINDS 里的字母连起来：blorped 是 blorp 的过去式和过去分词，就是 "pd"。
    一个变形有几个原形时按原形的词频排名排，常用的在前（真实数据里 leaves 是 leave 在前、leaf 在后）：先比 frq，
    没有 frq 的排在有的后面、它们之间比 bnc，都没有的排最后，再按字母。两种排名不混着比：eg 只有 bnc 排名 1351，
    混着比会排到 egg（frq 1376）前面，egging 就成了 eg 的变形。
    只用"原形那一行列出的变形"这个方向：变形自己那一行的 0: 噪声多（实测 colored 的 0: 是 colore，反过来查到的是 color）。
    和原形一样的、带空格的不收。没有文件返回 {}。"""
    found, rank = {}, {}
    if not os.path.isfile(ecdict_path):
        return {}
    with open(ecdict_path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            exchange = row.get("exchange") or ""
            lemma = (row.get("word") or "").strip().lower()
            if not exchange or len(lemma.split()) != 1:
                continue
            for part in exchange.split("/"):
                kind, _, form = part.partition(":")
                form = form.strip().lower()
                if len(kind) == 1 and kind in LEMMA_KINDS and form != lemma and len(form.split()) == 1:
                    found.setdefault(form, {}).setdefault(lemma, set()).add(kind)
                    rank[lemma] = tuple(map(min, rank.get(lemma, (NO_RANK, NO_RANK)), _rank(row)))
    return {form: [[lemma, "".join(k for k in LEMMA_KINDS if k in kinds)]
                   for lemma, kinds in sorted(by_lemma.items(), key=lambda item: (rank[item[0]], item[0]))]
            for form, by_lemma in found.items()}


def lemma_index_path(home):
    """反查表的缓存放在哪：movie/ 不进 git。"""
    return os.path.join(home, "movie", "lemma-index.json")


def _ecdict_stamp(ecdict_path):
    """ecdict.csv 的大小和修改时间：缓存是不是照现在这份文件建的，就看这两个数。没有文件返回 None。"""
    try:
        st = os.stat(ecdict_path)
    except OSError:
        return None
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns}


def read_lemma_index(cache_path, ecdict_path):
    """读反查表的缓存（真实数据约 2MB，读进来约 30 毫秒）。缓存没有、读不了、版本不对、不是照现在这份 ecdict.csv 建的，
    或者 ecdict.csv 已经不在了，都返回 None：这时查词按老办法（按词尾猜）。"""
    stamp = _ecdict_stamp(ecdict_path)
    if stamp is None:
        return None
    try:
        with open(cache_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("v") != LEMMA_INDEX_VERSION or data.get("ecdict") != stamp:
        return None
    return data["forms"] if isinstance(data.get("forms"), dict) else None


def refresh_lemma_index(cache_path, ecdict_path):
    """照现在的 ecdict.csv 重建反查表，写进缓存，返回这张表；没有 ecdict.csv 返回 None，什么都不写。
    先写临时文件再改名：屏幕字幕和侧边栏两个采集实例可能同时重建，读的一方不会读到半截。
    缓存写不了（文件夹建不出来、文件被占着）不算错，表照样返回，只是下次还要重建。"""
    stamp = _ecdict_stamp(ecdict_path)
    if stamp is None:
        return None
    forms = build_lemma_index(ecdict_path)
    tmp = f"{cache_path}.tmp{os.getpid()}"
    try:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"v": LEMMA_INDEX_VERSION, "ecdict": stamp, "forms": forms}, f,
                      ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, cache_path)
    except OSError:
        pass
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return forms


def lemmas(word, index):
    """查原形：点到的词在反查表里对应的 [(原形, 种类), …]，常用的在前。表里没有、或者没有表（index 是 None），返回 []。
    小窗查词用它。"""
    return [(lemma, kinds) for lemma, kinds in (index or {}).get(strip_word(word), [])]


# ---------- 查词（小窗用） ----------

def strip_word(word):
    """点到的词：去掉首尾的撇号、引号、连字符，小写。"""
    return (word or "").strip("'’‘\"-").lower()


def candidates(word):
    """查词典的候选：点的词本身在前（bored 自己就是词头），再是按词尾猜的原形（words.base_forms）。"""
    w = strip_word(word)
    out = []
    for c in [w] + words.base_forms(w):
        if c and c not in out:
            out.append(c)
    return out


def _blocks(page, word, phrases=False):
    """这一页里词头是 word 的词性块。带横线的再按空格对一次：剑桥把 well-known 的词头写成 well known。
    phrases=True 时连词条里的短语块一起收（整理用）；小窗用默认，不收。"""
    blocks = dict_sense.senses_from_entry(page, word=word, phrases=phrases)
    if not blocks and "-" in word:
        blocks = dict_sense.senses_from_entry(page, word=word.replace("-", " "), phrases=phrases)
    return blocks


def _readings(page, word):
    """这一页里词头是 word 的美式读音 [(词性, 读音)]，横线同 _blocks。"""
    readings = dict_ipa.us_ipa_from_entry(page, word=word)
    if not readings and "-" in word:
        readings = dict_ipa.us_ipa_from_entry(page, word=word.replace("-", " "))
    return readings


def _cambridge(cand, dictionary):
    """剑桥里词头是 cand 的词条：{"headword", "ipa", "senses": [{"pos", "zh"}, …], "src": "cambridge"}；
    没有带中文的义项返回 None。音标取第一条义项那个词性的，没有就取第一个读音。"""
    pages = dictionary.pages(cand)
    senses = [{"pos": block["pos"][0] if block["pos"] else "", "zh": sense["zh"]}
              for page in pages for block in _blocks(page, cand)
              for sense in block["senses"] if sense["zh"]]
    if not senses:
        return None
    readings = [(pos, r) for page in pages for pos, r in _readings(page, cand)]
    ipa = next((r for pos, r in readings if pos == senses[0]["pos"]), readings[0][1] if readings else None)
    return {"headword": cand, "ipa": ipa, "senses": senses, "src": "cambridge"}


def lookup(word, dictionary, index=None):
    """在剑桥里查，返回最多两个词条：点的词本身是词头就排第一个，后面可以再跟一个原形的词条。
    wearing 既是形容词词头、又是 wear 的变形（真实词典里 tired、building、meeting 都这样），程序分不出这句里是哪个，
    所以两个都给。原形怎么找，看有没有反查表（index，见 build_lemma_index）：
    - 没有表（None：没有 ECDICT，或者缓存还没建好）：按词尾猜（words.base_forms），取第一个剑桥里查得到的。
      猜会出错，真实词典上 used 猜成 us、mother 多出 moth，所以有表就不猜。
    - 表里有这个词：点的词本身是词头时，只认动词变形（过去式、过去分词、现在分词、第三人称单数）的原形，
      left 给 leave、wearing 给 wear；本身不是词头时，取表里排在最前、剑桥里查得到的原形，都查不到也不猜。
    - 表里没有这个词：点的词本身是词头就不再找第二个词条；本身不是词头才退回按词尾猜。
    没有词典（dictionary 是 None）或者都查不到，返回 []。
    横线连着的（字幕把破折号写成不带空格的横线：nutrients-some）：整个查不到时，先把横线换成空格当一个词条查；还查不到就按横线拆开，每一段各取一个词条，带上 part（是哪一段），
    虚词跳过（全是虚词就不跳），重复的只查一次。LLPlayer 给的位置是整块的起点，分不出点的是哪一段，所以都给。"""
    found = _lookup_word(word, dictionary, index)
    w = strip_word(word)
    if found or dictionary is None or "-" not in w:
        return found
    parts = []
    for p in w.split("-"):
        p = strip_word(p)
        if p and p not in parts:
            parts.append(p)
    if len(parts) > 1:
        whole = _cambridge(" ".join(parts), dictionary)
        if whole:
            return [whole]
    out = []
    for p in [p for p in parts if p not in words.FUNCTION_WORDS] or parts:
        e = next(iter(_lookup_word(p, dictionary, index)), None)
        if e and all(x["headword"] != e["headword"] for x in out):
            out.append(dict(e, part=p))
    return out


def _lookup_word(word, dictionary, index=None):
    """lookup 的一个词：点的词本身、它的原形（规则见 lookup）。"""
    cands = candidates(word)
    if dictionary is None or not cands:
        return []
    own = _cambridge(cands[0], dictionary)
    known = lemmas(cands[0], index)
    if known:
        bases = [lemma for lemma, kinds in known if not own or VERB_KINDS & set(kinds)]
    elif index is not None and own:
        bases = []
    else:
        bases = cands[1:]
    base = next((e for e in (_cambridge(c, dictionary) for c in bases) if e), None)
    return [e for e in (own, base) if e]


def ecdict_rows(path, words):
    """在 ECDICT 的 csv 里找这几个词（不分大小写）：{小写的词: (中文释义, 原形或 None)}。
    原形来自 exchange 列里的 0:…（went 的是 go）。没有文件返回 {}。整个文件扫一遍约 1.6 秒，所以只在后台线程里调。"""
    wanted = {w.lower() for w in words if w}
    out = {}
    if not wanted or not os.path.isfile(path):
        return out
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            word = (row.get("word") or "").lower()
            if word in wanted and word not in out:
                lemma = next((p[2:] for p in (row.get("exchange") or "").split("/") if p.startswith("0:")), None)
                out[word] = ((row.get("translation") or "").replace("\\n", "\n"), lemma or None)
                if len(out) == len(wanted):
                    break
    return out


def lookup_ecdict(word, ecdict_path, dictionary, index=None):
    """lookup 查不到时的退路，返回的也是词条的列表：用 ECDICT 的中文释义，一行算一条义项，没有音标。都没有返回 []。
    没有反查表（index 是 None）时照老办法先找原形：这个词自己那一行写着原形（0:，went 的是 go）就拿它再查一次剑桥。
    有反查表时原形已经在 lookup 里查过了，这一步不做（那一行的 0: 噪声也多）。"""
    w = strip_word(word)
    row = ecdict_rows(ecdict_path, [w]).get(w)
    if not row:
        return []
    translation, lemma = row
    if index is None and lemma and lemma != w:
        found = lookup(lemma, dictionary)
        if found:
            return found
    senses = []
    for line in translation.splitlines():
        line = line.strip()
        if line:
            pos, _, rest = line.partition(" ")
            senses.append({"pos": pos, "zh": rest.strip()} if pos.endswith(".") and rest.strip()
                          else {"pos": "", "zh": line})
    return [{"headword": w, "ipa": None, "senses": senses, "src": "ecdict"}] if senses else []


def popup_lines(word, entries, zh, saved=True, show_zh=True, note=None):
    """小窗里的内容：[(种类, 文字), …]，种类是 head（词和音标）、sense（一条义项）、zh（中文字幕）、note（字幕组的译注）、
    warn（没记上）。entries 是 lookup / lookup_ecdict 的结果（可以是空的）；zh 是这条台词的中文字幕或 None；
    note 是同一段时间里的译注或 None，另起一行，和中文字幕一起受 show_zh 管。
    只有一个词条时给 3 条义项，两个词条时各给 2 条。音标原样显示（音节点、t̬、ᵊ 都不改）。"""
    lines = []
    limit = MAX_SENSES if len(entries) <= 1 else MAX_SENSES - 1
    for n, entry in enumerate(entries):
        head = entry["headword"]
        if n == 0:
            head = word if entry["headword"] == strip_word(word) else f"{word} → {entry['headword']}"
        if entry.get("ipa"):
            head += "   /" + entry["ipa"] + "/"
        lines.append(("head", head))
        for sense in entry["senses"][:limit]:
            pos = POS_ZH.get(sense["pos"], sense["pos"])
            text = (pos + " · " if pos else "") + sense["zh"]
            lines.append(("sense", text if len(text) <= MAX_SENSE_CHARS else text[:MAX_SENSE_CHARS - 1] + "…"))
    if not entries:
        lines.append(("head", word or "（没取到词）"))
    if show_zh and zh:
        lines.append(("zh", "字幕：" + zh))
    if show_zh and note:
        lines.append(("note", "译注：" + note))
    if not saved:
        lines.append(("warn", "没记上（看 movie/capture.log）"))
    return lines


# ---------- 整理用：台词里的标注、整句、对中文 ----------

BRACKET_RE = re.compile(r"\[[^\]]*\]")
# 说话人标签：英文轨里写成全大写加冒号（ALEX:、MAN ON TV:），可能在行首，也可能在一句话后面（第 1 季 370 条，94 条在中间）
SPEAKER_RE = re.compile(r"(?<![A-Za-z'])[A-Z][A-Z0-9'&.-]*(?: [A-Z][A-Z0-9'&.-]*)*:(?=\s|$)")
ANNOT_RE = re.compile(BRACKET_RE.pattern + "|" + SPEAKER_RE.pattern)   # 声音说明和说话人标签，一次找全，位置不乱
SENT_END_RE = re.compile(r"[.!?…\-—]['\"”’)\]]*$")
ELLIPSIS_END_RE = re.compile(r"(?:\.\.\.|…)['\"”’)\]]*$")
LOWER_START_RE = re.compile(r"['\"“‘(]*[a-z]")
LYRIC = "♪♫"
MAX_JOIN = 2                 # 拼整句时往前、往后各最多接几条
ZH_COVER_WARN = 0.7          # 一集里时间对得上的比例（EpisodeSubs.cover）低于它，就提醒中文轨可能没对齐
MAX_EXAMPLES = 1             # 整理文件里每条义项最多带几个词典例句
MORE_LEVELS = ("A1", "A2", "B1", "B2")   # 讲词时只看不考的搭配：剑桥标了 B2 以内等级的
MAX_MORE = 2


def clean_line(text, keep=None):
    """台词去掉标注：<i> 这类标记、[声音说明]、说话人（ALEX:）、♪ ♫，空白压成一个空格；去掉以后剩下的孤零零的对话
    破折号、开头的横线也去掉；没有字母和数字了就是空字符串。歌词只去 ♪ ♫，词留着。卡片上的台词、整季统计都用它
    （工具按规则去，不经模型）。keep 是点的词的位置 (开头, 结尾)，按去掉 <i> 标记以后的文字算：它所在的那段声音说明
    或说话人标签留着，点的就是它，删了台词里就没有这个词了（第 1 季的 18 次点词里 WHISTLE、RASPBERRY 是这样）。"""
    text = TAG_RE.sub("", text or "")

    def drop(m):
        return m.group(0) if keep and m.start() <= keep[0] < m.end() else " "

    text = norm_text(re.sub(f"[{LYRIC}]", " ", ANNOT_RE.sub(drop, text)))
    text = re.sub(r"-\s+(?=-)", "", text)                  # "- [GASPS] - What?" 去掉声音说明后是 "- - What?"
    text = re.sub(r"(?:^|\s)-$", "", text).strip()
    text = re.sub(r"^-\s*", "", text)                      # 卡片上不留开头的横线
    return text if re.search(r"[A-Za-z0-9]", text) else ""


def nonspeech(text):
    """这条字幕只有声音说明、说话人或歌词符号，没有台词。"""
    return not clean_line(text)


def lyric_only(text):
    """这条字幕整条是歌词：每一行都以 ♪ 或 ♫ 开头或结尾（第 1 季带 ♪ 的 234 条里 224 条是这样）。"""
    lines = [x.strip() for x in TAG_RE.sub("", text or "").split("\n") if x.strip()]
    return bool(lines) and all(x[0] in LYRIC or x[-1] in LYRIC for x in lines)


def new_turn(text):
    """这条字幕一开头就换人说话：去掉声音说明以后以对话破折号 - 或说话人标签（ALEX:）开头。"""
    t = norm_text(BRACKET_RE.sub(" ", TAG_RE.sub("", text or "")))
    return t.startswith("-") or bool(SPEAKER_RE.match(t))


def unclear(text):
    """规则处理不了、可能没去干净的标注，标出来给模型看原样，不猜：方括号没闭合（第 1 季 6 条，比如 ] 被识别成了 I）、
    几个说话人写在一起（MANNY, LUKE:）、说话人后面多一个冒号。返回问题的列表，没有问题是空列表。"""
    t = TAG_RE.sub("", text or "")
    out = []
    if t.count("[") != t.count("]"):
        out.append("方括号没闭合")
    if re.search(r"[A-Z]{2,},\s*[A-Z][A-Z ]*:", t):
        out.append("几个说话人写在一起")
    if re.search(r"[A-Z]:\s*:", t):
        out.append("说话人后面多一个冒号")
    return out


def word_spans(text):
    """一段文字里的词和位置：[(开头, 结尾, 词)]。按 LLPlayer 的分词规则（空白，或者除 ' 和 - 以外的标点）切开，
    词是 strip_word 以后的（小写、去掉首尾的撇号、引号、连字符）。"""
    text = text or ""
    out, start = [], None
    for i, ch in enumerate(text + " "):
        if is_sep(ch):
            if start is not None:
                word = strip_word(text[start:i])
                if word:
                    out.append((start, i, word))
                start = None
        elif start is None:
            start = i
    return out


def tokens(text):
    """一段文字里的词（同 word_spans，不要位置）。"""
    return [w for _, _, w in word_spans(text)]


def occurrence(cue, offset, word):
    """点的是这条字幕里的第几个这个词（从 0 开始）：用点词记录里的位置，在去标注之前定好。LLPlayer 的位置按原样的
    字幕数（<i> 也算，从 1 开始），所以先把标记换成一样长的空白再找。找不到就当第一个。"""
    w = strip_word(word)
    masked = TAG_RE.sub(lambda m: " " * len(m.group(0)), cue or "")
    i = _py_index(masked, (offset or 1) - 1)
    same = [(a, b) for a, b, x in word_spans(masked) if x == w]
    return next((k for k, (a, b) in enumerate(same) if a <= i < b), 0) if i >= 0 else 0


def locate(text, word, k=0):
    """text（去掉了 <i> 标记的这条字幕）里第 k 个 word 的位置 (开头, 结尾)；没有第 k 个就取最后一个，一个都没有返回 None。"""
    w = strip_word(word)
    same = [(a, b) for a, b, x in word_spans(text) if x == w]
    return same[min(k, len(same) - 1)] if same else None


def _break(text):
    """拼整句时的断点：只有声音说明、说话人的字幕条，和整条是歌词的字幕条。"""
    return nonspeech(text) or lyric_only(text)


def _goes_on(text, after):
    """text 这一条的话接到下一条 after：不以句末标点结尾；或者以 ... / … 结尾、下一条小写字母开头（同一句话分在两条
    字幕里）。"""
    t = clean_line(text)
    if not SENT_END_RE.search(t):
        return True
    return bool(ELLIPSIS_END_RE.search(t) and LOWER_START_RE.match(clean_line(after)))


def sentence_span(cues, i, limit=MAX_JOIN):
    """第 i 条字幕所在的整句：(a, b)，两头都含。这一条的话没说完（_goes_on：不以句末标点 . ! ? … 和表示话被打断的
    - — 结尾，或者以省略号结尾、下一条小写开头）就往后接一条，上一条没说完就往前接一条，各最多接 limit 条。不接、也不
    越过断点（_break）；换人说话的地方也断开：以 - 或说话人标签开头的那一条，不接到前一条后面。一条字幕里两个人说的
    不拆开：中文字幕是按整条对的。"""
    if _break(cues[i]["text"]):
        return i, i
    a = b = i
    while (b + 1 < len(cues) and b - i < limit and _goes_on(cues[b]["text"], cues[b + 1]["text"])
           and not _break(cues[b + 1]["text"]) and not new_turn(cues[b + 1]["text"])):
        b += 1
    while (a > 0 and i - a < limit and not new_turn(cues[a]["text"]) and not _break(cues[a - 1]["text"])
           and _goes_on(cues[a - 1]["text"], cues[a]["text"])):
        a -= 1
    return a, b


class EpisodeSubs:
    """一集的中英字幕，整理时用。整句的中文按整句从开始到结束的时间段去取（拿一季剧量过：和逐条取再去重
    98.7% 一样，不一样的多是逐条取把下一句的中文带了进来）；规则同小窗（zh_for，译注另由 notes_for 取）。"""

    def __init__(self, en_cues, zh_cues):
        self.en = en_cues
        self.zh = zh_cues

    @classmethod
    def read(cls, en_path, zh_path):
        return cls(read_srt(en_path), read_srt(zh_path))

    def piece(self, a, b, keep=None, at=None):
        """第 a 到 b 条英文字幕连起来（去掉标注）和这一段时间里的中文字幕。第 at 条去标注时留着 keep 所在的那段。"""
        start, end = self.en[a]["start"], self.en[b]["end"]
        en = norm_text(" ".join(clean_line(c["text"], keep if a + k == at else None)
                                for k, c in enumerate(self.en[a:b + 1])))
        return {"en": en, "zh": zh_for(self.zh, start, end), "start": start, "end": end}

    def _speech(self, i, step):
        """从 i 起往 step 方向第一条有台词的字幕条；没有返回 None。"""
        while 0 <= i < len(self.en) and nonspeech(self.en[i]["text"]):
            i += step
        return i if 0 <= i < len(self.en) else None

    def scene(self, i, keep=None):
        """第 i 条英文字幕的上下文：这一条（另带原样的台词 raw、规则处理不了的标注 unclear、字幕组的译注 notes）、
        整句（带词数 words）、上一句、下一句（跳过只有声音说明的字幕条）。keep 是点的词在第 i 条里的位置（见 clean_line、
        locate）。上一句多一个 ctx_zh：上一句的中文去掉和这一句（整句）共用的那几条中文字幕，给听卡当上文，免得把答案
        漏出来；去完是空的是 None。"""
        a, b = sentence_span(self.en, i)
        cue = self.piece(i, i, keep, i)
        raw = self.en[i]["text"]
        cue.update(raw=norm_text(TAG_RE.sub("", raw)), unclear=unclear(raw),
                   notes=notes_for(self.zh, cue["start"], cue["end"]))
        sentence = self.piece(a, b, keep, i)
        sentence["words"] = len(tokens(sentence["en"]))
        prev, nxt = self._speech(a - 1, -1), self._speech(b + 1, 1)
        before = self.piece(*sentence_span(self.en, prev)) if prev is not None else None
        if before is not None:
            shared = set(_overlap_idx(self.zh, sentence["start"], sentence["end"], notes=False))
            before["ctx_zh"] = _overlapping(self.zh, before["start"], before["end"], False, skip=shared)
        return {"cue": cue, "sentence": sentence, "prev": before,
                "next": self.piece(*sentence_span(self.en, nxt)) if nxt is not None else None}

    def cover(self):
        """这一集的英文字幕里，能找到一条中文字幕"共同时长 ÷（共同时长 + 不重叠时长）≥ 0.5"的比例（两位小数），当每集的
        体检用：低于 ZH_COVER_WARN 就提醒中文轨可能不对，只提醒、不拦。拿一季剧量过：轨对的时候每集 74%–90%；
        把中文轨整体错开 1–5 秒、错开 30 秒、拉长或压短 4.27%、换成上一集或下一集的，是 18%–67%。门槛只在这一季上量过，
        错轨是模拟的。全部英文字幕、全部中文字幕都算（和量的时候一样）。没有英文字幕返回 None。"""
        if not self.en:
            return None
        zh = sorted((z["start"], z["end"]) for z in self.zh)
        starts = [s for s, _ in zh]
        hit = 0
        for e in self.en:
            s, t = e["start"], e["end"]
            for zs, ze in zh[bisect.bisect_left(starts, s - 60.0):bisect.bisect_right(starts, t)]:   # 一条字幕不会超过 60 秒
                ov = min(t, ze) - max(s, zs)
                if ov > 0 and ov / ((t - s) + (ze - zs) - ov) >= 0.5:
                    hit += 1
                    break
        return round(hit / len(self.en), 2)


def cover_warning(name, cover):
    """每集体检的提醒（cover 低于 ZH_COVER_WARN 时）：导字幕和整理时都报。"""
    return (f"{name}：只有 {round(cover * 100)}% 的英文字幕和中文字幕时间对得上（轨正常时一般在 74% 以上），"
            "中文轨可能没对齐，抽查几句。只是提醒，照常用。")


# ---------- 整理用：词频 ----------

def lemma_families(index):
    """反查表倒过来：{原形: {它的变形}}。"""
    out = {}
    for form, pairs in (index or {}).items():
        for lemma, _ in pairs:
            out.setdefault(lemma, set()).add(form)
    return out


def word_forms(head, families):
    """一个原形的词形：它自己，加上反查表倒过来的那一家（lemma_families）。SUBTLEX-US 按这一家把频次加起来。
    没有 ECDICT 时 families 是空的，只有它自己。"""
    head = strip_word(head)
    return {head} | families.get(head, set())


def read_subtlex(path):
    """SUBTLEX-US 的文本版（book/subtlex-us/SUBTLEXus74286wordstextversion.txt，Brysbaert & New 2009，8388 部美国影视字幕）：
    {小写的词: (每百万词出现几次, 出现在百分之几的片子里, 小写出现的比例)}。没有文件返回 None。
    表头是 Word、FREQcount、CDcount、FREQlow、Cdlow、SUBTLWF、Lg10WF、SUBTLCD、Lg10CD，用 tab 分开。"""
    try:
        f = open(path, encoding="latin-1", newline="")
    except OSError:
        return None
    out = {}
    with f:
        for row in csv.DictReader(f, delimiter="\t"):
            try:
                count, low = int(row["FREQcount"]), int(row["FREQlow"])
                out[row["Word"].lower()] = (float(row["SUBTLWF"]), float(row["SUBTLCD"]), low / count if count else 0.0)
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
    return out


def subtlex_stats(forms, table):
    """一家词形在 SUBTLEX-US 里的数：每百万词出现几次（各词形加起来）和换算的 Zipf 值（3 以下算少见，4 以上算常见）；
    出现在百分之几的片子里（取词形里最大的，是这一家的下限）；小写出现的比例（很低就多半是人名地名）。
    没有表、或者一个词形都没有（don't 这类缩写在表里是拆开的）返回 None。"""
    if table is None:
        return None
    found = {f: table[f] for f in forms if f in table}
    if not found:
        return None
    per_million = sum(v[0] for v in found.values())
    lower = sum(v[0] * v[2] for v in found.values()) / per_million if per_million else 0.0
    return {"per_million": round(per_million, 2), "zipf": round(math.log10(per_million) + 3, 2) if per_million else None,
            "cd_pct": max(v[1] for v in found.values()), "lower_pct": round(100 * lower), "forms": sorted(found)}


# ---------- 整理用：词典的全部义项 ----------

def full_entry(headword, dictionary):
    """剑桥里词头是 headword 的全部义项和最常见的意思：{"senses": [...], "common": {"i", "example"} 或 None}。
    - senses 按词典里的顺序：[{"pos", "gw", "level", "en", "zh", "examples": […]}]，每条最多带 MAX_EXAMPLES 个例句。
      单词的词条里连短语块的义项一起收，带 phrase（短语的标题）；带空格的（短语）只查
      短语页（dict_sense.phrase_senses），短语动词就按它自己的义项算。
    - common 是最常见的意思：用 dict_sense.choose_sense 挑；i 是它在 senses 里的下标，
      example 是能拿来听写的词典例句（dict_sense.pick_listen_example，从这条义项的全部例句里挑），没有是 None。
      没有带中文的义项时 common 是 None。"""
    phrase = " " in headword.strip()
    blocks = []
    for page in dictionary.pages(headword):
        blocks += _blocks(page, headword, phrases=not phrase)
        if phrase:
            blocks += dict_sense.phrase_senses(page, headword)
    senses, where = [], {}
    for block in blocks:
        for s in block["senses"]:
            row = {"pos": block["pos"][0] if block["pos"] else None, "gw": s["gw"], "level": s["level"],
                   "en": s["en"] or None, "zh": s["zh"],
                   "examples": [e for e in s["examples"] if e["en"]][:MAX_EXAMPLES]}
            if s.get("phrase"):
                row["phrase"] = s["phrase"]
            where[id(s)] = len(senses)
            senses.append(row)
    chosen = dict_sense.choose_sense(blocks)
    common = {"i": where[id(chosen[1])], "example": dict_sense.pick_listen_example(chosen[1])} if chosen else None
    return {"senses": senses, "common": common}


def full_senses(headword, dictionary):
    """full_entry 的义项部分。"""
    return full_entry(headword, dictionary)["senses"]


def pull_entries(word, dictionary, index=None):
    """整理时点的词在剑桥里的词条：最多两个，挑法同小窗（lookup）；每个带音标、全部义项（不只是有中文的，
    含短语块）和最常见的意思 common（见 full_entry）。"""
    if dictionary is None:
        return []
    out = []
    for e in lookup(word, dictionary, index):
        full = full_entry(e["headword"], dictionary)
        out.append({"headword": e["headword"], "ipa": e["ipa"], "src": "cambridge", "senses": full["senses"],
                    "common": full["common"], **({"part": e["part"]} if e.get("part") else {})})
    return out


def more_phrases(headword, dictionary, skip=None):
    """讲词时只看不考的搭配，最多 MAX_MORE 个：词条里的短语块，加上词条页"Phrasal verbs"一栏列的短语动词（各自去它
    的页上取），只要剑桥标了 A1–B2、有中文的义项；按等级从低到高、同级按词典顺序；一个短语只取它等级最低的那条。
    skip 是卡上"这句用到的固定搭配"的标题，不重复列。习语、没标等级的不列；词头本身是短语时不列。
    短语动词要逐个查页：come、get、take、put 一个词要 6–12 秒，所以只在 build 给
    要学的卡算，不放进 pull。"""
    if dictionary is None or " " in headword.strip():
        return []
    cands = []
    for page in dictionary.pages(headword):
        for block in _blocks(page, headword, phrases=True):
            cands += [(s["phrase"], block["pos"][0] if block["pos"] else None, s) for s in block["senses"] if s["phrase"]]
        for key, title in dict_sense.phrasal_verb_links(page):
            for pv in dictionary.pages(key) or dictionary.pages(key.replace("-", " ")):
                for block in dict_sense.phrase_senses(pv, title):
                    cands += [(block["hw"], block["pos"][0] if block["pos"] else None, s) for s in block["senses"]]
    skip = " ".join((skip or "").split()).lower()
    best = {}
    for order, (hw, pos, s) in enumerate(cands):
        if s["level"] not in MORE_LEVELS or not s["zh"] or " ".join(hw.split()).lower() == skip:
            continue
        rank = (MORE_LEVELS.index(s["level"]), order)
        if hw not in best or rank < best[hw][0]:
            best[hw] = (rank, {"hw": hw, "pos": pos, "level": s["level"], "zh": s["zh"]})
    return [row for _, row in sorted(best.values(), key=lambda x: x[0])][:MAX_MORE]


def ecdict_entry(headword, translation):
    """ECDICT 的中文释义 → 一个词条（没有音标、没有英文释义），一行算一条义项。没有内容返回 None。
    最常见的意思是第一行；没有例句。"""
    senses = []
    for line in (translation or "").splitlines():
        line = line.strip()
        if not line:
            continue
        pos, _, rest = line.partition(" ")
        if pos.endswith(".") and rest.strip():
            senses.append({"pos": pos, "gw": None, "level": None, "en": None, "zh": rest.strip(), "examples": []})
        else:
            senses.append({"pos": None, "gw": None, "level": None, "en": None, "zh": line, "examples": []})
    return ({"headword": headword, "ipa": None, "src": "ecdict", "senses": senses,
             "common": {"i": 0, "example": None}} if senses else None)


def number_senses(entries):
    """给词条里的义项编号（从 1 开始，跨词条连续），决定文件里的 sense 就是这个编号；词条的 common 里的下标 i 同时
    换成编号 n。原地改，也返回 entries。"""
    n = 0
    for entry in entries:
        for sense in entry["senses"]:
            n += 1
            sense["n"] = n
        common = entry.get("common")
        if common and "i" in common:
            common["n"] = entry["senses"][common.pop("i")]["n"]
    return entries
