"""词头的美式音标：只查本地的剑桥词典（tools/dict_ipa.py），查不到就不写。"""
import re

FUNCTION_WORDS = {"a", "an", "the", "to", "of", "for", "and", "in", "on", "at"}
MAX_COMBINATIONS = 4


def candidates(word):
    """先查原词，查不到再试美式拼写。"""
    w = word.lower().strip()
    out = [w, w.strip(".,!?'\"")]
    if len(w) > 3 and w.endswith("re"):
        out.append(w[:-2] + "er")           # theatre → theater
    if "our" in w:
        out.append(w.replace("our", "or"))   # colour → color
    if w.endswith("ise"):
        out.append(w[:-3] + "ize")           # realise → realize
    return out


def lookup(word, cambridge):
    """一个词的美式读法（各词性合在一起，去重、保持顺序）；查不到是 []。"""
    for w in dict.fromkeys(candidates(word)):
        entry = cambridge.lookup(w) if w else {}
        if entry:
            return list(dict.fromkeys(r for readings in entry.values() for r in readings))
    return []


def transcribe(text, cambridge):
    """读法列表。短语先查整个词组；查不到再逐词拼：功能词取第一种读法，实词有几种读法就列出各种组合
    （最多 MAX_COMBINATIONS 种）。有一个词查不到就是 []。"""
    parts = [p for p in re.split(r"[\s-]+", text.strip()) if p]
    if not parts:
        return []
    if len(parts) == 1:
        return lookup(parts[0], cambridge)
    entry = cambridge.lookup(" ".join(text.split()))
    if entry:
        return list(dict.fromkeys(r for readings in entry.values() for r in readings))
    combos = [""]
    for p in parts:
        found = lookup(p, cambridge)
        if not found:
            return []
        if p.lower().strip(".,!?'\"") in FUNCTION_WORDS:
            found = found[:1]
        combos = [f"{c} {f}".strip() for c in combos for f in found][:MAX_COMBINATIONS]
    return combos
