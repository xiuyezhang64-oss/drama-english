#!/usr/bin/env python3
"""看剧学英语的会话端命令。每个命令只输出一行 JSON；出错是 {"ok": false, "msg": "..."}。

用法：
  python tools/movie.py subs --all              把 config.json 的 movie.video_dirs 里的视频都导出中英字幕（导过的跳过）
  python tools/movie.py subs <视频文件名>        只导这一个
  python tools/movie.py llplayer status         看 LLPlayer 现在点词用哪种模式
  python tools/movie.py llplayer on             改成 PDIC 模式，指向采集程序（先关掉 LLPlayer）
  python tools/movie.py llplayer off            改回 LLPlayer 自己的翻译弹窗（先关掉 LLPlayer）
  python tools/movie.py pull [<集>] [--all]     把一集点过、还没整理的词拉出来：写 inbox/movie-pull-*.json
  python tools/movie.py lookup "<词或短语>"      查剑桥（短语查短语页），查不到查 ECDICT：写 inbox/movie-lookup-*.json
  python tools/movie.py build inbox/movie-decide-*.json   按决定文件填卡、改卡：写 inbox/movie-add-*.json 给 tutor.py add-movie

llplayer on / off 只在用户说要开、要关时运行。它只改 LLPlayer.Config.json 里的两项，改之前在同目录留一份备份。
<集> 可以写 S01E01、E01 或 1（写得不全时按最近整理过的那部剧、那一季补）；不写就是还有没整理的点词里最早的那一集。
"""
import json
import locale
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
sys.path.insert(1, os.path.dirname(TOOLS))
import dict_ipa  # noqa: E402
import dict_sense  # noqa: E402
import ipa as ipa_mod  # noqa: E402
import movie_core as core  # noqa: E402
import tutor  # noqa: E402  只读：点词记录、整理过的决定、词卡（tutor.py movie seen）
import words  # noqa: E402  NGSL 词表、虚词表

ROOT = os.environ.get("TUTOR_HOME") or os.path.dirname(TOOLS)
CONFIG_NAME = "LLPlayer.Config.json"
USAGE = ("用法：python tools/movie.py subs --all | <视频文件名> ｜ llplayer on|off|status ｜ pull [<集>] [--all] ｜ "
         "lookup \"<词或短语>\" ｜ build inbox/movie-decide-*.json")
ECDICT = ("book", "ecdict.csv")
SUBTLEX = ("book", "subtlex-us", "SUBTLEXus74286wordstextversion.txt")
SENTENCE_WORDS = 25          # 卡片上的台词：整句不超过这么多个词就用整句，否则只用点的那一条字幕
LINE_WIDTH = 400             # inbox 里的 JSON 每行最多这么多个字符（见 _layout）
METHOD_RE = re.compile(r'("WordClickActionMethod"\s*:\s*)"[^"]*"')
PATH_RE = re.compile(r'("PDICPipeExecutablePath"\s*:\s*)(?:"(?:[^"\\]|\\.)*"|null)')
METHOD_LINE_RE = re.compile(r'^([ \t]*)"WordClickActionMethod"[^\r\n]*(\r?\n)', re.M)
# movie/capture.cmd 用系统的 ANSI 编码写，路径里有中文时 cmd.exe 才读得对。mbcs 就是它，只有 Windows 上有。
# 不用 locale.getpreferredencoding：会话里设了 PYTHONUTF8=1，那时它返回的是 utf-8。
CMD_ENCODING = "mbcs" if os.name == "nt" else locale.getpreferredencoding(False)


# ---------- subs ----------

def cmd_subs(root, args, run=subprocess.run):
    if len(args) != 1:
        return {"ok": False, "msg": USAGE}
    cfg = core.load_config(root)
    dirs = cfg.get("video_dirs")
    if not dirs:
        return {"ok": False, "msg": "先在 config.json 的 movie 段里填 video_dirs（视频所在的文件夹）"}
    if args[0] == "--all":
        files = [os.path.basename(p) for p in core.list_videos(dirs)]
        if not files:
            return {"ok": False, "msg": "movie.video_dirs 里没有找到视频文件"}
    else:
        files = [args[0]]
    exported, skipped, problems, checks, warn = [], [], [], [], []
    for name in files:
        had = all(os.path.isfile(p) for p in core.subs_paths(root, name))
        en_path, zh_path, problem = core.ensure_subs(root, cfg, name, run=run)
        if problem:
            problems.append({"file": name, "msg": problem})
            continue
        (skipped if had else exported).append(name)
        cover = core.EpisodeSubs.read(en_path, zh_path).cover()      # 每集的体检，见 EpisodeSubs.cover
        checks.append({"file": name, "zh_cover": cover})
        if cover is not None and cover < core.ZH_COVER_WARN:
            warn.append(core.cover_warning(name, cover))
    return {"ok": bool(exported or skipped), "exported": exported, "skipped": skipped, "problems": problems,
            "zh_check": checks, "warn": warn}


# ---------- llplayer ----------

def set_method(text, method):
    """LLPlayer.Config.json 的文字里，把 WordClickActionMethod 的值换掉，别的字符不动。"""
    new, n = METHOD_RE.subn(lambda m: m.group(1) + json.dumps(method), text, count=1)
    if n != 1:
        raise ValueError("LLPlayer 的配置里找不到 WordClickActionMethod")
    return new


def set_pdic(text, exe_path):
    """改成 PDIC 模式并指向 exe_path。PDICPipeExecutablePath 已经有就换值；没有就在 WordClickActionMethod
    那一行的前面加一行（同样的缩进和换行符）。不重新序列化整个文件。"""
    text = set_method(text, "PDIC")
    value = json.dumps(exe_path, ensure_ascii=False)
    if PATH_RE.search(text):
        return PATH_RE.sub(lambda m: m.group(1) + value, text, count=1)
    m = METHOD_LINE_RE.search(text)
    if not m:
        raise ValueError("LLPlayer 的配置里 WordClickActionMethod 不是单独的一行")
    line = f'{m.group(1)}"PDICPipeExecutablePath": {value},{m.group(2)}'
    return text[:m.start()] + line + text[m.start():]


def capture_cmd(home, python_exe, script):
    """movie/capture.cmd 的内容：LLPlayer 只能填一个可执行文件的路径、不能带参数，所以用它来启动采集程序。
    stdout、stderr 都丢掉：屏幕字幕和侧边栏各起一个实例，重定向到同一个文件的话第二个实例启动不了。
    Anaconda 的 Python 不激活环境时要自己把 Library\\bin 加进 PATH。"""
    pydir = os.path.dirname(python_exe)
    return ("@echo off\r\n"
            f'set "TUTOR_HOME={home}"\r\n'
            f'set "PATH={pydir};{os.path.join(pydir, "Library", "bin")};%PATH%"\r\n'
            f'"{python_exe}" "{script}" 1>nul 2>nul\r\n')


def llplayer_running(run=subprocess.run):
    try:
        out = run(["tasklist", "/FI", "IMAGENAME eq LLPlayer.exe", "/FO", "CSV", "/NH"],
                  capture_output=True, creationflags=core.NO_WINDOW).stdout
    except OSError:
        return False
    return b"llplayer.exe" in (out or b"").lower()


def cmd_llplayer(root, args, running=llplayer_running, now=None, python_exe=None):
    if len(args) != 1 or args[0] not in ("on", "off", "status"):
        return {"ok": False, "msg": USAGE}
    action = args[0]
    folder = core.load_config(root).get("llplayer_dir")
    if not folder:
        return {"ok": False, "msg": "先在 config.json 的 movie 段里填 llplayer_dir（LLPlayer.exe 所在的文件夹）"}
    path = os.path.join(folder, CONFIG_NAME)
    if not os.path.isfile(path):
        return {"ok": False, "msg": f"找不到 {path}"}
    with open(path, encoding="utf-8-sig", newline="") as f:
        text = f.read()
    try:
        subs = json.loads(text)["Subs"]
        subs.get("WordClickActionMethod")
    except (ValueError, KeyError, TypeError, AttributeError):
        return {"ok": False, "msg": f"{path} 不是预期的格式（没有 Subs 段）"}
    cmd_path = os.path.join(root, "movie", "capture.cmd")
    if action == "status":
        target = subs.get("PDICPipeExecutablePath")
        return {"ok": True, "mode": subs.get("WordClickActionMethod"), "path": target,
                "path_exists": bool(target) and os.path.isfile(target),
                "ours": bool(target) and os.path.normcase(target) == os.path.normcase(cmd_path),
                "running": running()}
    if running():
        return {"ok": False, "msg": "LLPlayer 正在运行：先关掉它再改配置（它开着的时候会把配置覆盖回去）"}
    mode = "PDIC" if action == "on" else "Translation"
    try:
        new = set_pdic(text, cmd_path) if action == "on" else set_method(text, mode)
        check = json.loads(new)["Subs"]
        if check.get("WordClickActionMethod") != mode or (action == "on" and check.get("PDICPipeExecutablePath") != cmd_path):
            raise ValueError("改完以后读出来的值不对")
    except (ValueError, KeyError, TypeError) as e:
        return {"ok": False, "msg": f"没有改 {path}：{e}"}
    if action == "on":
        os.makedirs(os.path.dirname(cmd_path), exist_ok=True)
        script = os.path.join(TOOLS, "movie_capture.py")
        with open(cmd_path, "w", encoding=CMD_ENCODING, newline="") as f:
            f.write(capture_cmd(root, python_exe or sys.executable, script))
    backup = f"{path}.bak-{(now or datetime.now()):%Y%m%d-%H%M%S}"
    with open(backup, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    return {"ok": True, "mode": mode, "backup": backup, "path": check.get("PDICPipeExecutablePath")}


# ---------- 整理：pull、lookup、build ----------

def _stamp(now=None):
    return f"{(now or datetime.now()):%Y%m%d-%H%M%S}"


def _layout(value, width=LINE_WIDTH, pad=""):
    """JSON 的排版：放得进一行（连缩进不超过 width 个字符）的对象和列表写成一行，放不下的才拆开，每层缩进一格。
    整理文件要给模型用 Read 读，Read 默认只读 2000 行：每个值占一行的话，一集十几条就超了。"""
    flat = json.dumps(value, ensure_ascii=False)
    if len(pad) + len(flat) <= width or not isinstance(value, (dict, list)) or not value:
        return flat
    inner = pad + " "
    if isinstance(value, dict):
        rows = [f"{inner}{json.dumps(k, ensure_ascii=False)}: {_layout(v, width, inner)}" for k, v in value.items()]
        return "{\n" + ",\n".join(rows) + "\n" + pad + "}"
    return "[\n" + ",\n".join(inner + _layout(v, width, inner) for v in value) + "\n" + pad + "]"


def _write_inbox(root, name, obj):
    path = os.path.join(root, "inbox", name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(_layout(obj) + "\n")
    return f"inbox/{name}"


def _read_json(root, path):
    full = path if os.path.isabs(path) else os.path.join(root, path)
    with open(full, encoding="utf-8-sig") as f:
        return json.load(f)


def ep_label(show, ep):
    """文件名、批次号里用的集名：有集号用集号，没有用剧名转成的短名（和 movie/subs/ 里字幕文件的名字一样）。"""
    return ep or core.show_slug(show)


def load_index(root):
    """"变形 → 原形"的反查表：读 movie/lemma-index.json；没有或过期了就照 book/ecdict.csv 重建（约 2 秒）。
    没有 ECDICT 返回 None：这时按词尾猜原形，整理文件里 lemma 写 guess。"""
    ecdict = os.path.join(root, *ECDICT)
    cache = core.lemma_index_path(root)
    index = core.read_lemma_index(cache, ecdict)
    return index if index is not None else core.refresh_lemma_index(cache, ecdict)


def word_lists(root):
    """NGSL 主表的排名 {词: 排名} 和口语表的词；wordlists/ 里没有就是空的。"""
    folder = os.path.join(root, "wordlists")
    try:
        main = words.read_list(os.path.join(folder, words.MAIN_LIST))
        spoken = set(words.read_list(os.path.join(folder, words.SPOKEN_LIST)))
    except OSError:
        return {}, set()
    return {w: i + 1 for i, w in enumerate(main)}, spoken


def headword_ipa(text, dictionary):
    """词头的美式音标，只取剑桥的：整个词头查得到就用它；短语查不到整条就逐词拼（tools/ipa.py 的做法，功能词取
    第一种读法），有一个词查不到就不写。没有词典返回 None。"""
    if dictionary is None:
        return None
    readings = ipa_mod.transcribe(text, dictionary)
    return readings[0] if readings else None


def card_words(word):
    """一张卡的词头里拿来和点的词比对的词：单词就是它自己；短语去掉虚词（zorp out 只比 zorp，不然点 out 会对上所有
    带 out 的短语）。"""
    found = set(core.tokens(word))
    return found - words.FUNCTION_WORDS if len(found) > 1 else found


def case_flags(word, text, span):
    """点的这一处（span 是它在 text 里的位置，text 是去掉 <i> 标记的这条字幕）是什么样子，给模型筛人名、声音说明用：
    upper 全大写；in_brackets 在 [声音说明] 里；speaker 是说话人标签（ALEX:）；cap_mid 句子中间首字母大写。
    同一个词在一条里出现两次时，按点的那一处算。"""
    out = {"upper": False, "in_brackets": False, "speaker": False, "cap_mid": False}
    if not word or span is None:
        return out
    letters = [ch for ch in word if ch.isalpha()]
    out["upper"] = len(letters) >= 2 and all(ch.isupper() for ch in letters)
    inside = [m.group(0) for m in core.ANNOT_RE.finditer(text) if m.start() <= span[0] < m.end()]
    out["in_brackets"] = any(m.startswith("[") for m in inside)
    out["speaker"] = any(not m.startswith("[") for m in inside)
    w = core.strip_word(word)
    if word[:1].isupper() and not out["upper"] and w != "i" and not w.startswith("i'"):
        before = core.clean_line(text[:span[0]])
        out["cap_mid"] = bool(before) and not re.search(r"[.!?…:\"“\-—]$", before)
    return out


def cmd_pull(root, args, now=None, open_dictionary=dict_ipa.open_default, run=subprocess.run):
    """把一集还没整理的点词拉出来：同一集、同一条字幕、同一个词（不分大小写）合成一条。每条带字幕（这一条、整句、
    上一句、下一句和它们的中文字幕）、词典（全部义项；每个词条带最常见的意思 common，见 movie_core.full_entry，
    SUBTLEX-US 词频和各种标记。
    写 inbox/movie-pull-<集>-<时间>.json，只输出一行摘要。"""
    show_all = "--all" in args
    rest = [a for a in args if a != "--all"]
    if len(rest) > 1 or any(a.startswith("--") for a in rest):
        return {"ok": False, "msg": USAGE}
    recs, skipped = tutor.read_clicks(root)
    seen = tutor.run(["movie", "seen"], home=root)
    decided = seen["keys"]
    groups = {}
    for rec in recs:
        key = tutor.movie_key(rec["show"], rec.get("ep"), rec["cue"], rec.get("word"))
        groups.setdefault((rec["show"], rec.get("ep")), []).append((key, rec))
    pending = [g for g, pairs in groups.items() if any(k not in decided for k, _ in pairs)]
    if rest:
        try:
            target = tutor.resolve_episode(rest[0], list(groups), seen["recent"])
        except tutor.TutorError as e:
            return {"ok": False, "msg": str(e)}
    elif pending:
        target = pending[0]
    else:
        return {"ok": True, "file": None, "items": 0, "more": [], "say": "没有要整理的点词。"}
    show, ep = target
    label = ep_label(show, ep)
    more = [ep_label(*g) for g in pending if g != target]
    en_path, zh_path, problem = core.ensure_subs(root, core.load_config(root), groups[target][0][1]["file"], run=run)
    subs = core.EpisodeSubs.read(en_path, zh_path) if en_path else None

    items, near = {}, None
    for key, rec in groups[target]:
        idx, amb = core.find_cue(subs.en, rec["cue"], near) if subs else (None, False)
        near = idx if idx is not None else near
        if key in decided and not show_all:
            continue
        if key not in items:
            # 点的是这一条里的第几个这个词：用点词记录里的位置，在去标注之前定好，再到导出的字幕里找回那一处
            k = core.occurrence(rec["cue"], rec.get("offset"), rec.get("word"))
            text = subs.en[idx]["text"] if idx is not None else core.TAG_RE.sub("", rec["cue"])
            items[key] = {"key": key, "word": rec.get("word"), "alt": rec.get("alt"), "clicks": [], "idx": idx,
                          "match": "unmatched" if idx is None else ("ambiguous" if amb else "ok"),
                          "text": text, "span": core.locate(text, rec.get("word"), k), "prior": decided.get(key)}
        items[key]["clicks"].append(rec["id"])
    if not items:
        return {"ok": True, "file": None, "items": 0, "more": more,
                "say": f"{label} 点过的词都整理过了（加 --all 可以全部重看）。"}

    dictionary, index = open_dictionary(root), load_index(root)
    families = core.lemma_families(index)
    table = core.read_subtlex(os.path.join(root, *SUBTLEX))
    ranks, spoken = word_lists(root)
    out = []
    for n, it in enumerate(items.values(), 1):
        word = it["word"] or ""
        scene = subs.scene(it["idx"], keep=it["span"]) if it["idx"] is not None else None
        out.append({"n": n, "key": it["key"], "word": it["word"], "alt": it["alt"], "count": len(it["clicks"]),
                    "clicks": it["clicks"], "match": it["match"],
                    "cue": scene["cue"] if scene else {"en": core.clean_line(it["text"], it["span"]),
                                                       "raw": core.norm_text(it["text"]),
                                                       "unclear": core.unclear(it["text"])},
                    "sentence": scene["sentence"] if scene else None, "prev": scene["prev"] if scene else None,
                    "next": scene["next"] if scene else None,
                    "entries": core.pull_entries(word, dictionary, index) if word else [],
                    "prior": it["prior"], "_text": it["text"], "_span": it["span"]})
    need = {o["n"]: [core.strip_word(o["word"])] + [l for l, _ in core.lemmas(o["word"], index)]
            for o in out if not o["entries"] and o["word"]}
    if need:
        rows = core.ecdict_rows(os.path.join(root, *ECDICT), {c for cs in need.values() for c in cs})
        for o in out:
            if o["n"] in need:
                found = (core.ecdict_entry(c, rows[c][0]) for c in need[o["n"]] if c in rows)
                o["entries"] = [e for e in [next(found, None)] if e]

    lemsets = {}
    for o in out:
        w = core.strip_word(o["word"])
        lemsets[o["n"]] = ({w} | {e["headword"] for e in o["entries"]} | {l for l, _ in core.lemmas(w, index)}) - {""}
    for o in out:
        core.number_senses(o["entries"])
        heads = [e["headword"] for e in o["entries"]] or [core.strip_word(o["word"])]
        subtlex = {h: core.subtlex_stats(core.word_forms(h, families), table) for h in heads if h}
        for e in o["entries"]:
            e["subtlex"] = subtlex.get(e["headword"])
        if not o["entries"]:
            o["subtlex"] = next(iter(subtlex.values()), None)
        lem = lemsets[o["n"]]
        o["flags"] = {**case_flags(o["word"], o["_text"], o["_span"]),
                      "function_word": core.strip_word(o["word"]) in words.FUNCTION_WORDS,
                      "ngsl": min((ranks[w] for w in lem if w in ranks), default=None),
                      "spoken": bool(lem & spoken),
                      "movie_cards": [c for c in seen["cards"] if card_words(c["word"]) & lem],
                      "same_as": [m for m, other in lemsets.items() if m != o["n"] and other & lem]}
        for k in ("_text", "_span"):
            del o[k]
    cover = subs.cover() if subs else None
    warn = [problem] if problem else []
    if cover is not None and cover < core.ZH_COVER_WARN:
        warn.append(core.cover_warning(label, cover))
    if dictionary is None:
        warn.append("没有剑桥词典（book/cdepe.mdx）：只有 ECDICT 的中文释义")
    if index is None:
        warn.append("没有 ECDICT（book/ecdict.csv）：原形按词尾猜")
    name = f"movie-pull-{label}-{_stamp(now)}.json"
    file = _write_inbox(root, name, {"v": 1, "show": show, "ep": ep, "file": groups[target][0][1]["file"],
                                     "zh_cover": cover, "items": out})
    return {"ok": True, "file": file, "show": show, "ep": ep, "items": len(out),
            "clicks": sum(o["count"] for o in out), "unmatched": sum(1 for o in out if o["match"] == "unmatched"),
            "zh_cover": cover, "more": more, "skipped_lines": skipped, "warn": warn}


def cmd_lookup(root, args, now=None, open_dictionary=dict_ipa.open_default):
    """查一个词或短语：剑桥（短语查短语页，短语动词按它自己的义项挑最常见的意思），查不到查 ECDICT。
    写 inbox/movie-lookup-<短名>.json，只输出一行摘要。整理时这个词在这句里属于一个短语、或者 pull 文件里的义项都
    不合适时用；改卡也用它。"""
    if len(args) != 1 or not args[0].strip():
        return {"ok": False, "msg": USAGE}
    query = " ".join(args[0].split())
    dictionary = open_dictionary(root)
    index = load_index(root)
    if " " in query:
        full = core.full_entry(query, dictionary) if dictionary else {"senses": [], "common": None}
        entries = [{"headword": query, "ipa": headword_ipa(query, dictionary), "src": "cambridge",
                    "senses": full["senses"], "common": full["common"]}] if full["senses"] else []
    else:
        entries = core.pull_entries(query, dictionary, index)
    if not entries:
        cands = [query.lower()] + [l for l, _ in core.lemmas(query, index)]
        rows = core.ecdict_rows(os.path.join(root, *ECDICT), cands)
        entries = [e for e in [next((core.ecdict_entry(c, rows[c][0]) for c in cands if c in rows), None)] if e]
    if not entries:
        return {"ok": False, "msg": f"剑桥和 ECDICT 都查不到 {query}：在决定文件里写 gloss（模型解释）"}
    core.number_senses(entries)
    short = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-") or core.show_slug(query)
    file = _write_inbox(root, f"movie-lookup-{short}.json", {"query": query, "entries": entries})
    return {"ok": True, "file": file, "query": query, "entries": [e["headword"] for e in entries],
            "senses": sum(len(e["senses"]) for e in entries), "src": sorted({e["src"] for e in entries})}


def _sense_by_n(entries, n):
    for entry in entries:
        for sense in entry["senses"]:
            if sense.get("n") == n:
                return entry, sense
    return None, None


def make_example(item, span):
    """卡片上的台词：span 是 sentence（整句）或 cue（这一条字幕），不写时整句不超过 SENTENCE_WORDS 个词用整句。
    台词是 pull 去掉了标注的（clean_line，点的词所在的那段标注留着）；万一里面还是没有点的词，用原样的这一条字幕。
    字幕条没对上的，只有点词记录里的这条字幕，没有中文。"""
    sentence, cue = item.get("sentence"), item["cue"]
    if not sentence:
        return {"en": cue.get("en") or cue["raw"], "zh": None}
    span = span or ("sentence" if sentence["words"] <= SENTENCE_WORDS else "cue")
    part = sentence if span == "sentence" else cue
    en = part["en"]
    if item.get("word") and core.strip_word(item["word"]) not in core.tokens(en):
        en = cue["raw"]
    return {"en": en, "zh": part["zh"]}


def card_sense(s, src):
    """词典义项 → 卡上的 sense / usage：{"zh", "en", "gw", "cefr", "src"}。"""
    return {"zh": s["zh"], "en": s.get("en"), "gw": s.get("gw"), "cefr": s.get("level"), "src": src}


def ref_sense(ref, entries, read_lookup, what, gloss_ok=False):
    """决定里 usage、phrase 指的义项 → (词条, 义项, 问题)。写法 {"sense": n}（整理文件里的编号）或
    {"lookup": 文件, "sense": n}；gloss_ok 时也收 {"gloss": {"zh", "en", "pos"}}（模型解释，词条是 None）。"""
    if not isinstance(ref, dict):
        return None, None, f'{what} 要写成 {{"sense": 编号}} 或 {{"lookup": 文件, "sense": 编号}}'
    if "gloss" in ref:
        g = ref["gloss"]
        if not gloss_ok:
            return None, None, f"{what} 只能来自词典（sense 或 lookup），不能写 gloss"
        if not isinstance(g, dict) or not isinstance(g.get("zh"), str) or not g["zh"].strip():
            return None, None, f"{what}.gloss 要有 zh"
        return None, {"zh": g["zh"], "en": g.get("en"), "gw": None, "level": None, "pos": g.get("pos")}, None
    source = entries
    if ref.get("lookup"):
        try:
            source = read_lookup(ref["lookup"])["entries"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            return None, None, f"读不了 lookup 文件 {ref['lookup']}：{e}"
    entry, s = _sense_by_n(source, ref.get("sense"))
    if s is None:
        return None, None, f"{what} 指的第 {ref.get('sense')} 条义项不存在"
    if not s.get("zh"):
        return None, None, f"{what} 指的第 {ref['sense']} 条义项没有中文"
    return entry, s, None


def make_phrase(ref, entries, read_lookup, line_en):
    """这句台词用到的固定搭配（只来自词典）→ ({"hw", "zh", "cefr", "src", "as"}, None)，没写是 (None, None)，有问题是
    (None, 问题)。hw 是词典里的标准写法：义项的短语标题，或者 lookup 的词头本身是短语；as 是台词里的写法，必须真的
    在台词里（不分大小写），所以是原样复制的。"""
    if ref is None:
        return None, None
    entry, s, why = ref_sense(ref, entries, read_lookup, "phrase")
    if why:
        return None, why
    hw = s.get("phrase") or (entry["headword"] if " " in entry["headword"] else None)
    if not hw:
        return None, f"phrase 指的第 {ref['sense']} 条义项不是短语（要带短语标题，或者是短语的 lookup）"
    as_ = " ".join(ref.get("as").split()) if isinstance(ref.get("as"), str) else ""
    if not as_ or as_.lower() not in " ".join(line_en.split()).lower():
        return None, f"phrase.as 要写台词里这个搭配的原样，收到 {ref.get('as')!r}"
    return {"hw": hw, "zh": s["zh"], "cefr": s.get("level"), "src": entry["src"], "as": as_}, None


def pick_sense(d, entries, read_lookup, default_word):
    """决定里的义项 → ({"entry", "word", "pos", "sense", "accept_zh"}, None)，有问题时 (None, 问题)。
    sense 是 pull 文件里（写了 lookup 就是 lookup 文件里）的义项编号，内容原样复制，可接受的中文按"；，、"拆开这条义项的中文；
    gloss 是词典里没有时模型写的解释（卡上的来源写 model）。词头默认是义项所在词条的词头，gloss 时是第一个词条的，
    没有词条用 default_word；headword 可以改（短语、换一个原形）。"""
    if d.get("headword") is not None and (not isinstance(d["headword"], str) or not d["headword"].strip()):
        return None, "headword 必须是非空字符串"
    if "gloss" in d:
        g = d["gloss"]
        if "sense" in d or "lookup" in d:
            return None, "sense 和 gloss 只能写一个"
        if not isinstance(g, dict) or not isinstance(g.get("zh"), str) or not g["zh"].strip() \
                or not isinstance(g.get("accept_zh"), list) or not g["accept_zh"] \
                or not all(isinstance(a, str) and a.strip() for a in g["accept_zh"]):
            return None, "gloss 要有 zh（这句里的意思）和非空的 accept_zh（判听卡用的中文）"
        entry = entries[0] if entries else None
        word = d.get("headword") or (entry["headword"] if entry else default_word)
        sense = {"zh": g["zh"], "en": g.get("en"), "gw": None, "cefr": None, "src": "model"}
        accept, pos = list(g["accept_zh"]), g.get("pos")
    else:
        source = entries
        if d.get("lookup"):
            try:
                source = read_lookup(d["lookup"])["entries"]
            except (OSError, ValueError, KeyError, TypeError) as e:
                return None, f"读不了 lookup 文件 {d['lookup']}：{e}"
        entry, s = _sense_by_n(source, d.get("sense"))
        if s is None:
            return None, f"没有第 {d.get('sense')} 条义项（写 sense，或者写 gloss）"
        if not s.get("zh"):
            return None, f"第 {d['sense']} 条义项没有中文：换一条，或者写 gloss"
        word = d.get("headword") or entry["headword"]
        sense = card_sense(s, entry["src"])
        accept, pos = dict_sense.accept_zh([{"senses": [s]}]), s.get("pos")
    if not word:
        return None, "没取到词：写 headword"
    return {"entry": entry, "word": " ".join(word.split()), "pos": pos, "sense": sense, "accept_zh": accept}, None


def card_ipa(fields, dictionary):
    """卡上的音标：词头就是义项所在词条的词头，用那个词条的；换了词头（短语、别的原形）就查剑桥（dictionary 是打开
    词典的函数，用到才打开）。"""
    entry = fields["entry"]
    if entry is not None and core.strip_word(fields["word"]) == core.strip_word(entry["headword"]):
        return entry["ipa"]
    return headword_ipa(fields["word"], dictionary())


EXAMPLE_KINDS = ("line", "dict")


def make_card(pull, item, d, read_lookup, dictionary):
    """按一条"要学"的决定填卡：(卡片, 问题)。词典义项、例句、台词、中文字幕都从 pull 文件或 lookup 文件里原样复制。
    example 是 line（默认，念台词，考的就是这句里的意思，带上一句的中文 prev_zh）或 dict（考这个词条最常见
    的意思、念它的词典例句，点的台词放进 line，这句里的用法写 usage）；phrase 是这句用到的固定搭配；more 是讲词时只看
    不考的有等级的搭配（查词典算）。gloss 要写 pos（标词性）。"""
    if d.get("level") not in ("say", "know"):
        return None, "要学的词要写 level（say 要会说，know 认得就行）"
    if d.get("span") not in (None, "sentence", "cue"):
        return None, "span 只能是 sentence 或 cue"
    kind = d.get("example", "line")
    if kind not in EXAMPLE_KINDS:
        return None, "example 只能是 line（念台词）或 dict（念最常见的意思的词典例句）"
    if "gloss" in d and not (isinstance(d["gloss"], dict) and isinstance(d["gloss"].get("pos"), str)
                             and d["gloss"]["pos"].strip()):
        return None, "gloss 要写 pos（词性，英文：noun、verb、adjective、phrasal verb……）"
    fields, why = pick_sense(d, item["entries"], read_lookup, core.strip_word(item["word"]))
    if why:
        return None, why
    line = make_example(item, d.get("span"))
    if kind == "dict":
        common = (fields["entry"] or {}).get("common") or {}
        if "gloss" in d or common.get("n") != d.get("sense"):
            return None, "example 写 dict 时，考的意思必须是这个词条最常见的意思（common.n）"
        if not common.get("example"):
            return None, "最常见的意思在词典里没有合适的例句：example 写 line（念台词），学这句里的意思"
        example = {"en": common["example"]["en"], "zh": common["example"].get("zh"), "src": "cambridge"}
    elif "usage" in d:
        return None, "usage 只能和 example: dict 一起写：念台词时考的就是这句里的意思"
    else:
        example = dict(line, src="line")
    usage = None
    if "usage" in d:
        u_entry, u, why = ref_sense(d["usage"], item["entries"], read_lookup, "usage", gloss_ok=True)
        if why:
            return None, why
        usage = card_sense(u, u_entry["src"] if u_entry else "model")
    phrase, why = make_phrase(d.get("phrase"), item["entries"], read_lookup, line["en"])
    if why:
        return None, why
    t = item["cue"].get("start") if item.get("sentence") else None
    entry = fields["entry"] or {}
    # 横线连着的词是拆开查的（movie_core.lookup）：点的原样用学的那一段（zorps-some 学 zorp，原样是 zorps），说卡才挖得对
    same = entry.get("part") and core.strip_word(fields["word"]) == core.strip_word(entry["headword"])
    card = {"word": fields["word"], "surface": entry["part"] if same else item["word"], "pos": fields["pos"],
            "level": d["level"], "sense": fields["sense"], "example": example, "accept_zh": fields["accept_zh"],
            "ipa_us": card_ipa(fields, dictionary), "origin": {"show": pull["show"], "ep": pull["ep"], "t": t}}
    if kind == "dict":
        card["line"] = line
        if usage:
            card["usage"] = usage
    else:
        card["prev_zh"] = (item.get("prev") or {}).get("ctx_zh")
    if phrase:
        card["phrase"] = phrase
    card["more"] = core.more_phrases(fields["word"], dictionary(), skip=phrase["hw"] if phrase else None)
    return card, None


def full_cards(root):
    """词卡的全部内容 {卡号: 卡}（只读，经 tutor.load_state）：改卡要用卡上现在的台词、出处、意思。
    tutor.py movie seen 只给摘要，全部内容打出来太长。"""
    return {it["id"]: it["card"] for it in tutor.movie_cards(tutor.load_state(root))}


def _origin_scene(root, card):
    """按卡上记的出处（剧名、集号、台词的开始时间）从导出的字幕里找回那一条的上下文：(scene, 问题)。
    出处没有时间（当时没对上字幕）返回 (None, None)：这时补不了上一句的中文，也换不了 span。"""
    origin = card.get("origin") or {}
    if origin.get("t") is None:
        return None, None
    name = ep_label(origin["show"], origin.get("ep"))
    base = os.path.join(root, "movie", "subs", core.show_slug(origin["show"]), name)
    if not (os.path.isfile(base + ".en.srt") and os.path.isfile(base + ".zh.srt")):
        return None, f"找不到 {name} 导出的字幕：先运行 python tools/movie.py subs --all"
    subs = core.EpisodeSubs.read(base + ".en.srt", base + ".zh.srt")
    idx = next((i for i, c in enumerate(subs.en) if abs(c["start"] - origin["t"]) < 0.001), None)
    if idx is None:
        return None, "导出的字幕里找不到这句台词了"
    return subs.scene(idx, keep=core.locate(subs.en[idx]["text"], card.get("surface") or card["word"])), None


def make_edit(root, e, cards, read_lookup, dictionary):
    """改卡的一条 → tutor.py add-movie 的 {"id", "card": {要换的字段}}。cards 是 full_cards 的结果。
    - 换考的意思：lookup + sense 或 gloss（可选 headword），同以前；不写就不换。义项只从 lookup 文件里挑（当时的 pull
      文件早就不在手边了）。
    - example：dict 换成最常见的意思的词典例句（同时要用 lookup 把意思换成那个词条的 common），卡上原来的台词放进
      line；line 换回念台词（line、usage 去掉）。不写就照卡上现在念的。
    - usage、phrase：写法同整理（编号用 lookup 文件里的）；usage 只在念词典例句时能写。span：念台词时换整句或这一条。
    - 每一条都按新规则补齐：念台词的卡补 prev_zh（上一句的中文，从导出的字幕里找）、给 example 写上
      src；more 照词头重新算。{"edit": 卡号} 不写别的就是只补齐。排期、级别、出处不动。"""
    card = cards.get(e.get("edit"))
    if card is None:
        return None, f"没有这张词卡：{e.get('edit')}"
    if e.get("span") not in (None, "sentence", "cue"):
        return None, "span 只能是 sentence 或 cue"
    kind = e.get("example")
    if kind not in (None,) + EXAMPLE_KINDS:
        return None, "example 只能是 line（念台词）或 dict（念最常见的意思的词典例句）"
    out, fields = {}, None
    if "gloss" in e or e.get("lookup"):
        fields, why = pick_sense(e, [], read_lookup, card["word"])
        if why:
            return None, why
        out.update(sense=fields["sense"], accept_zh=fields["accept_zh"])
        if fields["word"] != card["word"] or fields["entry"] is not None:
            out.update(word=fields["word"], ipa_us=card_ipa(fields, dictionary))
        if fields["pos"] is not None or fields["word"] != card["word"]:
            out["pos"] = fields["pos"]
    elif "sense" in e or "headword" in e:
        return None, "换意思要写 lookup（先运行 python tools/movie.py lookup）加 sense，或者写 gloss"
    was_dict = card["example"].get("src") == "cambridge"
    line = card.get("line") if was_dict else {"en": card["example"]["en"], "zh": card["example"].get("zh")}
    dict_now = was_dict if kind is None else kind == "dict"
    if kind == "dict":
        common = ((fields or {}).get("entry") or {}).get("common") or {}
        if fields is None or "gloss" in e or common.get("n") != e.get("sense"):
            return None, "example 写 dict 时要同时用 lookup 把意思换成那个词条最常见的意思（common.n）"
        if not common.get("example"):
            return None, "最常见的意思在词典里没有合适的例句：念台词（example 写 line）"
        out.update(example={"en": common["example"]["en"], "zh": common["example"].get("zh"), "src": "cambridge"},
                   line=line, prev_zh=None)
    if dict_now:
        if e.get("span"):
            return None, "span 只在念台词时能写"
    else:
        scene, why = _origin_scene(root, card)
        if why:
            return None, why
        if e.get("span"):
            if scene is None:
                return None, "这张卡的台词当时没对上字幕，换不了 span"
            line = make_example({"word": card.get("surface"), "cue": scene["cue"], "sentence": scene["sentence"]},
                                e["span"])
        if kind == "line" or e.get("span") or card["example"].get("src") != "line":
            out["example"] = dict(line, src="line")
        if was_dict:
            out.update(line=None, usage=None)
        out["prev_zh"] = scene["prev"].get("ctx_zh") if scene and scene["prev"] else None
    if "usage" in e:
        if not dict_now:
            return None, "usage 只能在念词典例句时写：念台词时考的就是这句里的意思"
        u_entry, u, why = ref_sense(e["usage"], [], read_lookup, "usage", gloss_ok=True)
        if why:
            return None, why
        out["usage"] = card_sense(u, u_entry["src"] if u_entry else "model")
    if "phrase" in e:
        phrase, why = make_phrase(e["phrase"], [], read_lookup, line["en"])
        if why:
            return None, why
        out["phrase"] = phrase
    skip = (out.get("phrase") or card.get("phrase") or {}).get("hw")
    out["more"] = core.more_phrases(out.get("word", card["word"]), dictionary(), skip=skip)
    return {"id": e["edit"], "card": out}, None


def cmd_build(root, args, now=None, open_dictionary=dict_ipa.open_default):
    """按决定文件（模型写的 inbox/movie-decide-*.json）填卡、改卡，写 inbox/movie-add-*.json 给 tutor.py add-movie。
    检查：pull 文件里每一条都有决定（--all 拉出来的、已经有决定的可以不写）；编号、义项编号都存在；gloss 有 zh 和非空的
    accept_zh；link 指的卡存在；改卡（edits）指的是词卡。有问题时不写文件，列出每一处问题。只输出一行 JSON。
    要学的卡另算讲词用的搭配（movie_core.more_phrases），动词多的会慢几秒。
    只改卡时决定文件里可以没有 pull 和 items。"""
    if len(args) != 1:
        return {"ok": False, "msg": USAGE}
    try:
        decide = _read_json(root, args[0])
        pull = _read_json(root, decide["pull"]) if decide.get("pull") else None
        items = {it["n"]: it for it in pull["items"]} if pull else {}
    except (OSError, ValueError, KeyError, TypeError) as e:
        return {"ok": False, "msg": f"读不了决定文件或它指的 pull 文件：{e}"}
    if pull is None and not decide.get("edits"):
        return {"ok": False, "msg": "决定文件要有 pull 和 items（整理），或者 edits（改卡）"}
    problems, decisions = [], {}
    for i, d in enumerate(decide.get("items") or []):
        n = d.get("n") if isinstance(d, dict) else None
        if n not in items:
            problems.append(f"items[{i}]：pull 文件里没有第 {n} 条")
        elif n in decisions:
            problems.append(f"第 {n} 条有两个决定")
        else:
            decisions[n] = d
    for n, it in items.items():
        if n not in decisions and not it.get("prior"):
            problems.append(f"第 {n} 条（{it['word']}）没有决定")
    cards = {c["id"]: c for c in tutor.run(["movie", "seen"], home=root)["cards"]}
    lookups, opened = {}, []

    def read_lookup(path):
        if path not in lookups:
            lookups[path] = _read_json(root, path)
        return lookups[path]

    def dictionary():
        if not opened:
            opened.append(open_dictionary(root))
        return opened[0]

    built = []
    for n in sorted(decisions):
        d, it = decisions[n], items[n]
        decision = d.get("decision")
        prior = it.get("prior")
        if prior and prior["decision"] in ("learn", "link"):
            problems.append(f"第 {n} 条已经要学了（{prior['card']}），不能再改；要改那张卡的意思用改卡")
            continue
        row = {"key": it["key"], "clicks": it["clicks"], "word": it["word"], "decision": decision,
               "reason": d.get("reason")}
        if decision == "learn":
            card, why = make_card(pull, it, d, read_lookup, dictionary)
            if why:
                problems.append(f"第 {n} 条（{it['word']}）：{why}")
                continue
            row.update(card=card, ref=n)
        elif decision == "link":
            target = d.get("link")
            if isinstance(target, int) and not isinstance(target, bool):
                if decisions.get(target, {}).get("decision") != "learn":
                    problems.append(f"第 {n} 条关联的第 {target} 条不是这个文件里要学的")
                row["link_ref"] = target
            elif isinstance(target, str) and target in cards:
                row["link"] = target
            else:
                problems.append(f"第 {n} 条：link 写已有的词卡号（MV.…）或这个文件里要学的那一条的序号，收到 {target!r}")
        elif decision == "junk":
            if not isinstance(d.get("reason"), str) or not d["reason"].strip():
                problems.append(f"第 {n} 条筛掉要写原因（reason）")
        elif decision != "skip":
            problems.append(f"第 {n} 条的 decision 只能是 learn、link、skip、junk，收到 {decision!r}")
        built.append(row)
    edits = []
    full = full_cards(root) if decide.get("edits") else {}
    for i, e in enumerate(decide.get("edits") or []):
        edit, why = make_edit(root, e, full, read_lookup, dictionary) if isinstance(e, dict) else (None, "必须是对象")
        if why:
            problems.append(f"edits[{i}]（{e.get('edit') if isinstance(e, dict) else e}）：{why}")
        else:
            edits.append(edit)
    if problems:
        return {"ok": False, "problems": problems}
    stamp = _stamp(now)
    label = ep_label(pull["show"], pull["ep"]) if pull else "edit"
    batch = f"madd-{label}-{stamp}" if pull else f"medit-{stamp}"
    data = {"batch": batch, "show": pull["show"], "ep": pull["ep"], "items": built} if pull else {"batch": batch}
    if edits:
        data["edits"] = edits
    file = _write_inbox(root, f"movie-add-{label}-{stamp}.json", data)
    count = Counter(row["decision"] for row in built)
    return {"ok": True, "file": file, "batch": batch, "learn": count["learn"], "link": count["link"],
            "skip": count["skip"], "junk": count["junk"], "edit": len(edits)}


def main(argv=None, root=None, **kwargs):
    argv = sys.argv[1:] if argv is None else argv
    root = root or ROOT
    if argv[:1] == ["subs"]:
        out = cmd_subs(root, argv[1:], **kwargs)
    elif argv[:1] == ["llplayer"]:
        out = cmd_llplayer(root, argv[1:], **kwargs)
    elif argv[:1] == ["pull"]:
        out = cmd_pull(root, argv[1:], **kwargs)
    elif argv[:1] == ["lookup"]:
        out = cmd_lookup(root, argv[1:], **kwargs)
    elif argv[:1] == ["build"]:
        out = cmd_build(root, argv[1:], **kwargs)
    else:
        out = {"ok": False, "msg": USAGE}
    print(json.dumps(out, ensure_ascii=False))
    return out


if __name__ == "__main__":
    main()
