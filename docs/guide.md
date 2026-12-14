# 学习流程

看剧时在 LLPlayer 里点过的词（采集程序记在 `movie/clicks.jsonl`），在这里整理成词卡，排队，每天讲几个新的（默认 5 个，`config.json` 的 `movie.new_per_day`），再按 1、3、7、14、30、60、120 天复习：答对升一档，答错退到一半的档位。顺序是先复习到期的，再整理，再学新词。

## 1. 开场

运行 `python tutor.py movie`，用一句话报：到期几张（`due`）、排队几个（`wait`）、今天学了几个新词（`new_today`，上限 `new_cap`）、哪几集有没整理的点词（`unsorted`，每集几个词）、语音开着还是关着。用户说"只整理"或"只复习"，就只做那一样。

## 2. 先复习到期的

1. 运行 `python tutor.py movie review`，忙碌模式加 `--busy`。`items` 是空的就跳到第 3 节。
2. 出题：
   - `mode: listen`：语音开着时写编号和"（听）"；`context` 不是空的，后面接"上一句：「<context>」"，比如 `3.（听）上一句：「你先进来吧」`。整组列完运行 `python tools/say_cards.py <batch>`（念"词加一句英文"：台词或词典例句；用户说"再放 3"就在后面加题号 3；嫌快嫌慢就改 `config.json` 的 `listen_rate`，-20 是慢 20%）。**词和念的句子都不写进回复。** 语音关着或 say_cards 返回 `ok: false`，就把 `prompt` 写成题面（`context` 照样写在前面）。
   - `mode: say`：题面写 `prompt`（中文意思 ｜ 挖空的句子（中文）），答法：写出空里的词。
   - `mode: mistake`：题面写 `prompt`（中文，可能带挖空句），答法：写出英文。

   最后说："听的题写整句的中文大意，计分只看句子前面先念的那个词译对没有，句子别处译得不对只指出、不扣分；说的题写出空里的词。一次答完，用编号对应；不会的写 ? 就行。"然后停下。
3. 判分：
   - listen 题只按那个词判：作答里出现了 `accept` 里的任何一个中文，算 1；对不上，就看他整句里对应这个词的那一部分，意思对（近义的说法也行）算 1；拿不准按对处理并注明"不确定"。只写了词的意思、没写整句，照样按词判，提醒一句下次写整句。
   - 句子别处译得不对：反馈里指出一行，不影响分数。
   - say 题：先对 `accept`（句中形式、点的原样、原形），写对了词、只是词形不对算 1，近义词放进句子里意思、搭配、语法都对也算 1。拼错算 0。
   - mistake 题按意思和语法判，不要求和 `answer` 一字不差。
4. 反馈：每题先写对错，答对只打 ✓，不空夸；另外：
   - 每题写出单词、`ipa`（只用输出里的）、词性（`pos` 写成中文：名词、动词、形容词、副词、短语动词……）和考的意思（`sense.zh`）。
   - listen 题给整句参考 `reference`：`ref_src` 是 `line` 的标"字幕中文，按时间对上的，可能多半句或少半句，仅供参考"，它和英文对不上时直说、按英文判；是 `cambridge` 的标"词典"。`reference` 是 null 就不给。
   - `line` 不是空的（念的是词典例句）：再写一行"台词：<line.en>（<line.zh>）"；`phrase` 不是空的，接着写"固定搭配 <phrase.hw>：<phrase.zh>（台词写的是 <phrase.as>）"。
   - 答错的给答案和判据。
5. 反馈发出去以后，运行 `python tutor.py record <batch> <id>=1 <id>=0 ...`（listen 题只记那个词的 1 或 0）。`next` 有题就回到第 2 步，没有就进第 3 节。

**用户要求再复习几张**：每天的上限是管模型自己出题的，不是管用户的。今天的复习做完以后，用户明确说"再来 20 张"这类话时，运行一次 `python tutor.py movie review --more N`（N 用他说的数，没说就问），照第 2 步接着出题；之后 record 的 `next` 会接着发，直到这 N 张做完。只在用户自己要求时用，不要主动加，也不要每一组都再运行一次。这和第 4 节的"再来几个"（`movie new --more`）不是一回事：那是多学新词。

## 3. 整理看剧点过的词

`unsorted` 不是空的时问一句"S01E02 有 14 个词没整理，现在整理吗？"。用户说"整理""整理第 2 集"也进这一节。

1. 先说一句"正在拉第 N 集的词"，再运行 `python tools/movie.py pull`（指定集就 `pull 2` 或 `pull S01E02`）。返回 `ok: false` 就把 `msg` 说一句；`items` 是 0 就说一句 `say`；`warn` 里有内容就原样说一句（"中文轨可能没对齐"那一条只是提醒：照常整理，表里的中文字幕抽查几句对不对）。
2. 用 Read 读输出里的 `file`（整理文件）；超过 2000 行时用 offset 分段读完，不要只读开头。每一条（`items[]`）有：
   - 点的词 `word`，点了几次 `count`；
   - 这一条字幕 `cue` 和整句 `sentence`：`en` 去掉了声音说明、说话人和 ♪（点的词正好在声音说明或说话人标签里时，那一段留着），`cue.raw` 是原样；`zh` 是人工中文字幕，按时间对的（画面上的人名条、字幕组信息不算）；`cue.notes` 是字幕组的译注；`cue.unclear` 不是空的，说明这一条有规则处理不了的标注（方括号没闭合这类），看 `cue.raw` 判断，不猜；还有上一句 `prev`（`prev.ctx_zh` 是听卡用的上文，去掉了和这一句共用的中文字幕）、下一句 `next`；`match` 是 `unmatched` 时没对上导出的字幕，只有 `cue.en`、`cue.raw`；
   - 词条 `entries[]`：词头、音标、编了号（`n`）的全部义项（词条里的短语块义项带 `phrase`：短语的标题，比如 enter/get into the zib；点的是横线连着的几个词，比如 nutrients-some，是按横线拆开查的，词条带 `part`：是哪一段；挑这句里点的那一段的义项）、最常见的意思 `common`（`n` 是哪一条；`example` 是能拿来听写的词典例句，null 是没有合适的）、SUBTLEX-US 词频 `subtlex`；
   - 标记 `flags`：`upper` 全大写、`in_brackets` 在声音说明里、`speaker` 是说话人、`cap_mid` 句中大写、`function_word` 虚词、`ngsl` NGSL 排名、`spoken` 在口语表里、`movie_cards` 已有的同一个原形的卡、`same_as` 这一集里同一个原形的其他条目。
   **没有剑桥词典时**（`warn` 里会说）：词条只来自 ECDICT，`common` 没有例句，也没有等级和音标，查短语多半查不到。这时一律背这句里的意思、念台词；ECDICT 的义项对不上这句，或者是短语，就写 `gloss`。音标不凭记忆补。
3. **筛**：下面两类决定写 `junk`、写原因，表里不列，只报数量：
   - 人名、地名、品牌名（线索：`cap_mid`；`subtlex.lower_pct` 很低）；
   - 点错的：语气词（uh、um、oh 这类）、说话人标签（`speaker`）、`word` 是空的；

   虚词（`function_word`）和声音说明里的词（`in_brackets`）不算点错，照普通词判、列进表里；声音说明里的，表里写一句"点的是声音说明"。

   已经有同一个意思的卡（`movie_cards`）不算筛掉：决定写 `link`，写那张卡的卡号。这一集里同一个原形点了两处（`same_as`）、意思也一样：前一条要学，后一条写 `link` 加前一条的序号。
4. **判**，剩下的每一条：
   - **这句里的意思**：看 `sentence` 和它的 `zh`，从 `entries` 的义项里挑一条有中文的。义项的中文只是笼统对得上、看不出这句里的意思（announces himself 在这句里是"进门前先出声"，义项只有"宣布"），也算挑不到。挑不到，或者这个词在这句里属于一个短语动词、短语（kind of、figure out、come on），就运行 `python tools/movie.py lookup "<短语或词>"`，从它的文件里挑（决定里写 `lookup` 和 `sense`，词头不一样时写 `headword`）。还是没有，才自己写解释（`gloss`），卡上会标"模型解释"。
   - **最常见的意思**：这句里的意思所在的那个词条的 `common`。这句里是短语动词（剑桥词性 phrasal verb）时，学的单位就是短语动词，用它的 lookup 文件里的 `common`；单词本身的最常见意思在表里写一下当参考，不按它判。词条里的短语、习语（enter/get into the zib）不算这一类，照旧按单词的 `common`。
   - **这句用到的固定搭配**：这句用到了词典里的短语（义项带 `phrase`，或者 lookup 的词头是短语），记下它的标准写法、中文和台词里的写法。词典里没有的不算（讲解时可以说，不进表、不进卡）。
   - **常不常用**：只看 `subtlex`（`zipf` 4 以上算常见、3 以下算少见；`cd_pct` 是在百分之几的美国影视剧里出现过）、`flags.ngsl`（NGSL 排名，越小越常用）和义项的 `level`（CEFR 等级）。
   - **建议**：学不学；要学的，要会说（say）还是认得就行（know）；背哪个意思、念哪句按下表。总标准：对用户自己说的学习目标有没有用；他没说过，就按日常口语用不用得上。优先建议 `zipf` 高、等级低、生活里用得上的；词频低（Zipf 3 以下）、等级高（C1、C2）的冷僻词、俚语、习语，先建议不学或认得就行，写明为什么。不猜用户认不认得：拿不准的，表里问一句"认得吗？"，他答了再定。

     | 情况 | 背哪个意思 | 念哪句 | 决定文件 |
     |---|---|---|---|
     | 最常见的意思就是这句里的意思 | 它 | 台词 | `sense` 写它 |
     | 不一样，他认得最常见的意思 | 这句里的是常用意思就背它；习语、冷门用法不学，只展示 | 台词 | 背：`sense` 写这句里的；不学：`skip`，`reason` 写原因 |
     | 不一样，不知道他认不认得 | 表里问"'<最常见的意思>'认得吗？"：认得按上一行；不认得背最常见的，这句里的用法只展示 | 不认得时念词典例句 | `sense` 写 `common.n`，`"example": "dict"`，`usage` 写这句里的意思 |
     | 最常见的意思没有合适的例句（`common.example` 是 null），或者只有 ECDICT | 这句里的意思 | 台词 | `sense` 写这句里的；表里写"词典里没有合适的例句，先学这句的" |
5. 给用户一张表，每条一行，要学的排前面，要学的里"要会说"的排前面：

   | # | 词 | 这句（中文字幕） | 最常见的意思 | 这句里的用法 | 词频、等级 | 建议 |
   |---|---|---|---|---|---|---|
   | 1 | zorped → zorp /zɔːrp/ 动词 | We totally zorped it.（我们彻底搞砸了） | 搞砸（剑桥 B1） | 同左 | Zipf 4.2 · B1 | 学，要会说 |
   | 2 | blorp /blɔːrp/ 名词 | Blorp it out, man.（撑住啊） | 小麻烦（剑桥 B2） | 固定搭配 zorp/blorp it out：硬撑下去。台词写的是 Blorp it out | Zipf 3.9 · B2 | "小麻烦"认得吗？认得就学这句的；不认得学"小麻烦"，搭配认得就行 |

   - "词"写点的原样，和词头不一样时加"→ 词头"；后面跟音标：只用挑的那条义项所在词条的 `ipa`（点 bound 挑了形容词 bound 的义项，就用 bound 的，不用 bind 的），没有 `ipa` 的不写，不凭记忆补；再写词性（中文）。
   - "这句"写整句，太长就截断。"最常见的意思""这句里的用法"后面括号写来源和等级（剑桥、ECDICT、模型解释）；一样就写"同左"；用到了固定搭配，写词典里的标准写法和中文，注明台词里的写法。"词频、等级"只写 Zipf 和 CEFR 等级。
   - 表后一行："筛掉 N 个，说'看筛掉的'可以看。"
   - 再一行写今天先学哪几个（分批时写在最后一批后面）：今天还能学 `new_cap - new_today` 个；排队里已有的（`wait`）先学，剩下的名额给这一集要学的，"要会说"的在前、同一级按台词的先后（和 `tutor.py movie new` 的顺序一样）。其余的排队，以后再学。
   - 一集超过 15 条，分批给，每批 10 到 15 条，要学的排前面。
6. 用户只改不同意的：
   - 说"看 3"：列整理文件里第 3 条词条的各个意思（编号、词性、等级、中文）和每个意思带的那句词典例句，不超过 200 字；要更多例句就运行 `lookup`。
   - 说"看筛掉的"：列出筛掉的和原因。
   - 说"3 不学""5 要学，要会说"：照改。
7. 每一条都有决定以后（不能有悄悄略过的），用 Write 写 `inbox/movie-decide-<集>-YYYYMMDD-HHMM.json`：

   ```json
   {"pull": "inbox/movie-pull-S01E01-20261113-213005.json",
    "items": [
      {"n": 1, "decision": "learn", "level": "say", "sense": 2},
      {"n": 2, "decision": "learn", "level": "know", "sense": 4, "example": "dict", "usage": {"sense": 9},
       "phrase": {"sense": 9, "as": "Blorp it out"}},
      {"n": 3, "decision": "learn", "level": "know", "headword": "kind of", "lookup": "inbox/movie-lookup-kind-of.json", "sense": 1},
      {"n": 4, "decision": "learn", "level": "know", "gloss": {"zh": "搞砸", "en": "to ruin something", "pos": "verb", "accept_zh": ["搞砸", "弄糟"]}},
      {"n": 5, "decision": "link", "link": "MV.blorp"},
      {"n": 6, "decision": "link", "link": 1},
      {"n": 7, "decision": "skip", "reason": "习语，只展示"},
      {"n": 8, "decision": "junk", "reason": "人名"}
    ]}
   ```

   - `sense` 是考的那个意思的编号 `n`：不带 `lookup` 时是整理文件里的，带 `lookup` 时是 lookup 文件里的。`sense` 和 `gloss` 二选一；`gloss` 要写 `pos`（英文词性：noun、verb、adjective、phrasal verb……）。
   - `example`：念哪句。不写是 `line`（台词，考的就是这句里的意思）；`dict` 是念最常见的意思的词典例句，这时 `sense` 必须是那个词条的 `common.n`。
   - `usage`：这句里的用法，只展示，只和 `"example": "dict"` 一起写。写法 `{"sense": n}`、`{"lookup": 文件, "sense": n}` 或 `{"gloss": {"zh", "en", "pos"}}`。
   - `phrase`：这句用到的固定搭配，只能来自词典：`{"sense": n, "as": "台词里的写法"}` 或 `{"lookup": 文件, "sense": n, "as": …}`；那条义项要带短语标题，或者 lookup 的词头本身是短语。`as` 要和台词里的一字不差（不分大小写）。
   - `gloss.accept_zh` 是判听卡时算对的中文，写两三个。
   - `span`（可选）：卡上的台词用整句（`sentence`）还是只用这一条字幕（`cue`）；不写时整句不超过 25 个词就用整句。这一条的中文字幕对的是别的半句时（整句接了几条，中文的语序和英文不一样），写 `sentence`，整句再长也一样。
   - `link` 写已有的词卡号，或者这个文件里要学的那一条的序号。
   - 讲词时只看不考的搭配（有等级的，最多 2 个）不用写，build 查词典算；动词多的词要多等几秒。
8. 运行 `python tools/movie.py build inbox/movie-decide-....json`。返回 `ok: false` 就按 `problems` 改决定文件，再运行一次。成功以后运行 `python tutor.py add-movie <输出里的 file>`，把 `say` 说一句。
9. `more` 里还有别的集：问一句要不要接着整理。不整理就进第 4 节。

以前筛掉、不学的想改回要学：运行 `python tools/movie.py pull <集> --all`，已经有决定的条目带着 `prior`；决定文件里只写要改的那几条（`prior` 是 skip 或 junk 的才能改），照第 7–8 步做。

## 4. 学新词

`new_today` 小于 `new_cap`、`wait` 大于 0 时做，满了就跳到第 5 节。

1. 运行 `python tutor.py movie new`。`words` 是空的就把 `say` 说一句，跳到第 5 节。
2. 一次讲最多 5 个，每个词一小块：

   ```
   **blorp** /blɔːrp/ · 名词 · 小麻烦（剑桥 B2）
   例：It's just a little blorp.（只是个小麻烦。）
   台词：Blorp it out, man.（撑住啊）—— 固定搭配 zorp/blorp it out：硬撑下去（台词写的是 Blorp it out）
   还能这样用（只看不考）：blorp around B1 · 瞎忙
   认得就行
   ```

   - 内容只用输出里的 `word`、`ipa`、`pos`（写成中文）、`sense`（`src` 是 `model` 的写"模型解释"，`ecdict` 的写"ECDICT"）、`example`、`line`、`phrase`、`more`，不凭记忆补；没有 `ipa` 的不写音标。
   - `line` 是 null（念的就是台词）：只写"台词：<example.en>（<example.zh>）"一行，不写"例"；有 `phrase` 时接在台词后面。`more` 是空的就不写"还能这样用"。
   - 点的原样（`surface`）和词头不一样时（zorped 和 zorp、短语），说一句这句里用的是什么形式。
   - 每个词标出"要会说"还是"认得就行"（`level`），想换就说"X 要会说""X 认得就行"。
   - 最后请用户给"要会说"的词各造一句自己的话（旅游、生活、工作里真会说的），打字就行。这一批没有"要会说"的词，就跳过第 3 步。
3. 用户交来句子后先批改，这时候不运行任何命令：
   - 只改错的地方，不重写他的句子。分三级：【错误】语法错、或者用词让意思不对；【不地道】看得懂但母语者不这么说，用一句话说出毛病在哪；【可选】有更好的说法，不记。每句最多 3 条。
   - 每条改动一行，再给一遍改好的整句。英式、美式都算对。
4. 批改发出去以后，用 Write 写 `inbox/movie-YYYYMMDD-HHMM.json`，再运行 `python tutor.py record inbox/movie-YYYYMMDD-HHMM.json`：

   ```json
   {"batch": "movie-20261113-2130",
    "starts": ["MV.zorp", "MV.blorp"],
    "words": [{"id": "MV.zorp", "mine": "改好的句子", "mine_zh": "这句的中文意思"}, {"id": "MV.blorp", "level": "say"}],
    "attempts": [{"task": "sentence", "text": "用户的原句", "fix": "改好的句子", "ok": false, "tags": ["WC"], "note": "MV.zorp"}],
    "mistakes": [{"prompt": "中文意思", "answer": "改好的句子", "cloze": "挖空句", "accept": ["zorp"], "movie": "MV.zorp", "tags": ["WC"]}]}
   ```

   - `starts`：这一批讲过的词的卡号，全部写上，不管造没造句。写上的从今天开始学，明天到期，算今天的新词。
   - `words`：造了句的写 `mine`（改好的句子）和 `mine_zh`（它的中文），两个一起写；要换级别的写 `level`。
   - `mistakes`：句子有【错误】或【不地道】的才写，`movie` 是它练的那张词卡，第二天开始复习。`cloze` 把改动的地方挖空，用 `accept` 的第一个填回去要等于 `answer`。没有错的句子只写 `attempts`，`ok` 是 true。
   - `tags` 只能用：TNS 时态、ART 冠词、AGR 主谓一致、NUM 单复数、WO 语序、PREP 介词、POS 词性、COLL 搭配、WC 用词、SPELL 拼写、MISS 漏词。
5. 再运行 `python tutor.py movie`：`new_today` 还没到 `new_cap`、`wait` 大于 0，就回到第 1 步；到了就说一句"今天的 N 个新词学完了，想再学几个就说'再来几个'"。用户说"再来几个"：运行 `python tutor.py movie new --more 5`，照第 2–4 步做。

## 5. 结束

用一句话说今天复习了几张、学了几个、还有几个在排队。

## 6. 第 N 集全部

用户说"第一集全部""复习第 1 集""把第 2 集学透"这类意思时用这一节：这一集要学的词全部出来，不受每天名额的限制。

1. 先运行 `python tutor.py movie`：`unsorted` 里有这一集（点过、还没整理的词），就说一句"第 1 集还有 57 个词没整理，'全部'只管整理进库的词，先整理"，照第 3 节整理这一集（`pull <集>`），add-movie 以后回到这一节第 2 步。用户说不整理、只过已经进库的，就跳过这一步。
2. 运行 `python tutor.py movie episode <集>`，`<集>` 写 `1`、`E01` 或 `S01E01`。报"找不到这一集"或"说不清是哪一集"时，把可选的列给用户问一句；可选的是空的，就说一句这部剧还没有整理进库的词，回到第 1 步。
3. `wait` 里有词：全部讲完，一次 5 个，照第 4 节第 2–4 步讲、造句、批改、记录（`starts` 写上这一批讲过的）。
4. 运行 `python tutor.py movie episode <集> --drill`，照第 2 节第 2–5 步出题、判分、反馈、记录；record 的 `next` 有题就接着出，直到 `batch` 是 null（"这一集的词今天都出过了"）。这一集的词不管到没到期、有没有讲过，都出一遍。
5. 计分由 tutor.py 算，不用管：当天本来就到期的照常升降档，日常复习里不再重复出；没到期、答对的不动；没到期、答错的退一半档位、明天再考，一天只降一次；跳过第 3 步、还在排队的词，直接开始学，明天到期。

## 7. 改卡

用户说某张卡的意思不对（"zorp 那张意思不对""这句里其实是 kind of"）时用这一节。排期、要会说还是认得就行都不动。

1. 运行 `python tutor.py movie seen`，在 `cards` 里找到这张卡：卡号 `id`、现在的意思 `zh`、台词 `example`。
2. 运行 `python tools/movie.py lookup "<词或短语>"`，从它的文件里挑这句里的意思；词典里没有才写 `gloss`（义项只是笼统对得上、看不出这句里的意思，也算没有，同第 3 节第 4 步）。
3. 用 Write 写 `inbox/movie-decide-edit-YYYYMMDD-HHMM.json`：

   ```json
   {"edits": [{"edit": "MV.zorp", "lookup": "inbox/movie-lookup-zorp.json", "sense": 2}]}
   ```

   - 写解释：`{"edit": "MV.zorp", "gloss": {"zh": "搞砸", "accept_zh": ["搞砸", "弄糟"]}}`（`pos` 可以不写，不写就照卡上的）。
   - 换成短语或别的原形：加 `"headword": "zorp out"`（音标跟着换）。
   - 念台词的卡换成整句或只要那一条字幕：加 `"span": "sentence"` 或 `"cue"`。
   - 换成背最常见的意思、念词典例句：`"example": "dict"`，`lookup` 指这个词的 lookup 文件，`sense` 写它的 `common.n`；可以加 `usage`、`phrase`（写法同第 3 节第 7 步，编号用 lookup 文件里的）。换回念台词：`"example": "line"`。
   - `{"edit": "MV.zorp"}` 不写别的：只按新规则补齐（上一句的中文、讲词用的搭配），意思不动。
4. 运行 `python tools/movie.py build <这个文件>`（`ok: false` 就按 `problems` 改），再运行 `python tutor.py add-movie <输出里的 file>`，说一句改成了什么。

## 规则

- 先发批改，再运行命令，不让用户干等；听卡的词和念的句子绝不写进回复（上一句的中文可以写；只有语音关着时才用文字题面）；"X 要会说 / 认得就行"写进下一次 record 的 `words`。
- 卡片上的义项、词典例句、固定搭配、台词、中文字幕、音标由工具从词典和字幕里原样取，不经模型转写。模型只做三件事：挑义项、词典里没有时写解释、给建议。
- 讲的范围是那句台词里的用法；延伸出去的不展开。
- 整理的表每个词一行，不算在 200 字里；展开讲某一个词不超过 200 字。
- 字幕、点词记录、整理文件、卡上的台词只在本地，不放到任何公开的地方。
- 用户申诉"我这样也对"：确实对就改判。还没 record 的直接按改判结果记；已经记了的先 `python tutor.py undo <batch>`，再用新 id `<batch>-b` 把整批重记。
