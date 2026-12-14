#!/usr/bin/env python3
"""看剧时的采集程序。LLPlayer 的 PDIC 模式经 movie/capture.cmd 启动它，每次点词发来一条消息：
记进 movie/clicks.jsonl，并在鼠标旁边出一个不抢焦点的小窗（音标、词义、这句的中文字幕）。

只在 Windows 上运行，测试不导入它；能测的逻辑都在 movie_core.py 里。几条不能破的约定：
- 绝不往 stdout、stderr 写：LLPlayer 重定向了它们却从不读，写满会卡住。出错写进 movie/capture.log。
- 小窗用 Win32 直接建，从出生就带 WS_EX_NOACTIVATE；不能用 tkinter（它创建第一个窗口时会抢前台）。
- 每条消息单独兜住异常：程序死了 LLPlayer 不会重启它。
- stdin 结束（LLPlayer 关了）就退出。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import sys
import threading
import time
import traceback
from datetime import datetime

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
import movie_core as core  # noqa: E402

HOME = os.environ.get("TUTOR_HOME") or os.path.dirname(TOOLS)
CLICKS = os.path.join(HOME, "movie", "clicks.jsonl")
LOG = os.path.join(HOME, "movie", "capture.log")
ECDICT = os.path.join(HOME, "book", "ecdict.csv")
LEMMAS = core.lemma_index_path(HOME)
HIDE_AFTER = 12.0        # 秒：小窗没人理多久自己收起
POLL_MS = 40             # 多久看一次空格和鼠标左键
PAD, GAP, MAX_WIDTH = 16, 6, 900
FONT = "Microsoft YaHei UI"

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
UINT_PTR = ctypes.c_size_t
c_int = ctypes.c_int
P = ctypes.POINTER
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
EnumWindowsProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

WM_DESTROY, WM_PAINT, WM_MOUSEACTIVATE, WM_TIMER, WM_WAKE = 0x0002, 0x000F, 0x0021, 0x0113, 0x8001
MA_NOACTIVATE = 3
WS_POPUP = 0x80000000
WS_EX_NOACTIVATE, WS_EX_TOPMOST, WS_EX_TOOLWINDOW = 0x08000000, 0x00000008, 0x00000080
HWND_TOPMOST, SWP_NOACTIVATE, SWP_SHOWWINDOW = -1, 0x0010, 0x0040
DT_WORDBREAK, DT_CALCRECT, DT_NOPREFIX = 0x0010, 0x0400, 0x0800
VK_LBUTTON, VK_SPACE = 0x01, 0x20
IDC_ARROW = 32512
WHITE, GREY, YELLOW, RED, DARK, BLUE = 0x00FFFFFF, 0x00DDDDDD, 0x009FE0FF, 0x006060FF, 0x00222222, 0x00FFC800


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", wt.LONG),
                ("dwFlags", wt.DWORD), ("szExeFile", wt.WCHAR * 260)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", c_int),
                ("cbWndExtra", c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HANDLE), ("hCursor", wt.HANDLE),
                ("hbrBackground", wt.HANDLE), ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR),
                ("hIconSm", wt.HANDLE)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wt.HDC), ("fErase", wt.BOOL), ("rcPaint", wt.RECT), ("fRestore", wt.BOOL),
                ("fIncUpdate", wt.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


def proto(func, restype, *argtypes):
    func.restype = restype
    func.argtypes = list(argtypes)


proto(user32.GetWindowTextW, c_int, wt.HWND, wt.LPWSTR, c_int)
proto(user32.GetWindowThreadProcessId, wt.DWORD, wt.HWND, P(wt.DWORD))
proto(user32.GetWindowRect, wt.BOOL, wt.HWND, P(wt.RECT))
proto(user32.GetClientRect, wt.BOOL, wt.HWND, P(wt.RECT))
proto(user32.GetCursorPos, wt.BOOL, P(wt.POINT))
proto(user32.GetAsyncKeyState, ctypes.c_short, c_int)
proto(user32.MonitorFromPoint, wt.HANDLE, wt.POINT, wt.DWORD)
proto(user32.GetMonitorInfoW, wt.BOOL, wt.HANDLE, P(MONITORINFO))
proto(user32.SetWindowPos, wt.BOOL, wt.HWND, wt.HWND, c_int, c_int, c_int, c_int, wt.UINT)
proto(user32.EnumWindows, wt.BOOL, EnumWindowsProc, wt.LPARAM)
proto(user32.DefWindowProcW, LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
proto(user32.RegisterClassExW, wt.ATOM, P(WNDCLASSEXW))
proto(user32.CreateWindowExW, wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, c_int, c_int, c_int, c_int,
      wt.HWND, wt.HANDLE, wt.HINSTANCE, wt.LPVOID)
proto(user32.GetMessageW, c_int, P(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
proto(user32.TranslateMessage, wt.BOOL, P(wt.MSG))
proto(user32.DispatchMessageW, LRESULT, P(wt.MSG))
proto(user32.PostMessageW, wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
proto(user32.PostQuitMessage, None, c_int)
proto(user32.DestroyWindow, wt.BOOL, wt.HWND)
proto(user32.ShowWindow, wt.BOOL, wt.HWND, c_int)
proto(user32.SetTimer, UINT_PTR, wt.HWND, UINT_PTR, wt.UINT, wt.LPVOID)
proto(user32.BeginPaint, wt.HDC, wt.HWND, P(PAINTSTRUCT))
proto(user32.EndPaint, wt.BOOL, wt.HWND, P(PAINTSTRUCT))
proto(user32.GetDC, wt.HDC, wt.HWND)
proto(user32.ReleaseDC, c_int, wt.HWND, wt.HDC)
proto(user32.DrawTextW, c_int, wt.HDC, wt.LPCWSTR, c_int, P(wt.RECT), wt.UINT)
proto(user32.FillRect, c_int, wt.HDC, P(wt.RECT), wt.HANDLE)
proto(user32.FrameRect, c_int, wt.HDC, P(wt.RECT), wt.HANDLE)
proto(user32.InvalidateRect, wt.BOOL, wt.HWND, P(wt.RECT), wt.BOOL)
proto(user32.GetDpiForWindow, wt.UINT, wt.HWND)
proto(user32.LoadCursorW, wt.HANDLE, wt.HINSTANCE, ctypes.c_void_p)
proto(gdi32.CreateSolidBrush, wt.HANDLE, wt.DWORD)
proto(gdi32.CreateFontW, wt.HANDLE, c_int, c_int, c_int, c_int, c_int, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD,
      wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.LPCWSTR)
proto(gdi32.SelectObject, wt.HANDLE, wt.HDC, wt.HANDLE)
proto(gdi32.SetTextColor, wt.DWORD, wt.HDC, wt.DWORD)
proto(gdi32.SetBkMode, c_int, wt.HDC, c_int)
proto(kernel32.GetModuleHandleW, wt.HMODULE, wt.LPCWSTR)
proto(kernel32.CreateToolhelp32Snapshot, wt.HANDLE, wt.DWORD, wt.DWORD)
proto(kernel32.Process32FirstW, wt.BOOL, wt.HANDLE, P(PROCESSENTRY32W))
proto(kernel32.Process32NextW, wt.BOOL, wt.HANDLE, P(PROCESSENTRY32W))
proto(kernel32.CloseHandle, wt.BOOL, wt.HANDLE)


class S:                 # 运行时的状态；除了 q，都只在窗口线程里读写
    hwnd = None
    q = None             # 读消息的线程、后台查词的线程 → 窗口线程
    cfg = {}
    host_pid = None
    lines = []
    heights = []
    anchor = (0, 0)      # 出小窗那一刻鼠标的位置
    gen = 0              # 第几次点词：后台查到的结果如果过期了就不要
    visible = False
    shown_at = 0.0
    l_down = False
    space_down = False
    font_head = None
    font_body = None
    brush_bg = None
    brush_border = None


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(where, note=None):
    """往 movie/capture.log 记一行；note 是 None 时记当前异常的堆栈。记不上就算了：不往外抛，不往 stdout 写。"""
    try:
        rec = {"ts": now_iso(), "pid": os.getpid(), "where": where,
               "note": traceback.format_exc() if note is None else note}
        core.append_line(LOG, json.dumps(rec, ensure_ascii=False))
    except Exception:
        pass


# ---------- 是哪一集：从 LLPlayer 主窗口的标题看 ----------

def find_host_pid():
    """祖先进程里叫 LLPlayer.exe 的那个（中间隔着 cmd.exe）；找不到返回 None，比如手动运行的时候。"""
    snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)
    table = {}
    pe = PROCESSENTRY32W()
    pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    ok = kernel32.Process32FirstW(snap, ctypes.byref(pe))
    while ok:
        table[pe.th32ProcessID] = (pe.th32ParentProcessID, pe.szExeFile)
        ok = kernel32.Process32NextW(snap, ctypes.byref(pe))
    kernel32.CloseHandle(snap)
    pid = os.getpid()
    for _ in range(6):
        if pid not in table:
            return None
        parent = table[pid][0]
        if parent in table and table[parent][1].lower() == "llplayer.exe":
            return parent
        pid = parent
    return None


def host_title():
    if not S.host_pid:
        return None
    titles = []

    @EnumWindowsProc
    def each(hwnd, _lparam):
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == S.host_pid:
            buf = ctypes.create_unicode_buffer(1024)
            user32.GetWindowTextW(hwnd, buf, 1024)
            if buf.value.endswith(core.TITLE_SUFFIX):
                titles.append(buf.value)
        return True

    user32.EnumWindows(each, 0)
    return titles[0] if titles else None


# ---------- 后台线程：查词典、找中文字幕 ----------

_dict_lock = threading.Lock()
_dict_state = {"opened": False, "value": None}
_subs_lock = threading.Lock()
_subs = {}               # 文件名 → (英文字幕条, 中文字幕条)；导不出来的记 None，这次运行不再试
_last = {}               # 文件名 → 上一次对上的是第几条


def dictionary():
    """剑桥词典，第一次用的时候才打开（约一秒、约 110MB）；打不开是 None。"""
    with _dict_lock:
        if not _dict_state["opened"]:
            _dict_state["opened"] = True
            try:
                import dict_ipa
                _dict_state["value"] = dict_ipa.open_default(HOME)
            except Exception:
                log("dictionary")
        return _dict_state["value"]


_lemma_lock = threading.Lock()
_lemma_state = {"started": False, "value": None}


def _rebuild_lemmas():
    try:
        _lemma_state["value"] = core.refresh_lemma_index(LEMMAS, ECDICT)
    except Exception:
        log("lemmas")


def lemma_index():
    """ "变形 → 原形"的反查表（从 ECDICT 建，缓存在 movie/lemma-index.json）。第一次用时读缓存（约 30 毫秒）；
    缓存没有或者 ecdict.csv 变了，另起一个线程重建（扫一遍 csv 约 2 秒）。建好之前、或者没有 ECDICT 时是 None：
    查词按老办法（按词尾猜原形），不报错。"""
    with _lemma_lock:
        if not _lemma_state["started"]:
            _lemma_state["started"] = True
            try:
                _lemma_state["value"] = core.read_lemma_index(LEMMAS, ECDICT)
                if _lemma_state["value"] is None and os.path.isfile(ECDICT):
                    threading.Thread(target=_rebuild_lemmas, daemon=True).start()
            except Exception:
                log("lemmas")
        return _lemma_state["value"]


def find_word(word):
    d = dictionary()
    index = lemma_index()
    return core.lookup(word, d, index) or core.lookup_ecdict(word, ECDICT, d, index)


def find_zh(rec):
    file = rec["file"]
    if not file:
        return None
    with _subs_lock:
        if file not in _subs:
            en_path, zh_path, problem = core.ensure_subs(HOME, S.cfg, file)
            if problem:
                log("subs", problem)
                _subs[file] = None
            else:
                _subs[file] = (core.read_srt(en_path), core.read_srt(zh_path))
        pair = _subs[file]
        if not pair:
            return None
        i, _ambiguous = core.find_cue(pair[0], rec["cue"], near=_last.get(file))
        if i is None:
            return None
        _last[file] = i
        start, end = pair[0][i]["start"], pair[0][i]["end"]
        return core.zh_for(pair[1], start, end), core.notes_for(pair[1], start, end)


def post(item):
    S.q.put(item)
    user32.PostMessageW(S.hwnd, WM_WAKE, 0, 0)


def enrich(gen, rec, saved):
    """小窗已经先出了词；这里查到词典内容补一次，找到中文字幕再补一次。"""
    try:
        entries = find_word(rec["word"])
        post(("update", gen, core.popup_lines(rec["word"], entries, None, saved=saved)))
        if S.cfg.get("popup_zh", True) is not False:
            zh, note = find_zh(rec) or (None, None)
            if zh or note:
                post(("update", gen, core.popup_lines(rec["word"], entries, zh, saved=saved, note=note)))
    except Exception:
        log("enrich")


def reader():
    try:
        stream = sys.stdin.buffer
        while True:
            text = core.read_frame(stream)
            if text is None:
                break
            post(("frame", text))
    except Exception:
        log("reader")
    post(("eof",))


# ---------- 小窗 ----------

def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def cursor_pos():
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt


def monitor_rect(x, y):
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    user32.GetMonitorInfoW(user32.MonitorFromPoint(wt.POINT(x, y), 2), ctypes.byref(mi))
    r = mi.rcMonitor
    return r.left, r.top, r.right, r.bottom


def font_for(kind):
    return S.font_head if kind == "head" else S.font_body


def measure(lines, max_width):
    hdc = user32.GetDC(S.hwnd)
    widths, heights = [], []
    for kind, text in lines:
        old = gdi32.SelectObject(hdc, font_for(kind))
        rc = wt.RECT(0, 0, max_width, 0)
        user32.DrawTextW(hdc, text, -1, ctypes.byref(rc), DT_CALCRECT | DT_WORDBREAK | DT_NOPREFIX)
        gdi32.SelectObject(hdc, old)
        widths.append(rc.right)
        heights.append(rc.bottom)
    user32.ReleaseDC(S.hwnd, hdc)
    return max(widths), heights


def show(lines, move):
    """出小窗或者换内容。move 为 True 是新的一次点词：放到鼠标上方；False 是补内容：位置跟着上一次的鼠标位置。"""
    if move:
        pt = cursor_pos()
        S.anchor = (pt.x, pt.y)
    x0, y0 = S.anchor
    left, top, right, _bottom = monitor_rect(x0, y0)
    width, heights = measure(lines, min(MAX_WIDTH, right - left - 80))
    w = width + 2 * PAD
    h = sum(heights) + GAP * (len(lines) - 1) + 2 * PAD
    x = min(max(x0 - w // 2, left + 8), right - w - 8)
    y = y0 - h - 70
    if y < top + 8:
        y = y0 + 50
    S.lines, S.heights = lines, heights
    user32.SetWindowPos(S.hwnd, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
    user32.InvalidateRect(S.hwnd, None, True)
    if move:
        S.shown_at = time.time()
        S.l_down, S.space_down = key_down(VK_LBUTTON), key_down(VK_SPACE)
    S.visible = True


def hide():
    S.visible = False
    user32.ShowWindow(S.hwnd, 0)


def poll():
    """收起小窗：按下空格，在小窗外面按下左键，或者 HIDE_AFTER 秒没动。"""
    if not S.visible:
        return
    left, space = key_down(VK_LBUTTON), key_down(VK_SPACE)
    close = False
    if space and not S.space_down:
        close = True
    elif left and not S.l_down:
        pt = cursor_pos()
        r = wt.RECT()
        user32.GetWindowRect(S.hwnd, ctypes.byref(r))
        close = not (r.left <= pt.x < r.right and r.top <= pt.y < r.bottom)
    elif time.time() - S.shown_at > HIDE_AFTER:
        close = True
    S.l_down, S.space_down = left, space
    if close:
        hide()


COLORS = {"head": WHITE, "sense": GREY, "zh": YELLOW, "note": GREY, "warn": RED}


def paint(hwnd):
    ps = PAINTSTRUCT()
    hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
    rc = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rc))
    user32.FillRect(hdc, ctypes.byref(rc), S.brush_bg)
    user32.FrameRect(hdc, ctypes.byref(rc), S.brush_border)
    gdi32.SetBkMode(hdc, 1)
    y = PAD
    for (kind, text), height in zip(S.lines, S.heights):
        old = gdi32.SelectObject(hdc, font_for(kind))
        gdi32.SetTextColor(hdc, COLORS.get(kind, GREY))
        box = wt.RECT(PAD, y, rc.right - PAD, y + height)
        user32.DrawTextW(hdc, text, -1, ctypes.byref(box), DT_WORDBREAK | DT_NOPREFIX)
        gdi32.SelectObject(hdc, old)
        y += height + GAP
    user32.EndPaint(hwnd, ctypes.byref(ps))


# ---------- 处理消息 ----------

def on_click(offset, cue):
    rec = core.click_record(now_iso(), core.file_from_title(host_title()), offset, cue)
    saved = True
    try:
        core.append_line(CLICKS, json.dumps(rec, ensure_ascii=False))
    except Exception:
        saved = False
        log("append")
    S.gen += 1
    show(core.popup_lines(rec["word"], [], None, saved=saved), move=True)
    if rec["word"]:
        threading.Thread(target=enrich, args=(S.gen, rec, saved), daemon=True).start()


def drain():
    while True:
        try:
            item = S.q.get_nowait()
        except queue.Empty:
            return
        if item[0] == "frame":
            message = core.parse_message(item[1])
            if message[0] == "click":
                try:
                    on_click(message[1], message[2])
                except Exception:
                    log("click")
        elif item[0] == "update":
            if item[1] == S.gen and S.visible:
                show(item[2], move=False)
        elif item[0] == "eof":
            user32.DestroyWindow(S.hwnd)
            return


@WNDPROC
def wndproc(hwnd, msg, wparam, lparam):
    try:
        if msg == WM_PAINT:
            paint(hwnd)
            return 0
        if msg == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE
        if msg == WM_WAKE:
            drain()
            return 0
        if msg == WM_TIMER:
            poll()
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
    except Exception:
        log("wndproc")
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    S.cfg = core.load_config(HOME)
    S.host_pid = find_host_pid()
    hinst = kernel32.GetModuleHandleW(None)
    cls = WNDCLASSEXW()
    cls.cbSize = ctypes.sizeof(WNDCLASSEXW)
    cls.lpfnWndProc = wndproc
    cls.hInstance = hinst
    cls.hCursor = user32.LoadCursorW(None, IDC_ARROW)      # 不设的话鼠标放上来是转圈的等待光标
    cls.lpszClassName = "DramaEnglishCapture"
    if not user32.RegisterClassExW(ctypes.byref(cls)):
        raise ctypes.WinError(ctypes.get_last_error())
    S.hwnd = user32.CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW, "DramaEnglishCapture", "",
                                    WS_POPUP, 0, 0, 10, 10, None, None, hinst, None)
    if not S.hwnd:
        raise ctypes.WinError(ctypes.get_last_error())
    dpi = user32.GetDpiForWindow(S.hwnd) or 96
    S.font_head = gdi32.CreateFontW(-int(17 * dpi / 72), 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 5, 0, FONT)
    S.font_body = gdi32.CreateFontW(-int(14 * dpi / 72), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, FONT)
    S.brush_bg = gdi32.CreateSolidBrush(DARK)
    S.brush_border = gdi32.CreateSolidBrush(BLUE)
    S.q = queue.Queue()
    user32.SetTimer(S.hwnd, 1, POLL_MS, None)
    log("start", f"host_pid={S.host_pid} python={sys.version.split()[0]} home={HOME}")
    threading.Thread(target=reader, daemon=True).start()
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("main")
