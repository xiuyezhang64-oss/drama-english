"""小工具：NGSL 词表、虚词表、按词尾猜原形。只用标准库。"""
import csv

MAIN_LIST = "ngsl-1.2.csv"
SPOKEN_LIST = "ngsl-spoken-1.2.csv"

# 虚词（冠词、代词、限定词、介词和小品词、连词、助动词和情态动词、疑问词）、数词、感叹词，以及口语语料的转写标记。
FUNCTION_WORDS = frozenset("""
a an the this that these those some any all each every either neither both no none much many more most
less least few other another such several
i me my mine myself you your yours yourself yourselves he him his himself she her hers herself it its itself
we us our ours ourselves they them their theirs themselves
someone somebody something anyone anybody anything everyone everybody everything nobody nothing
who whom whose which what whatever whoever whichever where when why how there here then
of to in on at for with from by about as into onto upon over under through after before between among
against during without within across along around behind beyond below above near off out up down since
until till toward towards per via
and but or so if because than while whether although though unless nor
be am is are was were been being do does did have has had will would shall should can could may might
must ought not
yes yeah yep oh okay ok um uh er erm mm mhm hmm ah eh hey hi hello bye wow
pause unclear laughter
one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen
eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion
first third
""".split())


def read_list(path):
    """词表 CSV：第一行是表头；有 Lemma 列就用它，否则用第一列；小写、去重。
    有排名列（列名是 rank 或以 " rank" 结尾，比如主表的 SFI Rank）就按它排，不信文件顺序（口语表的文件顺序是乱的）；
    排名不是数字的行放到最后、不丢（口语表有一行 TRUE,#N/A：Excel 把 true 变成了布尔值）。没有排名列按文件顺序。"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return []
    header = [h.strip().lower() for h in rows[0]]
    col = header.index("lemma") if "lemma" in header else 0
    body = rows[1:]
    rk = next((i for i, h in enumerate(header) if h == "rank" or h.endswith(" rank")), None)
    if rk is not None:
        ranked = [r for r in body if len(r) > rk and r[rk].strip().isdigit()]
        body = sorted(ranked, key=lambda r: int(r[rk])) + [r for r in body if r not in ranked]
    out, seen = [], set()
    for row in body:
        word = row[col].strip().lower() if len(row) > col else ""
        if word and word not in seen:
            seen.add(word)
            out.append(word)
    return out


def base_forms(word):
    """变形词可能的原形（只管规则变化），按可能性排：talked → talk、stopped → stop、carried → carry、making → make、
    pigeons → pigeon、watches → watch、goes → go、bigger → big、Tom's → tom。只是候选，会混进 talke 这种不存在的词。"""
    w = (word or "").lower().strip()
    out = []

    def add(x):
        if len(x) >= 2 and x != w and x not in out:
            out.append(x)

    if w.endswith("'s"):
        add(w[:-2])
    if w.endswith(("ies", "ied")):
        add(w[:-3] + "y")
    if w.endswith("es"):
        add(w[:-1])
        add(w[:-2])
    elif w.endswith("s") and not w.endswith("ss"):
        add(w[:-1])
    for suffix in ("ed", "ing", "er", "est"):
        if w.endswith(suffix) and len(w) > len(suffix) + 1:
            stem = w[:-len(suffix)]
            add(stem)
            add(stem + "e")
            if len(stem) > 2 and stem[-1] == stem[-2]:
                add(stem[:-1])
    return out
