#!/usr/bin/env python3
"""听卡：按题号只出声、不显示要念的文字。

用法：python tools/say_cards.py <batch> [题号 ...]
      python tools/say_cards.py --text "Hello there" [--rate -20]     （试音、试语速）
从 tutor.py movie show <batch> 取这一组，只念 mode 是 listen 的题，每题念 "Number N. <audio>"；给了题号就只念那几题。
只输出一行 JSON，绝不输出要念的文字：{"ok": true, "played": [1, 3]}，或 {"ok": false, "code", "msg"}。

声音用 edge-tts（要联网，pip install edge-tts）；没装、断网时退回 Windows 自带的英语语音。只支持 Windows。
config.json：voice 是 false 时不出声（code voice_off，这时改用文字题面）；voice_name 换声音；
listen_rate 是语速百分比（-20 是慢 20%，范围 -50 到 100，不设是常速）。
"""
import asyncio
import json
import math
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tutor  # noqa: E402

DEFAULT_VOICE = "en-US-AvaNeural"
RATE_MIN, RATE_MAX = -50, 100
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TIMEOUT = 20
USAGE = '用法：python tools/say_cards.py <batch> [题号 ...]  或  --text "Hello there" [--rate -20]'
PLAY = ("$ErrorActionPreference = 'Stop'; Add-Type -AssemblyName PresentationCore;"
        "$p = New-Object System.Windows.Media.MediaPlayer; $p.Open([Uri]$env:SAY_FILE);"
        "$i = 0; while (-not $p.NaturalDuration.HasTimeSpan -and $i -lt 50) { Start-Sleep -Milliseconds 100; $i++ };"
        "if (-not $p.NaturalDuration.HasTimeSpan) { exit 1 };"
        "$p.Play(); Start-Sleep -Milliseconds ([int]$p.NaturalDuration.TimeSpan.TotalMilliseconds + 300); $p.Close()")
SAPI = ("$ErrorActionPreference = 'Stop'; Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$s.SelectVoiceByHints('NotSet', 'NotSet', 0, [Globalization.CultureInfo]'en-US');"
        "$s.Rate = [int]$env:SAY_RATE; $s.Speak([IO.File]::ReadAllText($env:SAY_FILE, [Text.Encoding]::UTF8))")


def rate_value(value):
    """语速百分比：取整，夹在 RATE_MIN 到 RATE_MAX 之间；不是数字当 0（常速）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return 0
    return max(RATE_MIN, min(RATE_MAX, int(round(value))))


def sapi_rate(rate):
    """Windows 语音的 Rate 是 -10 到 10：每加减 1 级，语速乘除 3 的 10 次方根。"""
    return max(-10, min(10, round(10 * math.log(1 + rate / 100) / math.log(3))))


def load_config(root=ROOT):
    path = os.path.join(root, "config.json")
    cfg = tutor.read_json(path) if os.path.exists(path) else {}
    return {"voice": cfg.get("voice", True) is not False, "voice_name": cfg.get("voice_name") or DEFAULT_VOICE,
            "rate": rate_value(cfg.get("listen_rate", 0))}


def _powershell(script, file, rate=0):
    env = dict(os.environ, SAY_FILE=file, SAY_RATE=str(sapi_rate(rate)))
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)


def say(text, voice, rate=0):
    """念一句，念完才返回。edge-tts 失败就用 Windows 自带语音；都失败抛异常。"""
    with tempfile.TemporaryDirectory(prefix="drama-tts-", ignore_cleanup_errors=True) as tmp:
        mp3 = os.path.join(tmp, "say.mp3")
        try:
            import edge_tts
            speech = edge_tts.Communicate(text, voice, rate=f"{rate:+d}%")
            asyncio.run(asyncio.wait_for(speech.save(mp3), timeout=TIMEOUT))
            _powershell(PLAY, mp3)
        except Exception:
            txt = os.path.join(tmp, "say.txt")
            with open(txt, "w", encoding="utf-8") as f:
                f.write(text)
            _powershell(SAPI, txt, rate)


def main(argv=None, root=ROOT, speak=say):
    argv = sys.argv[1:] if argv is None else argv
    try:
        cfg = load_config(root)
        if argv[:1] == ["--text"] and (len(argv) == 2 or (len(argv) == 4 and argv[2] == "--rate")):
            speak(argv[1], cfg["voice_name"], rate_value(float(argv[3])) if len(argv) == 4 else cfg["rate"])
            return _out({"ok": True})
        if not argv or argv[0].startswith("--") or not all(a.isdigit() for a in argv[1:]):
            return _out({"ok": False, "code": "usage", "msg": USAGE})
        if not cfg["voice"]:
            return _out({"ok": False, "code": "voice_off", "msg": "语音关着：听卡改成看字"})
        items = tutor.run(["movie", "show", argv[0]], home=root)["items"]
    except tutor.TutorError as e:
        return _out({"ok": False, "code": "no_batch", "msg": str(e)})
    except Exception as e:
        return _out({"ok": False, "code": "tts", "msg": f"念不出来（{type(e).__name__}）"})
    wanted, played = {int(a) for a in argv[1:]}, []
    for n, item in enumerate(items, 1):
        if item["mode"] != "listen" or (wanted and n not in wanted):
            continue
        try:
            speak(f"Number {n}. {item['audio']}", cfg["voice_name"], cfg["rate"])
        except Exception as e:
            return _out({"ok": False, "code": "tts", "msg": f"念不出来（{type(e).__name__}），这一组改成看字"})
        played.append(n)
    return _out({"ok": True, "played": played})


def _out(obj):
    print(json.dumps(obj, ensure_ascii=False))
    return obj


if __name__ == "__main__":
    main()
