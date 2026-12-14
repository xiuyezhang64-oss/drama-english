# 看剧学英语

看美剧时点一下不认识的词，它会连同整句台词一起记下来；看完一集，AI 帮你整理好，每天考你几个。

配合开源播放器 [LLPlayer](https://github.com/umlx5h/LLPlayer) 和 AI 编程工具（Claude Code、Codex 这类）使用。只支持 Windows。

## 能做什么

- **导字幕**：把视频里自带的中英字幕导出来，并检查两条字幕的时间对不对得上。
- **记生词**：在 LLPlayer 里点一个词，弹出小窗显示意思和这句的中文字幕，同时把词和台词记到本地。
- **整理**：看完一集说"整理第 1 集"，AI 按这句台词挑出合适的意思，告诉你常不常用、值不值得学。
- **每天考**：每天学 5 个新词，之后按 1、3、7、14、30、60、120 天复习，有听的题，也有写的题。

## 不能做什么

- **不提供影片，也不帮你下载。** 视频要自己准备。
- 视频里要**同时自带**英文和中文两条**文字**字幕轨。没有字幕、字幕烧在画面上、或者是图片字幕（PGS）的，都用不了。
- 整理和复习要靠 AI 工具对话完成，它自己没有界面。

## 安装

**1. 准备这几样**

| 软件 | 说明 |
|---|---|
| [Python](https://www.python.org/downloads/) 3.10 以上 | 安装时勾选 "Add python.exe to PATH" |
| [LLPlayer](https://github.com/umlx5h/LLPlayer/releases/latest) | 在 v0.3.0 上测过。下载解压就能用 |
| [ffmpeg](https://www.gyan.dev/ffmpeg/builds/) | 要能在命令行里直接运行 `ffmpeg` |
| [ECDICT](https://github.com/skywind3000/ECDICT) 的 `ecdict.csv` | 放进 `book/` 文件夹，英汉词典，约 66MB |
| Claude Code 或其他 AI 编程工具 | 在这个文件夹里打开 |

想要更自然的朗读，再装一个（不装就用 Windows 自带的语音）：

```
pip install edge-tts
```

**2. 写配置**

把 `config.example.json` 复制成 `config.json`，改 `movie` 里的四项：

| 项 | 填什么 |
|---|---|
| `llplayer_dir` | `LLPlayer.exe` 所在的文件夹 |
| `video_dirs` | 放视频的文件夹，可以写几个 |
| `en_stream`、`zh_stream` | 英文、中文字幕是第几条轨，**每个片源都不一样** |

看是第几条轨，运行下面这条，找 `eng` 和 `chi` 那两行最前面的数字：

```
ffprobe -v error -select_streams s -show_entries stream=index,codec_name:stream_tags=language,title -of csv=p=0 "你的视频.mkv"
```

路径里的 `\` 在 JSON 里要写成 `\\`。不会填就让 AI 工具帮你填。

**3. 导字幕**

```
python tools/movie.py subs --all
```

**4. 打开点词记录**（先关掉 LLPlayer）

```
python tools/movie.py llplayer on
```

它只改 LLPlayer 配置里的两项，改之前会留备份。想换回 LLPlayer 自己的翻译弹窗，把 `on` 换成 `off`。

## 怎么用

1. 用 LLPlayer 看剧，遇到不认识的词就点一下。
2. 看完在 AI 工具里说："整理第 1 集"。
3. 之后每天说一句："开始复习"。

其他说法："导字幕""再来几个""第 1 集全部""这张卡意思不对"。

## 词典

只有 ECDICT 就能用，但小窗里没有音标，整理时没有词典例句。自己有剑桥 mdx 词典的可以放进去，会多出美式音标、等级和例句，见 [book/README.md](book/README.md)。有版权的词典本仓库不提供。

## 你的数据

字幕、点过的词、学习记录都只存在你电脑的 `movie/`、`inbox/`、`state/` 里，`.gitignore` 已经排除。有两处会联网：朗读时把要念的句子发给微软的 edge-tts；整理和复习时，内容会发给你用的 AI 工具。

## 开发

```
python -m unittest discover -s tests
```

| 文件 | 做什么 |
|---|---|
| `tools/movie_capture.py` | 点词时由 LLPlayer 启动：记下来、弹小窗 |
| `tools/movie.py` | 导字幕、开关点词、整理 |
| `tutor.py` | 词卡、排期、复习记录 |
| `tools/say_cards.py` | 念听力题 |
| `docs/guide.md` | 给 AI 看的教学流程 |

## 许可

代码用 [MIT](LICENSE)。`wordlists/` 里的 NGSL 词表是 CC BY-SA 4.0，见 [wordlists/README.md](wordlists/README.md)。LLPlayer、ECDICT 是别人的项目，请看它们各自的许可。
