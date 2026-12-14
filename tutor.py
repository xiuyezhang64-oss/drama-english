#!/usr/bin/env python3
"""看剧学英语的状态脚本：点词整理的结果、每天的新词、复习排期。

只用标准库。所有学习状态都在 state/log.jsonl（只追加的事件日志），由本脚本独占写入。

用法（在项目根目录）：
  python tutor.py movie           （状态：到期几张、排队几个、哪几集有没整理的点词）
  python tutor.py add-movie inbox/movie-add-....json   （导入整理的结果，tools/movie.py build 写的）
  python tutor.py movie new [--more N]   （今天还能学的排队词；--more N 是名额用完以后再学几个）
  python tutor.py movie review [--busy] [--more N] | movie show <batch>   （发一组到期的词 / 把发出的一组再渲染一遍）
  python tutor.py movie episode <集> [--drill]   （第 N 集全部：这一集排队的词；--drill 把这一集的词全部出一遍）
  python tutor.py movie seen      （只读：处理过的点词和全部词卡，tools/movie.py 用）
  python tutor.py record <batch> <id>=1|0[:TAG,TAG] ... [--busy]
  python tutor.py record inbox/<batch>.json
  python tutor.py undo <batch>
记录文件（record inbox/<batch>.json）里的 retire 是要退掉的错句卡 id 列表；starts 是讲过、开始学的词卡号。
"""
import hashlib
import json
import math
import os
import re
import shutil
import sys
from collections import Counter
from datetime import date, datetime, timedelta

LADDER = [1, 3, 7, 14, 30, 60, 120]  # 每档间隔（天）；答对升一档，答错退到一半的档位（stage // 2），不清零
DAY_ROLLOVER_HOURS = 4               # 凌晨 4 点换日
BATCH_SIZE = 10
MOVIE_NEW_PER_DAY = 5                # 每天新学的词（config.json 的 movie.new_per_day）
MOVIE_DAILY_CAP = 60
MOVIE_BUSY_CAP = 30
BACKUP_KEEP = 14

TAGS = {"TNS", "ART", "AGR", "NUM", "WO", "PREP", "POS", "COLL", "WC", "SPELL", "MISS"}
TASKS = {"sentence"}
LEVELS = {"say", "know"}             # 要会说 / 认得就行
SYSTEM_BATCHES = ("extra-",)         # 系统写的批次，不能 undo
MOVIE_SRC = {"cambridge", "ecdict", "model"}   # 词卡的义项：剑桥、ECDICT，或者词典里没有、模型写的解释
MOVIE_DECISIONS = {"learn", "link", "skip", "junk"}
MOVIE_ADD_KEYS = {"batch", "show", "ep", "items", "edits"}
MOVIE_EDIT_KEYS = {"word", "pos", "sense", "accept_zh", "ipa_us", "example", "line", "usage", "phrase", "prev_zh",
                   "more"}                     # 改卡能换的：排期、级别、出处不动
MOVIE_ITEM_KEYS = {"key", "clicks", "word", "decision", "reason", "card", "ref", "link", "link_ref"}
MOVIE_CARD_KEYS = {"word", "surface", "pos", "level", "sense", "example", "accept_zh", "ipa_us", "origin",
                   "line", "usage", "phrase", "prev_zh", "more"}
MOVIE_SENSE_KEYS = {"zh", "en", "gw", "cefr", "src"}
MOVIE_EXAMPLE_SRC = {None, "line", "cambridge"}   # 念的句子：台词（11-17 以前的卡没写 src，也是台词）或剑桥的例句
MOVIE_PHRASE_KEYS = {"hw", "zh", "cefr", "src", "as"}
MOVIE_MORE_MAX = 2
PAYLOAD_KEYS = {"batch", "reviews", "attempts", "mistakes", "words", "retire", "starts"}
REVIEW_KEYS = {"id", "ok", "tags"}
ATTEMPT_KEYS = {"task", "prompt", "text", "fix", "ok", "tags", "note"}
MISTAKE_KEYS = {"prompt", "answer", "tags", "cloze", "accept", "movie"}
WORD_UPDATE_KEYS = {"id", "level", "mine", "mine_zh"}

BATCH_RE = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
MOVIE_TAG_RE = re.compile(r"<[^>]+>|\{\\[^}]*\}")   # 同 tools/movie_core.TAG_RE：字幕里的 <i>…</i>、{\an8}
MOVIE_EP_RE = re.compile(r"^S(\d+)E(\d+)$")
EP_ARG_RE = re.compile(r"^(?:S(\d{1,2})\s*)?E?(\d{1,3})$", re.I)


class TutorError(Exception):
    def __init__(self, message, allowed=None):
        super().__init__(message)
        self.allowed = allowed


def study_day(now):
    return (now - timedelta(hours=DAY_ROLLOVER_HOURS)).date()


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def normalize(text):
    return " ".join(text.lower().split()) if text else None


def _str_list(value):
    return isinstance(value, list) and bool(value) and all(isinstance(a, str) and a.strip() for a in value)


def _dedup(values):
    """去掉空值，按小写去重，保持顺序。"""
    out, seen = [], set()
    for v in values:
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    return out


def cloze_match(sentence, word):
    """把例句里目标词的每一处都挖空，返回 (挖空句, 句中实际形式)；找不到返回 (None, None)。"""
    if not sentence or not word:
        return None, None
    stem = word[:-1] if word[-1] in "ey" else word
    if " " not in word and len(stem) >= 4:
        pattern = re.compile(r"(?<![A-Za-z])" + re.escape(stem) + r"[A-Za-z]*", re.I)  # 同时覆盖原形和变形
    else:
        pattern = re.compile(r"(?<![A-Za-z])" + re.escape(word) + r"(?![A-Za-z])", re.I)
    found = pattern.search(sentence)
    if not found:
        return None, None
    return pattern.sub("____", sentence), found.group(0)


def vocab_cloze(sentence, word):
    """挖空：先照 cloze_match；挖不出时再认"原形 + s / es / ed / d / ing"。
    cloze_match 对 3 个字母以内的短词只认原形（不然 lot 会挖到 lottery），lots 这种就靠这里补上。"""
    blank, form = cloze_match(sentence, word)
    if blank or not sentence or not word or " " in word:
        return blank, form
    pattern = re.compile(r"(?<![A-Za-z])" + re.escape(word) + r"(?:s|es|ed|d|ing)(?![A-Za-z])", re.I)
    found = pattern.search(sentence)
    if not found:
        return None, None
    return pattern.sub("____", sentence), found.group(0)


class Paths:
    def __init__(self, home):
        self.home = home
        self.state = os.path.join(home, "state")
        self.log = os.path.join(self.state, "log.jsonl")
        self.backup = os.path.join(self.state, "backup")
        self.config = os.path.join(home, "config.json")

    def resolve(self, path):
        if os.path.isabs(path) or os.path.exists(path):
            return path
        return os.path.join(self.home, path)


def read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        raise TutorError(f"找不到文件：{path}")
    except UnicodeDecodeError:
        raise TutorError(f"{path} 不是 UTF-8 编码：请用 Write 工具重写这个文件（不要用 PowerShell 写文件）")
    except json.JSONDecodeError as e:
        raise TutorError(f"{path} 不是合法 JSON：{e}")


def stamp(now, event, day=None):
    event = dict(event)
    event["ts"] = now.astimezone().isoformat(timespec="seconds")
    event["day"] = (day or study_day(now)).isoformat()
    return event


def append_events(paths, events):
    os.makedirs(paths.state, exist_ok=True)
    if os.path.exists(paths.log) and os.path.getsize(paths.log) > 0:
        with open(paths.log, "rb") as f:
            f.seek(-1, os.SEEK_END)
            needs_newline = f.read(1) != b"\n"  # 上次写到一半的尾行不能吞掉这次的记录
    else:
        needs_newline = False
    with open(paths.log, "a", encoding="utf-8", newline="\n") as f:
        if needs_newline:
            f.write("\n")
        for ev in events:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def backup_log(paths, day):
    if not os.path.exists(paths.log):
        return
    os.makedirs(paths.backup, exist_ok=True)
    dst = os.path.join(paths.backup, f"{day.isoformat()}.jsonl")
    if not os.path.exists(dst):
        shutil.copy2(paths.log, dst)
    files = sorted(f for f in os.listdir(paths.backup) if f.endswith(".jsonl"))
    for old in files[:-BACKUP_KEEP]:
        os.remove(os.path.join(paths.backup, old))


# ---------- 状态：对事件日志做 fold ----------

class State:
    def __init__(self):
        self.items = {}              # id -> 条目状态（词卡 movie、错句卡 mistake）
        self.used_ids = set()        # 出现过的所有 batch id
        self.recorded_ids = set()    # 已记录（含已撤销）的 batch id，不含 issued
        self.undone = set()
        self.issued = {}             # batch -> {day, ids, busy, phase, modes, ep}
        self.reviews = []            # 计入排期的复习 [{day, id, ok, tags}]
        self.extra = Counter()       # day -> 用户当天明确要求多做的复习张数（--more N）
        self.movie_decided = {}      # 整理条目的键 -> 最后一次的决定 {decision, card, show, ep}
        self.movie_recent = None     # 最近整理过的 (剧名, 集号)
        self.movie_shows = {}        # 剧名 -> 第一次整理它的先后，排队用
        self.warnings = []


def read_events(paths, st):
    events = []
    if not os.path.exists(paths.log):
        return events
    with open(paths.log, "rb") as f:
        for lineno, raw in enumerate(f, 1):
            try:
                line = raw.decode("utf-8-sig" if lineno == 1 else "utf-8").strip()
                if not line:
                    continue
                event = json.loads(line)
                if not isinstance(event, dict) or "type" not in event:
                    raise ValueError
                date.fromisoformat(event["day"])
            except (UnicodeDecodeError, ValueError, KeyError, TypeError):
                st.warnings.append(f"state/log.jsonl 第 {lineno} 行损坏，已跳过（备份在 state/backup/）")
                continue
            events.append(event)
    return events


def new_mistake_item(e, day):
    """错句卡：造句时改过的句子，挂在一张词卡上，第二天开始复习。"""
    return {"id": e["id"], "kind": "mistake", "stage": 0, "due": day + timedelta(days=LADDER[0]), "retired": False,
            "created": day, "prompt": e["prompt"], "answer": e["answer"], "tags": e.get("tags", []),
            "cloze": e.get("cloze"), "accept": e.get("accept"), "movie": e["movie"]}


def load_state(home):
    paths = Paths(home)
    st = State()
    events = read_events(paths, st)
    st.undone = {e.get("target") for e in events if e.get("type") == "undo"}
    for e in events:
        kind, batch = e.get("type"), e.get("batch")
        st.used_ids.add(batch)
        if kind != "issued":
            st.recorded_ids.add(batch)
        if kind == "undo" or batch in st.undone:
            continue
        day = date.fromisoformat(e["day"])
        item = st.items.get(e.get("id"))
        if kind == "issued":
            st.issued[batch] = {"day": day, "ids": e["ids"], "busy": e.get("busy", False),
                                "phase": e.get("phase", "review"), "modes": e.get("modes", {}), "ep": e.get("ep")}
        elif kind == "new":
            if item is not None:
                item["retired"] = False
            else:
                st.items[e["id"]] = new_movie_item(e, day) if e["kind"] == "movie" else new_mistake_item(e, day)
        elif kind == "retire":
            if item is not None:
                item["retired"] = True
        elif kind == "review":
            if item is None or item["retired"]:
                continue
            if item["kind"] == "movie":
                counted = movie_review(item, day, e["ok"], st.issued.get(batch, {}).get("phase"))
            else:
                counted = day >= item["due"]      # 提前或同日重复的作答只留日志，不影响排期
                if counted:
                    item["stage"] = min(item["stage"] + 1, len(LADDER) - 1) if e["ok"] else item["stage"] // 2
                    item["due"] = day + timedelta(days=LADDER[item["stage"]])
            if counted:
                st.reviews.append({"day": day, "id": e["id"], "ok": e["ok"], "tags": e.get("tags", [])})
        elif kind == "extra":
            st.extra[day] += e["n"]
        elif kind == "word":
            if item is not None and item["kind"] == "movie":
                if e.get("level") in LEVELS:
                    item["level"] = e["level"]
                if e.get("mine"):
                    item["mine"], item["mine_zh"] = e["mine"], e.get("mine_zh")
        elif kind == "medit":
            if item is not None and item["kind"] == "movie":
                item["card"] = {**item["card"], **e["card"]}
        elif kind == "mstart":
            if item is not None and item["kind"] == "movie" and item["mstate"] == "wait":
                start_movie(item, day)
        elif kind == "mdecide":
            where = [e["show"], e.get("ep")]
            st.movie_decided[e["key"]] = {"decision": e["decision"], "card": e.get("card"),
                                          "show": e["show"], "ep": e.get("ep")}
            st.movie_recent = tuple(where)
            st.movie_shows.setdefault(e["show"], len(st.movie_shows))
            card = st.items.get(e.get("card") or "")
            if e["decision"] == "link" and card and card["kind"] == "movie" and where not in card["episodes"]:
                card["episodes"].append(where)
    return st


def cap_left(st, day, busy=False):
    """今天还能出几张：每天的上限（忙碌模式用小的那个），加上用户今天明确要求多做的（--more N），减去已经做的。
    上限是管模型自己出题的，不是管用户的。"""
    cap = MOVIE_BUSY_CAP if busy else MOVIE_DAILY_CAP
    return cap + st.extra[day] - sum(1 for r in st.reviews if r["day"] == day)


def parse_more(args, usage):
    """review 后面的参数：没有是 0；--more N 是 N（1 到 200）；别的写法报用法。"""
    if not args:
        return 0
    if len(args) != 2 or args[0] != "--more" or not args[1].isdigit() or not 1 <= int(args[1]) <= 200:
        raise TutorError(usage)
    return int(args[1])


def grant_more(paths, st, now, busy, more):
    """用户明确要求今天多做 more 张：今天的上限已经用完时才加；没用完就不加，照常发题，
    免得重复运行把上限越加越高。返回最新的状态。"""
    day = study_day(now)
    if not more or cap_left(st, day, busy) > 0:
        return st
    k = 1
    while f"extra-{day:%Y%m%d}-{k}" in st.used_ids:
        k += 1
    event = {"type": "extra", "batch": f"extra-{day:%Y%m%d}-{k}", "n": more}
    append_events(paths, [stamp(now, event)])
    return load_state(paths.home)


def render_mistake(item):
    out = {"id": item["id"], "kind": "mistake", "mode": "mistake", "prompt": item["prompt"], "answer": item["answer"]}
    if item.get("cloze"):
        out.update(prompt=f"{item['prompt']} ｜ {item['cloze']}", accept=item["accept"])
    return out


def _need_str(obj, key, where, errors, required=True):
    value = obj.get(key)
    if value is None or value == "":
        if required:
            errors.append(f"{where}.{key} 必填")
        return None
    if not isinstance(value, str):
        errors.append(f"{where}.{key} 必须是字符串")
        return None
    return value


def _check_tags(tags, where):
    if tags is None:
        return []
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise TutorError(f"{where} 的 tags 必须是字符串列表", allowed=TAGS)
    bad = [t for t in tags if t not in TAGS]
    if bad:
        raise TutorError(f"{where} 有未知错误标签 {bad}，只能用：{', '.join(sorted(TAGS))}", allowed=TAGS)
    return tags


def _check_keys(obj, allowed, where):
    if not isinstance(obj, dict):
        raise TutorError(f"{where} 必须是对象")
    extra = sorted(set(obj) - allowed)
    if extra:
        raise TutorError(f"{where} 有不认识的字段 {extra}（拼错了？），只能用：{', '.join(sorted(allowed))}",
                         allowed=allowed)


def _list(payload, key):
    value = payload.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise TutorError(f"{key} 必须是列表")
    return value


def parse_tokens(tokens):
    reviews = []
    for tok in tokens:
        m = re.match(r"^([^=\s]+)=([01])(?::([A-Z,]*))?$", tok)
        if not m:
            raise TutorError(f"无法解析 {tok}；复习结果写成 <id>=1 或 <id>=0:TAG,TAG")
        tags = [t for t in (m.group(3) or "").split(",") if t]
        reviews.append({"id": m.group(1), "ok": m.group(2) == "1", "tags": _check_tags(tags, tok)})
    return reviews


def parse_payload(payload):
    _check_keys(payload, PAYLOAD_KEYS, "记录文件")
    reviews = []
    for i, r in enumerate(_list(payload, "reviews")):
        _check_keys(r, REVIEW_KEYS, f"reviews[{i}]")
        if not isinstance(r.get("id"), str) or not isinstance(r.get("ok"), bool):
            raise TutorError(f"reviews[{i}] 需要 id（字符串）和 ok（true/false）")
        reviews.append({"id": r["id"], "ok": r["ok"], "tags": _check_tags(r.get("tags"), f"reviews[{i}]")})
    attempts = []
    for i, a in enumerate(_list(payload, "attempts")):
        where = f"attempts[{i}]"
        _check_keys(a, ATTEMPT_KEYS, where)
        if a.get("task") not in TASKS:
            raise TutorError(f"{where}.task 不合法：{a.get('task')}", allowed=TASKS)
        if not isinstance(a.get("text"), str) or not a["text"].strip():
            raise TutorError(f"{where}.text 必填（用户的原文作答）")
        if not isinstance(a.get("ok"), bool):
            raise TutorError(f"{where}.ok 必须是 true/false（只看首次作答）")
        for key in ("prompt", "fix", "note"):
            if a.get(key) is not None and not isinstance(a[key], str):
                raise TutorError(f"{where}.{key} 必须是字符串")
        attempts.append({
            "task": a["task"], "prompt": a.get("prompt"), "text": a["text"],
            "fix": a.get("fix"), "ok": a["ok"], "tags": _check_tags(a.get("tags"), where), "note": a.get("note"),
        })
    mistakes = []
    for i, m in enumerate(_list(payload, "mistakes")):
        where = f"mistakes[{i}]"
        _check_keys(m, MISTAKE_KEYS, where)
        for key in ("prompt", "answer"):
            if not isinstance(m.get(key), str) or not m[key].strip():
                raise TutorError(f"{where}.{key} 必填")
        cloze, accept = m.get("cloze"), m.get("accept")
        if cloze is not None:
            if not isinstance(cloze, str) or "____" not in cloze:
                raise TutorError(f"{where}.cloze 必须是带 ____ 的英文句子（改好的句子里把改动的地方挖空）")
            if not _str_list(accept):
                raise TutorError(f"{where}.accept 必填：填空处可接受的写法（字符串列表）")
            filled = cloze.replace("____", accept[0], 1)
            if normalize(filled) != normalize(m["answer"]):
                raise TutorError(f"{where}.cloze 用 accept 的第一个填回去要等于 answer，现在填回去是：{filled}")
        elif accept is not None:
            raise TutorError(f"{where}.accept 只能和 cloze 一起用")
        if not isinstance(m.get("movie"), str) or not m["movie"].startswith("MV."):
            raise TutorError(f"{where}.movie 必填：这句练的是哪个词，写词卡的 id（MV. 开头，比如 MV.blorp）")
        mistake = {"prompt": m["prompt"], "answer": m["answer"], "movie": m["movie"],
                   "tags": _check_tags(m.get("tags"), where)}
        if cloze is not None:
            mistake.update(cloze=cloze, accept=accept)
        mistakes.append(mistake)
    updates = []
    for i, w in enumerate(_list(payload, "words")):
        where = f"words[{i}]"
        _check_keys(w, WORD_UPDATE_KEYS, where)
        if not isinstance(w.get("id"), str):
            raise TutorError(f"{where}.id 必填（词卡的 id，比如 MV.blorp）")
        if w.get("level") is not None and w["level"] not in LEVELS:
            raise TutorError(f"{where}.level 只能是 say 或 know", allowed=LEVELS)
        if w.get("mine") is not None and (not isinstance(w["mine"], str) or not w["mine"].strip()):
            raise TutorError(f"{where}.mine 必须是非空字符串（用户造的句子，改好的版本）")
        if w.get("mine_zh") is not None and (not isinstance(w["mine_zh"], str) or not w["mine_zh"].strip()):
            raise TutorError(f"{where}.mine_zh 必须是非空字符串（这句的中文意思）")
        if w.get("mine") is not None and w.get("mine_zh") is None:
            raise TutorError(f"{where}.mine_zh 必填：写 mine 时要同时写这句的中文意思（说卡的题面用）")
        if w.get("mine_zh") is not None and w.get("mine") is None:
            raise TutorError(f"{where}.mine_zh 只能和 mine 一起写")
        if w.get("level") is None and w.get("mine") is None:
            raise TutorError(f"{where} 至少要有 level 或 mine")
        updates.append({k: w[k] for k in ("id", "level", "mine", "mine_zh") if w.get(k) is not None})
    retire = payload.get("retire") or []
    if not isinstance(retire, list) or not all(isinstance(i, str) for i in retire):
        raise TutorError("retire 必须是错句卡 id 的列表，比如 [\"M.movie-20260101-2130.2\"]")
    starts = []
    for i, s in enumerate(_list(payload, "starts")):
        if not isinstance(s, str) or not s.startswith("MV.") or s in starts:
            raise TutorError(f"starts[{i}] 必须是不重复的词卡号（MV. 开头），收到 {s!r}")
        starts.append(s)
    return reviews, attempts, mistakes, updates, _dedup(retire), starts


def cmd_record(paths, st, now, args, busy):
    if not args:
        raise TutorError("用法：python tutor.py record <batch> <id>=1|0[:TAG] ...  或  record inbox/<batch>.json")
    target, rest = args[0], args[1:]
    if target.lower().endswith(".json"):
        path = paths.resolve(target)
        payload = read_json(path)
        if not isinstance(payload, dict):
            raise TutorError("记录文件必须是 JSON 对象")
        batch = payload.get("batch") or os.path.splitext(os.path.basename(path))[0]
        reviews, attempts, mistakes, updates, retire, starts = parse_payload(payload)
    else:
        batch = target
        reviews = parse_tokens(rest)
        attempts, mistakes, updates, retire, starts = [], [], [], [], []
    if not isinstance(batch, str) or not BATCH_RE.match(batch):
        raise TutorError("batch id 只能含字母、数字和 . _ : -，最长 80")
    if not (reviews or attempts or mistakes or updates or retire or starts):
        raise TutorError("没有可记录的内容")
    if batch in st.undone:
        raise TutorError(f"批次 {batch} 已撤销，不能再用这个 id：请改用新 id 重记，例如 {batch}-b")
    if batch in st.recorded_ids:
        return {"batch": batch, "skipped": True, "next": None,
                "say": "这个批次已经记录过，没有重复记账；新内容请换一个 batch id。"}
    for r in reviews:
        item = st.items.get(r["id"])
        if item is None or item["retired"]:
            raise TutorError(f"没有这个条目：{r['id']}（请用 movie review 输出里的 id）")
        if item["kind"] == "movie" and item["mstate"] == "wait" and st.issued.get(batch, {}).get("phase") != "episode":
            raise TutorError(f"{r['id']} 还在排队、没开始学（讲过以后写进记录文件的 starts）")
    for iid in [u["id"] for u in updates] + [m["movie"] for m in mistakes]:
        if st.items.get(iid, {}).get("kind") != "movie":
            raise TutorError(f"没有这张词卡：{iid}")
    for iid in retire:
        item = st.items.get(iid)
        if item is None or item["kind"] != "mistake" or item["retired"]:
            raise TutorError(f"retire 只接受还没退役的错句卡：{iid}")
    for s in starts:
        item = st.items.get(s)
        if item is None or item["kind"] != "movie" or item["retired"]:
            raise TutorError(f"starts 里没有这张词卡：{s}")
        if item["mstate"] != "wait":
            raise TutorError(f"{s} 已经在学了，不用再写进 starts")

    events = [{"type": "mstart", "id": s} for s in starts]
    events += [{"type": "review", **r} for r in reviews]
    events += [{"type": "attempt", **a} for a in attempts]
    events += [{"type": "new", "id": f"M.{batch}.{i}", "kind": "mistake", **m} for i, m in enumerate(mistakes, 1)]
    events += [{"type": "word", **u} for u in updates]
    events += [{"type": "retire", "id": iid} for iid in retire]
    append_events(paths, [stamp(now, {"batch": batch, **e}) for e in events])

    out = {"batch": batch, "skipped": False,
           "recorded": {"reviews": len(reviews), "attempts": len(attempts), "mistakes": len(mistakes),
                        "words": len(updates), "retired": len(retire), "starts": len(starts)},
           "next": None, "say": "已记录。"}
    if reviews and batch in st.issued:  # 只有发出的批次才接着发下一组；申诉重记不再出新题
        info = st.issued[batch]
        out["next"] = issue_movie_batch(paths, load_state(paths.home), now, info["phase"], busy or info["busy"],
                                        ep=info.get("ep"))
        out["say"] = out["next"]["say"]
    return out


def cmd_undo(paths, st, now, args):
    if len(args) != 1:
        raise TutorError("用法：python tutor.py undo <batch>")
    target = args[0]
    if target in st.undone:
        return {"batch": target, "skipped": True, "say": "这个批次已经撤销过了。"}
    if target.startswith(SYSTEM_BATCHES):
        raise TutorError("系统批次（当天多放的名额）不能撤销")
    if target not in st.recorded_ids:
        if target in st.issued:
            raise TutorError("这个批次还没记录，不需要撤销：直接按改判后的结果 record 即可")
        raise TutorError(f"找不到批次 {target}")
    append_events(paths, [stamp(now, {"type": "undo", "batch": f"undo-{target}", "target": target})])
    if target.startswith("madd-"):                # 整理结果的导入：重新 build 一个文件再导入
        return {"batch": target, "undone": True,
                "say": f"已撤销 {target}：这一批的决定和卡都退回到导入以前。要重新导入，改好决定文件再运行 "
                       "python tools/movie.py build，导入它新写的文件。"}
    return {"batch": target, "undone": True, "rerecord_as": f"{target}-b",
            "say": f"已撤销 {target}。请用新 id {target}-b 把整批（含 mistakes）重新记录。"}


def load_voice(paths):
    if not os.path.exists(paths.config):
        return True
    return read_json(paths.config).get("voice", True) is not False


# ---------- 点词整理、词卡、复习 ----------
# 看剧时点过的词（tools/movie_capture.py 写的 movie/clicks.jsonl）经 tools/movie.py 整理成词卡，由 add-movie 导入。

def movie_key(show, ep, cue, word):
    """整理条目的键：剧名、集号、去掉标记并压过空白的这条字幕、小写的词。同一集看第二遍又点了同一句里的同一个词，
    键不变，处理过就不再拉出来（点词记录的 id 每点一次就是新的）。tools/movie.py 也用它。"""
    text = " ".join(MOVIE_TAG_RE.sub("", cue or "").split())
    word = (word or "").strip("'’‘\"-").lower()
    raw = "\x1f".join([show or "", ep or "", text, word])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def read_clicks(home):
    """采集程序写的 movie/clicks.jsonl（只读，任何时候都不改它）：(记录列表, 跳过的行数)。
    解析不了的行跳过（采集程序写到一半被关掉，最多坏最后一行）；认不出在放哪个视频的（没有 file 或 show）也跳过。"""
    path = os.path.join(home, "movie", "clicks.jsonl")
    out, skipped = [], 0
    if not os.path.exists(path):
        return out, skipped
    with open(path, "rb") as f:
        for raw in f:
            if not raw.strip():
                continue
            try:
                rec = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                skipped += 1
                continue
            if isinstance(rec, dict) and isinstance(rec.get("cue"), str) and rec.get("file") and rec.get("show"):
                out.append(rec)
            else:
                skipped += 1
    return out, skipped


def _ep_parts(ep):
    m = MOVIE_EP_RE.match(ep or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def resolve_episode(arg, choices, recent=None):
    """用户说的集 → choices（已知的 [(剧名, 集号)]）里的一个 (剧名, 集号)。可以写 S01E01、E01、1。
    对得上的不止一集时，按 recent（最近整理过的 (剧名, 集号)）的那部剧、那一季来挑；还是挑不出唯一的一集就报错，
    列出可选的。没有集号的视频（集号是 None）写剧名。tools/movie.py pull 也用它。"""
    choices = list(dict.fromkeys(tuple(c) for c in choices))
    text = (arg or "").strip()
    named = [c for c in choices if c[1] is None and c[0].lower() == text.lower()]
    if named:
        return named[0]
    m = EP_ARG_RE.match(text)
    cands = []
    if m:
        season, number = (int(m.group(1)) if m.group(1) else None), int(m.group(2))
        cands = [c for c in choices if _ep_parts(c[1]) and _ep_parts(c[1])[1] == number
                 and (season is None or _ep_parts(c[1])[0] == season)]
        if len(cands) > 1 and recent:
            rs = _ep_parts(recent[1])
            narrowed = [c for c in cands if c[0] == recent[0]
                        and (season is not None or (rs is not None and _ep_parts(c[1])[0] == rs[0]))]
            cands = narrowed or cands
    if len(cands) == 1:
        return cands[0]
    listed = "、".join(f"{s} {e}" if e else s for s, e in (cands or choices)) or "（还没有）"
    raise TutorError(f"{'说不清是哪一集' if cands else '找不到这一集'}：{arg}。可选的：{listed}")


def movie_unsorted(home, st):
    """还没整理的点词，按集：[{"show", "ep", "words": 不同的条目数, "clicks": 点了几次}]，第一次点词早的那一集在前。"""
    groups = {}
    for rec in read_clicks(home)[0]:
        key = movie_key(rec["show"], rec.get("ep"), rec["cue"], rec.get("word"))
        if key in st.movie_decided:
            continue
        g = groups.setdefault((rec["show"], rec.get("ep")), {"keys": set(), "clicks": 0})
        g["keys"].add(key)
        g["clicks"] += 1
    return [{"show": show, "ep": ep, "words": len(g["keys"]), "clicks": g["clicks"]} for (show, ep), g in groups.items()]


def movie_id(word):
    return f"MV.{slug(word)}"


def new_movie_item(e, day):
    """词卡：先排队（wait），讲过以后（record 的 starts）才变成在学（learning），没有到期日之前 due 是 None。
    阶梯走到最后一档就一直按 120 天复习。episodes 是它出现过的集：建卡的那集，加上后来关联（link）进来的集。"""
    card = e["card"]
    return {"id": e["id"], "kind": "movie", "stage": 0, "due": None, "retired": False, "created": day,
            "card": card, "level": card["level"], "mstate": "wait", "mine": None, "mine_zh": None, "graded": 0,
            "learning_on": None, "episodes": [[e["show"], e.get("ep")]]}


def movie_new_cap(paths):
    """每天新学几个词：config.json 的 movie.new_per_day，默认 MOVIE_NEW_PER_DAY。"""
    section = read_json(paths.config).get("movie") if os.path.exists(paths.config) else None
    value = section.get("new_per_day", MOVIE_NEW_PER_DAY) if isinstance(section, dict) else MOVIE_NEW_PER_DAY
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise TutorError("config.json 的 movie.new_per_day 必须是非负整数（每天新学几个词）")
    return value


def movie_cards(st):
    return [it for it in st.items.values() if it["kind"] == "movie" and not it["retired"]]


def movie_due(st, day):
    """今天到期的词卡和错句卡，过期最久的在前。排队的词卡没有到期日，不在里面。"""
    due = [it for it in st.items.values() if not it["retired"] and it["due"] is not None and it["due"] <= day]
    due.sort(key=lambda it: (-(day - it["due"]).days, it["id"]))
    return due


def movie_order(st):
    """词卡的先后（排队、按集出题都用）：先整理的剧在前；同一部剧按集号；同一集按台词的时间。返回 sorted 的 key。"""
    def order(it):
        origin = it["card"]["origin"]
        return (st.movie_shows.get(origin["show"], len(st.movie_shows)), origin.get("ep") or "",
                origin.get("t") if origin.get("t") is not None else math.inf, it["id"])
    return order


def movie_queue(st):
    """排队的词卡，按要学的先后：先整理的剧在前，同一部剧按集号；同一集里"要会说"的在前，
    再按台词的时间。"""
    order = movie_order(st)
    return sorted((it for it in movie_cards(st) if it["mstate"] == "wait"),
                  key=lambda it: (order(it)[:2], it["level"] != "say", order(it)[2:]))


def movie_status(paths, st, day):
    backup_log(paths, day)
    cards = movie_cards(st)
    count = Counter(it["mstate"] for it in cards)
    return {"due": len(movie_due(st, day)), "wait": count["wait"], "learning": count["learning"],
            "new_today": sum(1 for it in cards if it["learning_on"] == day), "new_cap": movie_new_cap(paths),
            "unsorted": movie_unsorted(paths.home, st), "voice": load_voice(paths),
            "warnings": st.warnings}


def start_movie(item, day):
    """排队 → 在学：档位 0，第二天到期，算进今天的新词。"""
    item["mstate"], item["stage"], item["learning_on"] = "learning", 0, day
    item["due"] = day + timedelta(days=LADDER[0])


def movie_review(item, day, ok, phase=None):
    """词卡记一次作答；返回 True 表示算进了排期（进 st.reviews，日常复习的上限按它数）。
    在学、到期的才算：答对升一档、答错退到一半的档位，走到最后一档就一直按 120 天。
    提前的、同一天重复的、还在排队的只留日志。
    第 N 集全部的批次（phase 是 episode）另有三条：没到期、答错的，档位退一半、第二天到期，同一张卡一天
    只这样降一次；没到期、答对的不动；还在排队的（没讲就直接出了），直接变成在学、第二天到期。"""
    if item["retired"]:
        return False
    if item["mstate"] == "wait":
        if phase == "episode":
            start_movie(item, day)
        return False
    if day >= item["due"]:
        item["stage"] = min(item["stage"] + 1, len(LADDER) - 1) if ok else item["stage"] // 2
        item["due"] = day + timedelta(days=LADDER[item["stage"]])
        item["graded"] += 1
        return True
    if phase == "episode" and not ok and item.get("dropped_on") != day:
        item["stage"] //= 2
        item["due"], item["dropped_on"] = day + timedelta(days=1), day
    return False


def movie_episodes(st):
    """词卡出现过的集：[(剧名, 集号)]，按卡的先后。"""
    out = []
    for it in sorted(movie_cards(st), key=movie_order(st)):
        for show, ep in it["episodes"]:
            if (show, ep) not in out:
                out.append((show, ep))
    return out


def episode_cards(st, where):
    """这一集的词卡：建卡的那一集、或者后来关联进来的集是它；排队的、在学的都算，按卡的先后。"""
    return [it for it in sorted(movie_cards(st), key=movie_order(st)) if list(where) in it["episodes"]]


def movie_card_view(item):
    """讲新词用的一张卡：内容都是整理时从词典、字幕里原样取的。line 是 None 时台词就是 example。"""
    c = item["card"]
    return {"id": item["id"], "word": c["word"], "surface": c.get("surface"), "ipa": c.get("ipa_us"),
            "pos": c.get("pos"), "sense": c["sense"], "example": c["example"], "line": c.get("line"),
            "usage": c.get("usage"), "phrase": c.get("phrase"), "more": c.get("more") or [], "level": item["level"],
            "show": c["origin"]["show"], "ep": c["origin"].get("ep")}


def movie_new(paths, st, day, args):
    """今天还能学的排队词（只读：讲过以后在 record 的 starts 里写上，才算开始学）。--more N 是名额用完以后再学几个。"""
    more = None
    if args:
        if len(args) != 2 or args[0] != "--more" or not args[1].isdigit() or int(args[1]) < 1:
            raise TutorError("用法：python tutor.py movie new [--more N]（N 是正整数：今天的名额用完以后再学几个）")
        more = int(args[1])
    cap = movie_new_cap(paths)
    today = sum(1 for it in movie_cards(st) if it["learning_on"] == day)
    queue = movie_queue(st)
    take = queue[:more if more else max(0, cap - today)]
    if take:
        say = f"这一批 {len(take)} 个：讲完、造句、批改以后，记录文件的 starts 里写上它们的卡号。"
    elif not queue:
        say = "排队里没有词了：先整理看剧点过的词。"
    else:
        say = f"今天的 {cap} 个新词学完了，想再学几个就说\"再来几个\"。"
    return {"words": [movie_card_view(it) for it in take], "new_today": today, "new_cap": cap,
            "wait": len(queue), "say": say}


def movie_blank(item):
    """说卡的挖空：(挖空的台词, 句中形式)。先按点的原样（surface）找，再按词头找（vocab_cloze）；
    都挖不出来返回 None。"""
    card = item["card"]
    for target in (card.get("surface"), card["word"]):
        blank, form = vocab_cloze(card["example"]["en"], target)
        if blank:
            return blank, form
    return None


def movie_mode(item):
    """这一张今天怎么考：要会说的词在学时听卡、说卡轮流（第一次考听），说卡挖不出空就考听。"""
    if item["kind"] == "mistake":
        return "mistake"
    if item["mstate"] == "learning" and item["level"] == "say" and item["graded"] % 2 and movie_blank(item):
        return "say"
    return "listen"


def render_movie(item, mode):
    """一道题。听卡念"词加一句英文"（台词或词典例句），答整句的中文大意、只按这个词计分：
    context 是上一句台词的中文（只有念台词的卡有），reference 是念的那句的中文（ref_src 说它来自字幕还是词典）。
    说卡给"中文意思 ｜ 挖空的句子（中文）"。line、phrase 给反馈用：念词典例句时还要把点的台词和固定搭配写出来。"""
    if item["kind"] == "mistake":
        return render_mistake(item)
    c = item["card"]
    dict_example = c["example"].get("src") == "cambridge"
    out = {"id": item["id"], "kind": "movie", "mode": mode, "word": c["word"], "ipa": c.get("ipa_us"),
           "pos": c.get("pos"), "sense": c["sense"], "example": c["example"], "line": c.get("line"),
           "phrase": c.get("phrase"), "level": item["level"]}
    if mode == "say":
        blank, form = movie_blank(item)
        zh = c["example"].get("zh")
        out.update(prompt=f"{c['sense']['zh']} ｜ {blank}" + (f"（{zh}）" if zh else ""), answer=form,
                   accept=_dedup([form, c.get("surface"), c["word"] if " " not in c["word"] else None]),
                   sentence=c["example"]["en"])
    else:
        en = c["example"]["en"]
        out.update(audio=f"{c['word']}. {en}", prompt=f"{c['word']} ｜ {en}", answer=c["sense"]["zh"],
                   accept=c["accept_zh"], context=None if dict_example else c.get("prev_zh"),
                   reference=c["example"].get("zh"), ref_src="cambridge" if dict_example else "line")
    return out


def issue_movie_batch(paths, st, now, phase="review", busy=False, ep=None, more=0):
    """发一组题，最多 10 题。今天发过、还没记录的那一组原样重发。
    review：到期的复习，每天最多 MOVIE_DAILY_CAP 题；more（movie review --more N）是用户明确要求今天多复习 N 张，
    见 grant_more。episode（第 N 集全部，ep 是 [剧名, 集号]）：这一集的词卡
    全部出一遍，不管到没到期、有没有讲过，今天这一集已经出过的不再出，不受每天的上限限制。"""
    day = study_day(now)
    if phase == "review":
        st = grant_more(paths, st, now, busy, more)
    voice = load_voice(paths)
    today = [(b, info) for b, info in st.issued.items() if info["day"] == day]
    for batch, info in today:
        if info["phase"] == phase and info.get("ep") == ep and batch not in st.recorded_ids:
            return {"batch": batch, "phase": phase, "resent": True, "voice": voice,
                    "items": [render_movie(st.items[i], info["modes"][i]) for i in info["ids"] if i in st.items],
                    "say": "这一组之前已经发过、还没记录：请按这一组作答。"}
    if phase == "episode":
        done = {i for _, info in today if info["phase"] == "episode" and info.get("ep") == ep for i in info["ids"]}
        take = [it for it in episode_cards(st, ep) if it["id"] not in done][:BATCH_SIZE]
        prefix, empty = "mve", "这一集的词今天都出过了。"
    else:
        left = cap_left(st, day, busy)
        used = {st.items[i].get("movie") or i for _, info in today for i in info["ids"] if i in st.items}
        take = []
        for it in movie_due(st, day):
            key = it.get("movie") or it["id"]          # 同一个词的词卡和它的错句卡，同一天只出一张
            if len(take) >= min(BATCH_SIZE, left) or key in used:
                continue
            used.add(key)
            take.append(it)
        prefix, empty = "mv", "今天的复习做完了。"
    if not take:
        return {"batch": None, "phase": phase, "items": [], "voice": voice, "say": empty}
    k = 1
    while f"{prefix}-{day:%Y%m%d}-{k}" in st.used_ids:
        k += 1
    batch = f"{prefix}-{day:%Y%m%d}-{k}"
    modes = {it["id"]: movie_mode(it) for it in take}
    event = {"type": "issued", "batch": batch, "ids": [it["id"] for it in take], "busy": busy,
             "phase": phase, "modes": modes}
    if ep:
        event["ep"] = ep
    append_events(paths, [stamp(now, event)])
    return {"batch": batch, "phase": phase, "voice": voice,
            "items": [render_movie(it, modes[it["id"]]) for it in take],
            "say": f"这一组 {len(take)} 题，请一次答完。"}


def movie_show(paths, st, batch):
    info = st.issued.get(batch)
    if not info:
        raise TutorError(f"找不到这一组：{batch}")
    return {"batch": batch, "phase": info["phase"], "voice": load_voice(paths),
            "items": [render_movie(st.items[i], info["modes"][i]) for i in info["ids"] if i in st.items]}


def movie_episode(paths, st, now, args, busy):
    """第 N 集全部。不带 --drill：这一集还在排队的词（全部讲，不受每天的上限限制）和在学的张数；
    带 --drill：发一组这一集的题（见 issue_movie_batch 的 episode）。"""
    drill = "--drill" in args
    rest = [a for a in args if a != "--drill"]
    if len(rest) != 1:
        raise TutorError("用法：python tutor.py movie episode <集> [--drill]（集可以写 S01E01、E01 或 1）")
    where = resolve_episode(rest[0], movie_episodes(st), st.movie_recent)
    if drill:
        return issue_movie_batch(paths, st, now, "episode", busy, ep=list(where))
    cards = episode_cards(st, where)
    wait = [it for it in cards if it["mstate"] == "wait"]
    name = where[1] or where[0]
    drill = f"运行 python tutor.py movie episode {rest[0]} --drill，把这一集的 {len(cards)} 个词全部出一遍。"
    say = (f"{name} 排队的 {len(wait)} 个先全部讲完（一次 5 个，记录时写进 starts），再{drill}" if wait
           else f"{name} 没有排队的词。{drill}")
    return {"show": where[0], "ep": where[1], "wait": [movie_card_view(it) for it in wait],
            "learning": len(cards) - len(wait), "say": say}


def movie_seen(st):
    """给 tools/movie.py 用（只读）：处理过的键和它们最后的决定、最近整理过的那一集、全部词卡。"""
    return {"keys": {k: {"decision": v["decision"], "card": v["card"]} for k, v in st.movie_decided.items()},
            "recent": list(st.movie_recent) if st.movie_recent else None,
            "cards": [{"id": it["id"], "word": it["card"]["word"], "surface": it["card"].get("surface"),
                       "zh": it["card"]["sense"]["zh"], "src": it["card"]["sense"]["src"],
                       "example": it["card"]["example"]["en"], "origin": it["card"]["origin"],
                       "episodes": it["episodes"], "state": it["mstate"]} for it in movie_cards(st)]}


def _movie_card_errors(card, where):
    """词卡内容的校验（tools/movie.py build 写的）：返回问题列表。"""
    if not isinstance(card, dict):
        return [f"{where} 必须是对象"]
    errors = []
    extra = sorted(set(card) - MOVIE_CARD_KEYS)
    if extra:
        errors.append(f"{where} 有不认识的字段 {extra}")
    word = _need_str(card, "word", where, errors)
    if word and not slug(word):
        errors.append(f"{where}.word 生成不了卡号：{word}")
    for key in ("surface", "pos"):
        if card.get(key) is not None and not isinstance(card[key], str):
            errors.append(f"{where}.{key} 必须是字符串或 null")
    if card.get("level") not in LEVELS:
        errors.append(f"{where}.level 只能是 say 或 know")
    sense = card.get("sense")
    if not isinstance(sense, dict) or not isinstance(sense.get("zh"), str) or not sense["zh"].strip():
        errors.append(f"{where}.sense.zh 必填（这句里的意思，中文）")
    elif set(sense) - MOVIE_SENSE_KEYS:
        errors.append(f"{where}.sense 有不认识的字段 {sorted(set(sense) - MOVIE_SENSE_KEYS)}")
    elif sense.get("src") not in MOVIE_SRC:
        errors.append(f"{where}.sense.src 只能是 cambridge、ecdict 或 model")
    ex = card.get("example")
    if not isinstance(ex, dict) or not isinstance(ex.get("en"), str) or not ex["en"].strip():
        errors.append(f"{where}.example.en 必填（念的句子：台词或词典例句）")
        ex = {}
    elif ex.get("zh") is not None and not isinstance(ex["zh"], str):
        errors.append(f"{where}.example.zh 必须是字符串或 null")
    elif ex.get("src") not in MOVIE_EXAMPLE_SRC:
        errors.append(f"{where}.example.src 只能是 line（台词）或 cambridge（词典例句）")
    # 一张卡只考一个意思，考的意思和念的句子对得上。念词典例句时，点的台词放 line、这句里的用法放 usage；
    # 念台词时考的就是这句里的意思，没有 line、usage，可以有 prev_zh（上一句的中文，听卡的上文）
    dict_example = ex.get("src") == "cambridge"
    line = card.get("line")
    if line is not None and (not isinstance(line, dict) or not isinstance(line.get("en"), str) or not line["en"].strip()
                             or not (line.get("zh") is None or isinstance(line["zh"], str))):
        errors.append(f"{where}.line 必须是 {{en: 台词, zh: 中文字幕或 null}}")
    if dict_example and line is None:
        errors.append(f"{where}：念词典例句的卡要有 line（点的那句台词）")
    if not dict_example and line is not None:
        errors.append(f"{where}：念台词的卡不写 line（台词就是 example）")
    prev = card.get("prev_zh")
    if prev is not None and (not isinstance(prev, str) or dict_example):
        errors.append(f"{where}.prev_zh 是上一句台词的中文，只有念台词的卡才有")
    usage = card.get("usage")
    if usage is not None:
        if not dict_example:
            errors.append(f"{where}.usage（这句里的用法）只在念词典例句时写：念台词时考的就是这句里的意思")
        elif (not isinstance(usage, dict) or not isinstance(usage.get("zh"), str) or not usage["zh"].strip()
              or set(usage) - MOVIE_SENSE_KEYS or usage.get("src") not in MOVIE_SRC):
            errors.append(f"{where}.usage 的写法同 sense")
    phrase = card.get("phrase")
    if phrase is not None and (not isinstance(phrase, dict) or set(phrase) - MOVIE_PHRASE_KEYS
                               or not all(isinstance(phrase.get(k), str) and phrase[k].strip() for k in ("hw", "zh"))):
        errors.append(f"{where}.phrase 要有 hw（词典里的写法）和 zh，只能带 {', '.join(sorted(MOVIE_PHRASE_KEYS))}")
    more = card.get("more")
    if more is not None and (not isinstance(more, list) or len(more) > MOVIE_MORE_MAX or not all(
            isinstance(m, dict) and isinstance(m.get("hw"), str) and isinstance(m.get("zh"), str) for m in more)):
        errors.append(f"{where}.more 最多 {MOVIE_MORE_MAX} 个 {{hw, zh, …}}")
    if not _str_list(card.get("accept_zh")):
        errors.append(f"{where}.accept_zh 必须是非空字符串列表（判听卡用的中文）")
    ipa = card.get("ipa_us")
    if ipa is not None and (not isinstance(ipa, str) or not ipa.strip() or "/" in ipa):
        errors.append(f"{where}.ipa_us 必须是非空字符串，不带斜杠")
    origin = card.get("origin")
    if not isinstance(origin, dict) or not isinstance(origin.get("show"), str) \
            or not (origin.get("ep") is None or isinstance(origin["ep"], str)) \
            or not (origin.get("t") is None or (isinstance(origin["t"], (int, float)) and not isinstance(origin["t"], bool))):
        errors.append(f"{where}.origin 必须是 {{show: 剧名, ep: 集号或 null, t: 台词的开始秒数或 null}}")
    return errors


def _movie_edit_errors(edit, st, where):
    """改卡的一条：{"id": 词卡号, "card": {要换的字段}}。能换的见 MOVIE_EDIT_KEYS，不能是空的；sense 和 accept_zh
    要一起换。换完以后整张卡照样要过 _movie_card_errors。"""
    if not isinstance(edit, dict) or set(edit) != {"id", "card"}:
        return [f"{where} 必须是 {{id, card}}"]
    item = st.items.get(edit["id"]) if isinstance(edit["id"], str) else None
    if not item or item["kind"] != "movie" or item["retired"]:
        return [f"{where}.id 不是词卡：{edit['id']}"]
    card = edit["card"]
    if (not isinstance(card, dict) or not card or set(card) - MOVIE_EDIT_KEYS
            or ("sense" in card) != ("accept_zh" in card)):
        return [f"{where}.card 不能是空的，只能换 {', '.join(sorted(MOVIE_EDIT_KEYS))}；sense 和 accept_zh 要一起换"]
    full = {**item["card"], **card}
    return _movie_card_errors(full, f"{where}.card")


def cmd_add_movie(paths, st, now, args):
    """导入整理的结果（tools/movie.py build 写的 inbox/movie-add-*.json）。每条决定写一条 mdecide；要学的另写一条 new
    （kind movie），卡号 MV.<词头>，被占用了就加 .2、.3。同一个键后来又有决定，以后来的为准；已经要学（learn、link）的
    条目不能再改。edits 是改卡：每条写一条 medit，换掉卡上的义项、可接受的中文（还可以换词头、词性、音标、台词），
    排期不动。校验不过整批拒绝，什么都不写。"""
    if len(args) != 1:
        raise TutorError("用法：python tutor.py add-movie inbox/movie-add-....json")
    path = paths.resolve(args[0])
    data = read_json(path)
    if not isinstance(data, dict):
        raise TutorError("整理结果文件必须是 JSON 对象")
    batch = data.get("batch") or os.path.splitext(os.path.basename(path))[0]
    if not isinstance(batch, str) or not BATCH_RE.match(batch):
        raise TutorError("batch id 只能含字母、数字和 . _ : -，最长 80")
    if batch in st.undone:
        raise TutorError(f"批次 {batch} 已撤销：重新运行 python tools/movie.py build 生成一个新文件再导入")
    if batch in st.recorded_ids:
        return {"batch": batch, "skipped": True, "say": "这个文件已经导入过了。"}
    errors = []
    if set(data) - MOVIE_ADD_KEYS:
        errors.append(f"有不认识的字段 {sorted(set(data) - MOVIE_ADD_KEYS)}")
    show, ep = data.get("show"), data.get("ep")
    edits = data.get("edits") or []
    if not isinstance(edits, list):
        errors.append("edits 必须是列表")
        edits = []
    for i, edit in enumerate(edits):
        errors += _movie_edit_errors(edit, st, f"edits[{i}]")
    items = data.get("items") or []
    if not isinstance(items, list) or not (items or edits):
        errors.append("items 必须是非空列表（只改卡时写 edits）")
        items = []
    if items and (not isinstance(show, str) or not show.strip()):
        errors.append("show 必填（剧名）")
    if ep is not None and not isinstance(ep, str):
        errors.append("ep 必须是字符串或 null")
    refs, keys = {}, set()
    for i, it in enumerate(items):
        where = f"items[{i}]"
        if not isinstance(it, dict):
            errors.append(f"{where} 必须是对象")
            continue
        if set(it) - MOVIE_ITEM_KEYS:
            errors.append(f"{where} 有不认识的字段 {sorted(set(it) - MOVIE_ITEM_KEYS)}")
        key = it.get("key")
        if not isinstance(key, str) or not key:
            errors.append(f"{where}.key 必填")
        elif key in keys:
            errors.append(f"{where}.key 重复：{key}")
        keys.add(key)
        if not isinstance(it.get("clicks"), list) or not all(isinstance(c, str) for c in it["clicks"]):
            errors.append(f"{where}.clicks 必须是点词 id 的列表")
        for k in ("word", "reason"):
            if it.get(k) is not None and not isinstance(it[k], str):
                errors.append(f"{where}.{k} 必须是字符串或 null")
        decision = it.get("decision")
        if decision not in MOVIE_DECISIONS:
            errors.append(f"{where}.decision 只能是 learn、link、skip、junk")
            continue
        prior = st.movie_decided.get(key) if isinstance(key, str) else None
        if prior and prior["decision"] in ("learn", "link"):
            errors.append(f"{where}：这一条已经要学了（{prior['card']}），不能再改；要改那张卡的意思用改卡")
        has = {k for k in ("card", "ref", "link", "link_ref") if it.get(k) is not None}
        if decision == "learn":
            if "card" not in has or has & {"link", "link_ref"}:
                errors.append(f"{where}：要学的条目要有 card，不能带 link")
            else:
                errors += _movie_card_errors(it["card"], f"{where}.card")
            ref = it.get("ref")
            if ref is not None:
                if not isinstance(ref, int) or isinstance(ref, bool) or ref in refs:
                    errors.append(f"{where}.ref 必须是不重复的整数")
                else:
                    refs[ref] = i
        elif decision == "link":
            if has == {"link"}:
                target = st.items.get(it["link"]) if isinstance(it["link"], str) else None
                if not target or target["kind"] != "movie" or target["retired"]:
                    errors.append(f"{where}.link 不是词卡：{it['link']}")
            elif has != {"link_ref"}:
                errors.append(f"{where}：关联的条目写 link（已有的卡号）或 link_ref（这个文件里要学的那一条的 ref），二选一")
        elif has:
            errors.append(f"{where}：{decision} 的条目不能带 card 或 link")
        if decision == "junk" and not (it.get("reason") or "").strip():
            errors.append(f"{where}.reason 必填（为什么筛掉）")
    for i, it in enumerate(items):
        if isinstance(it, dict) and it.get("decision") == "link" and it.get("link_ref") is not None \
                and it["link_ref"] not in refs:
            errors.append(f"items[{i}].link_ref 对不上这个文件里要学的条目：{it['link_ref']}")
    if errors:
        raise TutorError("整理结果文件校验失败：\n- " + "\n- ".join(errors))

    taken, ids = set(st.items), {}
    for i, it in enumerate(items):
        if it["decision"] == "learn":
            base = movie_id(it["card"]["word"])
            cid, k = base, 1
            while cid in taken:
                k += 1
                cid = f"{base}.{k}"
            taken.add(cid)
            ids[i] = cid
    events = [stamp(now, {"type": "new", "batch": batch, "id": ids[i], "kind": "movie",
                          "show": show, "ep": ep, "card": items[i]["card"]}) for i in sorted(ids)]
    for i, it in enumerate(items):
        card = ids.get(i) or it.get("link")
        if it.get("link_ref") is not None:
            card = ids[refs[it["link_ref"]]]
        events.append(stamp(now, {"type": "mdecide", "batch": batch, "show": show, "ep": ep, "key": it["key"],
                                  "clicks": it["clicks"], "word": it.get("word"), "decision": it["decision"],
                                  "reason": it.get("reason"), "card": card}))
    events += [stamp(now, {"type": "medit", "batch": batch, "id": e["id"], "card": e["card"]}) for e in edits]
    append_events(paths, events)
    count = Counter(it["decision"] for it in items)
    say = (f"要学 {count['learn']} 个（进了排队），关联到已有的卡 {count['link']} 个，不学 {count['skip']} 个，"
           f"筛掉 {count['junk']} 个。" if items else "")
    if edits:
        say += f"改了 {len(edits)} 张卡，排期没动。"
    return {"batch": batch, "skipped": False, "learn": count["learn"], "link": count["link"], "skip": count["skip"],
            "junk": count["junk"], "edit": len(edits), "cards": [ids[i] for i in sorted(ids)], "say": say}


def cmd_movie(paths, st, now, args, busy):
    day = study_day(now)
    if not args:
        return movie_status(paths, st, day)
    sub, rest = args[0], args[1:]
    if sub == "seen" and not rest:
        return movie_seen(st)
    if sub == "new":
        return movie_new(paths, st, day, rest)
    if sub == "review":
        more = parse_more(rest, "用法：python tutor.py movie review [--busy] [--more N]"
                                "（N 是 1 到 200：用户明确要求今天多复习几张时才用）")
        return issue_movie_batch(paths, st, now, "review", busy, more=more)
    if sub == "show" and len(rest) == 1:
        return movie_show(paths, st, rest[0])
    if sub == "episode":
        return movie_episode(paths, st, now, rest, busy)
    raise TutorError("用法：python tutor.py movie [new [--more N] | review [--more N] | show <batch> | seen"
                     " | episode <集> [--drill]]",
                     allowed={"new", "review", "show", "seen", "episode"})


# ---------- 入口 ----------

def run(argv, home=None, now=None):
    home = home or os.environ.get("TUTOR_HOME") or os.path.dirname(os.path.abspath(__file__))
    if now is None:
        env_now = os.environ.get("TUTOR_NOW")
        now = datetime.fromisoformat(env_now) if env_now else datetime.now()
    if not argv or argv[0] in ("-h", "--help", "help"):
        return {"usage": __doc__.strip()}
    cmd, args = argv[0], argv[1:]
    busy = "--busy" in args
    args = [a for a in args if a != "--busy"]
    paths = Paths(home)
    st = load_state(home)
    if cmd == "movie":
        return cmd_movie(paths, st, now, args, busy)
    if cmd == "add-movie":
        return cmd_add_movie(paths, st, now, args)
    if cmd == "record":
        return cmd_record(paths, st, now, args, busy)
    if cmd == "undo":
        return cmd_undo(paths, st, now, args)
    raise TutorError(f"未知命令 {cmd}", allowed={"movie", "add-movie", "record", "undo"})


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    argv = sys.argv[1:]
    try:
        out, code = run(argv), 0
    except TutorError as e:
        out = {"error": str(e),
               "hint": "这是校验错误：按提示改正参数或记录文件后重试一次；还报错就把 error 原样告诉用户并停下。"
                       "不要修改 tutor.py，也不要直接写 state/。"}
        if e.allowed:
            out["allowed"] = sorted(e.allowed)
        code = 1
    except Exception as e:  # 脚本自身的 bug
        out = {"error": f"tutor.py 内部错误：{type(e).__name__}: {e}",
               "hint": "原样贴给用户并停下；学习时不要改 tutor.py。"}
        code = 1
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    sys.exit(code)


if __name__ == "__main__":
    main()
