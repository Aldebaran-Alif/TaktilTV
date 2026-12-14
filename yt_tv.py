"""Make this PC show up as a TV in the YouTube app ("Play on TV" / cast icon).

Implements a tiny DIAL server (the protocol smart TVs use). When the phone
picks this PC, Brave opens youtube.com/tv with a TV user agent and pairs.
Run:  python yt_tv.py          (self-check: python yt_tv.py --selftest)
"""
import ctypes, ctypes.wintypes as wt, datetime, json, msvcrt, os, queue
import socket, struct, subprocess, sys, threading, time, uuid, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape

BRAVE = next((p for p in (
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
) if os.path.exists(p)), r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe")
NAME = socket.gethostname() + " TV"
PORT = 8008
UUID = str(uuid.uuid5(uuid.NAMESPACE_DNS, socket.gethostname()))  # stable even if the name changes
# YouTube only serves the TV (leanback) app to TV-like user agents.
# Old TV UAs (e.g. Tizen 6) get "This device no longer fully supports YouTube", so pose as a
# current Cobalt (the engine real TV apps use), same format VacuumTube uses.
# shortcut: version pinned to Cobalt 27, bump if the warning comes back.
TV_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Cobalt/27.lts.3.1040976-gold (unlike Gecko) "
         "v8/13.8.258.54-jit gles Starboard/18, PCTV_DESKTOP_x8664_2026/1.0 (PCTV, Windows) com.pctv.tv/1.0")
# Separate profile so the UA flag applies even while your normal Brave is open.
PROFILE = rf"{sys.path[0]}\brave-tv-profile"
STATE_FILE = rf"{sys.path[0]}\taktil_state.json"
ST = "urn:dial-multiscreen-org:service:dial:1"


def local_ip(wait=False):
    for _ in range(30 if wait else 1):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))  # no packet is sent; just picks the LAN interface
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith("127."):
                return ip
        except OSError:
            pass
        if wait:
            time.sleep(2)
    return "127.0.0.1"


IP = local_ip()
BASE = f"http://{IP}:{PORT}"
browser = None  # Popen of the TV Brave window
screen = (0, 0, 1920, 1080)  # x, y, w, h of the chosen monitor
screen_idx = 0
mode_url = "https://www.youtube.com/tv"


def monitors():
    class MI(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]
    out = []

    def cb(h, hdc, rect, lp):
        mi = MI(cbSize=ctypes.sizeof(MI))
        ctypes.windll.user32.GetMonitorInfoW(h, ctypes.byref(mi))
        r = mi.rcMonitor
        out.append((r.left, r.top, r.right - r.left, r.bottom - r.top, bool(mi.dwFlags & 1)))
        return True
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)(cb)
    ctypes.windll.user32.EnumDisplayMonitors(None, None, proc, 0)
    return sorted(out, key=lambda m: (m[0], m[1]))  # left to right


# ANSI colors matching TaktilTV (terracotta + teal + warm white).
_R, _B, _D = "\x1b[0m", "\x1b[1m", "\x1b[90m"
_O, _T, _G, _W = "\x1b[38;5;209m", "\x1b[38;5;43m", "\x1b[38;5;78m", "\x1b[97m"


def _init_cli():
    os.system("")  # enable ANSI escape codes in Windows console
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


def _box_line(text, visible_len, width=46):
    pad = max(0, width - visible_len)
    return f"  {_D}│{_R} {text}{' ' * pad} {_D}│{_R}"


def _print_banner(live=False):
    w = 46
    print("\x1b[2J\x1b[H", end="")
    print(f"  {_D}╭{'─' * (w + 2)}╮{_R}")
    if live:
        left, right = f"{_O}▶{_R}  {_B}{_W}TaktilTV{_R}", f"{_G}● LIVE{_R}"
        gap = max(1, w - len("▶  TaktilTV") - len("● LIVE"))
        print(f"  {_D}│{_R} {left}{' ' * gap}{right} {_D}│{_R}")
    else:
        txt = f"{_O}▶{_R}  {_B}{_W}TaktilTV{_R}  {_D}YouTube TV & Remote PC{_R}"
        print(_box_line(txt, len("▶  TaktilTV  YouTube TV & Remote PC"), w))
    print(f"  {_D}╰{'─' * (w + 2)}╯{_R}\n")


def _print_dashboard():
    w = 46
    mon_txt = f"Monitor {screen_idx + 1} ({screen[2]}×{screen[3]})"
    rows = [
        ("Nama TV", NAME, _W),
        ("Monitor", mon_txt, _W),
        ("Remote", BASE, _T),
        ("Cast Wi-Fi", "Aktif (YouTube Cast / DIAL)", _G),
    ]
    print("\x1b[2J\x1b[H", end="")
    print(f"  {_D}╭{'─' * (w + 2)}╮{_R}")
    left, right = f"{_O}▶{_R}  {_B}{_W}TaktilTV{_R}", f"{_G}● LIVE{_R}"
    gap = max(1, w - len("▶  TaktilTV") - len("● LIVE"))
    print(f"  {_D}│{_R} {left}{' ' * gap}{right} {_D}│{_R}")
    print(f"  {_D}├{'─' * (w + 2)}┤{_R}")
    for k, v, col in rows:
        vis = f"{k:<11}: {v}"
        if len(vis) > w:
            v = v[: max(1, w - 14)] + "…"
            vis = f"{k:<11}: {v}"
        print(_box_line(f"{_D}{k:<11}{_R}{_D}:{_R} {col}{v}{_R}", len(vis), w))
    print(f"  {_D}╰{'─' * (w + 2)}╯{_R}\n")
    print(f"  {_B}{_W}Remote di iPhone{_R}  {_D}Scan QR pakai Kamera -> buka Safari{_R}")
    try:
        import io, qrcode
        qr = qrcode.QRCode(border=2)
        qr.add_data(BASE)
        buf = io.StringIO()
        qr.print_ascii(out=buf, invert=True)
        for line in buf.getvalue().splitlines():
            print("  " + line)
    except ImportError:
        print(f"  {_D}(pip install qrcode untuk menampilkan QR){_R}")
    print(f"\n  {_D}Ctrl+C{_R} berhenti  {_D}·{_R}  {_D}Alt+F4{_R} tutup layar TV\n")


def pick_monitor():
    global screen_idx
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixel sizes, not scaled ones
    mons = monitors()
    if len(mons) < 2:
        screen_idx = 0
        return mons[0][:4]
    i = next(n for n, m in enumerate(mons) if m[4])  # start on the primary monitor
    print(f"  {_B}{_W}Pilih Monitor{_R}  {_D}↑/↓ pindah · angka 1-{len(mons)} · Enter pilih{_R}\n")
    print("\x1b[?25l", end="", flush=True)
    try:
        while True:
            for n, (x, y, w, h, primary) in enumerate(mons):
                tag = f"  {_T}(utama){_R}" if primary else ""
                if n == i:
                    print(f"\x1b[2K   {_O}❯{_R} {_B}{_W}Monitor {n + 1}{_R}  {_W}{w}×{h}{_R}{tag}")
                else:
                    print(f"\x1b[2K     {_D}Monitor {n + 1}  {w}×{h}{'  (utama)' if primary else ''}{_R}")
            k = msvcrt.getwch()
            if k in "\r\n":
                screen_idx = i
                return mons[i][:4]
            if k in ("\x00", "\xe0"):
                k = msvcrt.getwch()
                i = (i + (1 if k in "PM" else -1 if k in "HK" else 0)) % len(mons)
            elif k.isdigit() and 1 <= int(k) <= len(mons):
                i = int(k) - 1
            print(f"\x1b[{len(mons)}A", end="")  # move cursor back up to redraw the list
    finally:
        print("\x1b[?25h", end="", flush=True)


launched_at = 0.0


def _bring_to_front(proc):
    # Background pythonw.exe can't steal focus on launch; wait for the window and force it forward.
    for _ in range(30):
        time.sleep(0.2)
        if browser is not proc or proc.poll() is not None:
            return
        hwnd = _tv_hwnd()
        if hwnd:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            else:
                user32.ShowWindow(hwnd, 5)  # SW_SHOW
            focus_tv()
            return


def launch(query="", target_url=None):
    global browser, mode_url, launched_at
    stop()
    base_url = target_url or mode_url
    mode_url = base_url
    url = base_url + (f"?{query}" if query else "")
    launched_at = time.time()
    # --kiosk = real fullscreen (exit with Alt+F4). --disable-background-mode makes Brave exit
    # cleanly instead of lingering invisibly in the tray after Alt+F4.
    browser = subprocess.Popen([BRAVE, f"--user-agent={TV_UA}", f"--user-data-dir={PROFILE}",
                                "--kiosk", "--disable-background-mode", "--autoplay-policy=no-user-gesture-required",
                                "--no-first-run", f"--load-extension={sys.path[0]}\\hq-thumbs",
                                "--disable-features=DisableLoadExtensionCommandLineSwitch",
                                # Must start at the monitor's full size: YouTube TV picks its max
                                # quality from the window size when the page loads, and --kiosk's
                                # resize comes too late (an 800x600 start caps it at 480p).
                                f"--window-position={screen[0]},{screen[1]}",
                                f"--window-size={screen[2]},{screen[3]}", url])
    threading.Thread(target=_bring_to_front, args=(browser,), daemon=True).start()


def stop():
    global browser
    if browser and browser.poll() is None:
        pid = browser.pid
        browser.terminate()
        try:
            browser.wait(2)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    browser = None


def _tv_hwnd():
    if browser is None or browser.poll() is not None:
        return None
    found = []

    def cb(h, lp):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == browser.pid and user32.IsWindowVisible(h) and user32.GetWindowTextLengthW(h):
            found.append(h)
            return False
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)(cb), 0)
    return found[0] if found else None


def running():
    if browser is None or browser.poll() is not None:
        return False
    if _tv_hwnd() is not None:
        return True
    if time.time() - launched_at < 5.0:
        return True  # still opening
    # Brave stayed alive in background with no visible window; clean it up so status is accurate.
    stop()
    return False


user32 = ctypes.windll.user32
# Remote button -> (virtual key, needs TV window focus). Arrows need the "extended key" flag.
KEYS = {"up": (0x26, True), "down": (0x28, True), "left": (0x25, True), "right": (0x27, True),
        "ok": (0x0D, True), "back": (0x1B, True), "home": (0x24, True), "backspace": (0x08, True),
        "search": (0x53, True), "captions": (0x43, True), "seekback": (0x4A, True), "seekfwd": (0x4C, True),
        "play": (0xB3, False), "prev": (0xB1, False), "next": (0xB0, False),
        "mute": (0xAD, False), "voldown": (0xAE, False), "volup": (0xAF, False), "fullscreen": (0x46, True)}


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT_U(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUT_U)]


def type_text(text, submit=True):
    focus_tv()
    inputs = []
    data = text.encode("utf-16-le")
    for i in range(0, len(data), 2):
        code = int.from_bytes(data[i:i + 2], "little")
        for flags in (0x0004, 0x0004 | 0x0002):  # KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
            inp = _INPUT(type=1)
            inp.u.ki = _KEYBDINPUT(wVk=0, wScan=code, dwFlags=flags, time=0, dwExtraInfo=0)
            inputs.append(inp)
    if inputs:
        arr = (_INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT))
    if submit:
        time.sleep(0.05)
        press("ok")


def mouse_action(action, dx=0, dy=0):
    if action == "move":
        user32.mouse_event(0x0001, int(dx), int(dy), 0, 0)
    elif action == "click":
        focus_tv()
        user32.mouse_event(0x0006, 0, 0, 0, 0)
    elif action == "rclick":
        focus_tv()
        user32.mouse_event(0x0018, 0, 0, 0, 0)
    elif action == "scroll":
        user32.mouse_event(0x0800, 0, 0, int(dy), 0)


def focus_tv():
    hwnd = _tv_hwnd()
    if not hwnd or user32.GetForegroundWindow() == hwnd:
        return
    user32.keybd_event(0x12, 0, 0, 0)  # Alt tap: Windows only lets us steal focus after input
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.03)  # let Windows finish focus switch before keybd_event/SendInput fires


class _GUID(ctypes.Structure):
    _fields_ = [("d1", wt.DWORD), ("d2", wt.WORD), ("d3", wt.WORD), ("d4", wt.BYTE * 8)]


def _guid(a, b, c, *d):
    return _GUID(a, b, c, (wt.BYTE * 8)(*d))


class Volume:
    """Windows master volume through Core Audio, so we can read the level for the overlay."""

    def __init__(self):
        self.ole32 = ctypes.windll.ole32
        self.ole32.CoInitializeEx(None, 0)
        self.ole32.CoCreateInstance.restype = ctypes.HRESULT
        self.ole32.CoCreateInstance.argtypes = [ctypes.POINTER(_GUID), ctypes.c_void_p, wt.DWORD,
                                                ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
        en = ctypes.c_void_p()
        if self.ole32.CoCreateInstance(
                ctypes.byref(_guid(0xBCDE0395, 0xE52F, 0x467C, 0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E)),
                None, 23,
                ctypes.byref(_guid(0xA95664D2, 0x9614, 0x4F35, 0xA7, 0x46, 0xDE, 0x8D, 0xB6, 0x36, 0x17, 0xE6)),
                ctypes.byref(en)) < 0:
            raise OSError("CoCreateInstance")
        dev = ctypes.c_void_p()
        if self._call(en, 4, ctypes.HRESULT, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
                en, 0, 0, ctypes.byref(dev)) < 0:  # eRender, eConsole
            raise OSError("GetDefaultAudioEndpoint")
        self.ptr = ctypes.c_void_p()
        if self._call(dev, 3, ctypes.HRESULT, ctypes.POINTER(_GUID), wt.DWORD, ctypes.c_void_p,
                      ctypes.POINTER(ctypes.c_void_p))(
                dev, ctypes.byref(_guid(0x5CDF2C82, 0x841E, 0x4546, 0x97, 0x22, 0x0C, 0xF7, 0x40, 0x78, 0x22, 0x9A)),
                23, None, ctypes.byref(self.ptr)) < 0:  # IAudioEndpointVolume
            raise OSError("Activate")

    @staticmethod
    def _call(ptr, i, res, *args):
        vt = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(res, ctypes.c_void_p, *args)(vt[i])

    def level(self):
        v = ctypes.c_float()
        self._call(self.ptr, 9, ctypes.HRESULT, ctypes.POINTER(ctypes.c_float))(self.ptr, ctypes.byref(v))
        return v.value

    def set(self, v):
        self._call(self.ptr, 7, ctypes.HRESULT, ctypes.c_float, ctypes.c_void_p)(
            self.ptr, max(0.0, min(1.0, v)), None)

    def muted(self):
        m = ctypes.c_int()
        self._call(self.ptr, 15, ctypes.HRESULT, ctypes.POINTER(ctypes.c_int))(self.ptr, ctypes.byref(m))
        return bool(m.value)

    def set_mute(self, m):
        self._call(self.ptr, 14, ctypes.HRESULT, ctypes.c_int, ctypes.c_void_p)(self.ptr, int(m), None)


OVL = queue.Queue()  # (level, muted) for the overlay
VCMD = queue.Queue()  # volume button presses for the COM worker thread
VOL_STATE = [50, False]  # [percent 0..100, muted] cached for GET /state
STATE_LOCK = threading.Lock()
DEFAULT_STATE = {
    "tv_name": "",
    "screen_idx": None,
    "schedules": [
        {"id": "night", "name": "Tidur Malam", "hour": 23, "minute": 0,
         "days": [0, 1, 2, 3, 4, 5, 6], "enabled": False, "fade": True, "notify": True},
        {"id": "weekend", "name": "Akhir Pekan", "hour": 0, "minute": 30,
         "days": [5, 6], "enabled": False, "fade": True, "notify": True},
    ],
    "history": [],
    "saved_mins": 0,
    "searches": [],
    "settings": {"haptic": True, "volume_keys": True, "warn_before_off": True, "auto_reconnect": True, "dark": False},
}


def _load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for k, v in DEFAULT_STATE.items():
            data.setdefault(k, json.loads(json.dumps(v)))
        return data
    except Exception:
        return json.loads(json.dumps(DEFAULT_STATE))


STATE = _load_state()
SHUTDOWN = {"at": 0.0, "label": "", "mins": 0, "fade": True, "notify": True, "last_fired": ""}


def _save_state():
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(STATE, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE_FILE)


def _log_history(title, detail, status, mins=0):
    STATE["history"].insert(0, {
        "ts": datetime.datetime.now().strftime("%d %b, %H:%M"),
        "title": title,
        "detail": detail,
        "status": status,
    })
    STATE["history"] = STATE["history"][:25]
    if status == "Berhasil" and mins > 0:
        STATE["saved_mins"] = int(STATE.get("saved_mins", 0)) + mins
    _save_state()


def _scheduler():
    last_fade = 0.0
    while True:
        time.sleep(5)
        now = time.time()
        dt = datetime.datetime.now()
        with STATE_LOCK:
            if SHUTDOWN["at"] > 0:
                rem = SHUTDOWN["at"] - now
                if SHUTDOWN["fade"] and 0 < rem <= 60 and now - last_fade >= 10:
                    last_fade = now
                    VCMD.put(("set", max(0.05, (VOL_STATE[0] - 8) / 100.0)))
                if rem <= 0:
                    label = SHUTDOWN["label"] or "Timer Mati"
                    mins = SHUTDOWN["mins"] or 30
                    SHUTDOWN["at"] = 0.0
                    _log_history(label, f"{dt.strftime('%H:%M')} • {NAME}", "Berhasil", mins)
                    subprocess.Popen(["shutdown", "/s", "/t", "0"])
                    continue
            else:
                hm = f"{dt.weekday()}-{dt.hour:02d}:{dt.minute:02d}"
                if SHUTDOWN["last_fired"] != hm:
                    for s in STATE["schedules"]:
                        if s.get("enabled") and dt.weekday() in s.get("days", []) and s["hour"] == dt.hour and s["minute"] == dt.minute:
                            SHUTDOWN["last_fired"] = hm
                            SHUTDOWN.update({"at": now + 60, "label": s["name"], "mins": 30,
                                             "fade": bool(s.get("fade", True)), "notify": bool(s.get("notify", True))})
                            break


def _volume_worker():
    v = None
    try:
        v = Volume()  # COM object lives in this thread, not in the HTTP handler threads
        VOL_STATE[0], VOL_STATE[1] = round(v.level() * 100), v.muted()
    except Exception:
        pass
    while True:
        cmd = VCMD.get()
        if v is None:
            key = cmd[0] if isinstance(cmd, tuple) else cmd
            vk = {"volup": 0xAF, "voldown": 0xAE, "mute": 0xAD}.get(key)
            if vk:
                user32.keybd_event(vk, 0, 0, 0)
                user32.keybd_event(vk, 0, 2, 0)
            continue
        try:
            if isinstance(cmd, tuple) and cmd[0] == "set":
                v.set(cmd[1])
            elif cmd == "mute":
                v.set_mute(not v.muted())
            else:
                v.set(v.level() + (0.02 if cmd == "volup" else -0.02))
            VOL_STATE[0], VOL_STATE[1] = round(v.level() * 100), v.muted()
            while not OVL.empty():
                OVL.get_nowait()
            OVL.put((v.level(), v.muted()))
        except Exception:
            pass


def _overlay():
    import tkinter as tk
    root = tk.Tk()
    root.overrideredirect(True)  # no window frame; topmost keeps it over the kiosk TV window
    root.attributes("-topmost", True)
    KEY = "#010101"  # chroma key for true rounded capsule corners on Windows
    root.attributes("-transparentcolor", KEY)
    root.attributes("-alpha", 0.0)
    w, h = 76, 300
    root.geometry(f"{w}x{h}+{screen[0] + screen[2] - w - 40}+{screen[1] + (screen[3] - h) // 2}")
    root.update_idletasks()
    # Click-through & never steal focus from fullscreen YouTube TV.
    hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
    ex = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
    user32.SetWindowLongW(hwnd, -20, ex | 0x08000020 | 0x00000080)  # NOACTIVATE | TRANSPARENT | TOOLWINDOW

    c = tk.Canvas(root, width=w, height=h, bg=KEY, highlightthickness=0)
    c.pack()

    def pill(x1, y1, x2, y2, **kw):
        r = min(x2 - x1, y2 - y1) / 2
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
               x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return c.create_polygon(pts, smooth=True, splinesteps=24, **kw)

    # Outer Apple dark glass capsule with subtle 1px catchlight rim.
    pill(1, 1, w - 1, h - 1, fill="#38383A", outline="")
    pill(2, 2, w - 2, h - 2, fill="#1C1C1E", outline="")

    # Track geometry (Control Center vertical capsule).
    tx1, tx2, ty1, ty2 = 24, 52, 54, 240
    track_h = ty2 - ty1
    pill(tx1, ty1, tx2, ty2, fill="#323236", outline="")

    # Dynamic white fill (built from rounded caps + center rect so height animates cleanly at 60fps).
    fill_top = c.create_oval(tx1, ty2 - 28, tx2, ty2, fill="#FFFFFF", outline="")
    fill_bot = c.create_oval(tx1, ty2 - 28, tx2, ty2, fill="#FFFFFF", outline="")
    fill_mid = c.create_rectangle(tx1, ty2 - 14, tx2, ty2 - 14, fill="#FFFFFF", outline="")
    sf_path = rf"{sys.path[0]}\fonts\SF-Pro.ttf"
    if os.path.exists(sf_path):
        ctypes.windll.gdi32.AddFontResourceExW(sf_path, 0x10, 0)  # FR_PRIVATE: load SF Pro for this process
    hud_font = ("SF Pro", 13, "bold") if os.path.exists(sf_path) else ("Segoe UI Semibold", 13)
    pct_txt = c.create_text(w // 2, 30, text="50", fill="#FFFFFF", font=hud_font)

    # Minimal Apple-style speaker icon at bottom.
    cy = 268
    spk_body = c.create_polygon(28, cy - 4, 33, cy - 4, 39, cy - 9, 39, cy + 9, 33, cy + 4, 28, cy + 4,
                                fill="#FFFFFF", outline="")
    w1 = c.create_arc(36, cy - 6, 45, cy + 6, start=-50, extent=100, style="arc", outline="#FFFFFF", width=2)
    w2 = c.create_arc(38, cy - 10, 50, cy + 10, start=-50, extent=100, style="arc", outline="#FFFFFF", width=2)
    slash = c.create_line(27, cy - 10, 49, cy + 10, fill="#FF453A", width=2.4, capstyle="round")

    root.withdraw()
    shown = False
    cur_lvl = target_lvl = VOL_STATE[0] / 100.0
    vel_lvl = 0.0
    cur_alpha = target_alpha = 0.0
    muted = False
    hide_at = 0.0

    def draw_level(lvl, mut):
        v = 0.0 if mut else max(0.0, min(1.0, lvl))
        fh = v * track_h
        col = "#FF453A" if mut else "#FFFFFF"
        if fh < 2:
            for item in (fill_top, fill_bot, fill_mid):
                c.itemconfigure(item, state="hidden")
        else:
            d = min(tx2 - tx1, fh)
            y_top = ty2 - fh
            c.coords(fill_bot, tx1, ty2 - d, tx2, ty2)
            c.coords(fill_top, tx1, y_top, tx2, y_top + d)
            c.coords(fill_mid, tx1, y_top + d / 2, tx2, ty2 - d / 2)
            for item in (fill_top, fill_bot, fill_mid):
                c.itemconfigure(item, fill=col, state="normal")
        c.itemconfigure(pct_txt, text="—" if mut else f"{round(v * 100)}", fill="#8E8E93" if mut else "#FFFFFF")
        c.itemconfigure(spk_body, fill="#8E8E93" if mut else "#FFFFFF")
        c.itemconfigure(w1, state="normal" if (not mut and v > 0.05) else "hidden")
        c.itemconfigure(w2, state="normal" if (not mut and v > 0.5) else "hidden")
        c.itemconfigure(slash, state="normal" if mut else "hidden")

    def tick():
        nonlocal shown, cur_lvl, target_lvl, vel_lvl, cur_alpha, target_alpha, muted, hide_at
        now = time.time()
        got = False
        try:
            while True:
                target_lvl, muted = OVL.get_nowait()
                got = True
        except queue.Empty:
            pass

        if got:
            root.geometry(f"{w}x{h}+{screen[0] + screen[2] - w - 40}+{screen[1] + (screen[3] - h) // 2}")
            if not shown:
                cur_lvl = 0.0 if muted else target_lvl
                vel_lvl = 0.0
                root.deiconify()
                root.lift()
                shown = True
            target_alpha = 0.94
            hide_at = now + 1.55

        if shown:
            if now >= hide_at:
                target_alpha = 0.0
            # Critically damped spring for volume fill (Apple response ~0.22s).
            dt = 0.016
            omega = 28.0
            tgt = 0.0 if muted else target_lvl
            acc = -omega * omega * (cur_lvl - tgt) - 2.0 * omega * vel_lvl
            vel_lvl += acc * dt
            cur_lvl += vel_lvl * dt
            if abs(cur_lvl - tgt) < 0.001 and abs(vel_lvl) < 0.005:
                cur_lvl, vel_lvl = tgt, 0.0
            # Interruptible alpha fade in/out.
            cur_alpha += (target_alpha - cur_alpha) * (0.38 if target_alpha > cur_alpha else 0.18)
            if target_alpha == 0.0 and cur_alpha < 0.02:
                cur_alpha = 0.0
                root.attributes("-alpha", 0.0)
                root.withdraw()
                shown = False
            else:
                draw_level(cur_lvl, muted)
                root.attributes("-alpha", cur_alpha)

        root.after(16 if shown else 50, tick)

    root.after(50, tick)
    root.mainloop()


def start_volume():
    threading.Thread(target=_volume_worker, daemon=True).start()
    threading.Thread(target=_overlay, daemon=True).start()
    threading.Thread(target=_scheduler, daemon=True).start()


def press(name):
    if name in ("volup", "voldown", "mute"):
        VCMD.put(name)
        return
    vk, needs_focus = KEYS[name]
    if needs_focus:
        focus_tv()
    ext = 1 if 0x25 <= vk <= 0x28 else 0
    user32.keybd_event(vk, 0, ext, 0)
    user32.keybd_event(vk, 0, ext | 2, 0)


class Dial(BaseHTTPRequestHandler):
    def reply(self, code, body=b"", headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

    def _guarded(self):
        # Custom header forces a CORS preflight we never answer, so other websites can't trigger PC actions.
        return self.headers.get("X-Remote") == "1"

    def do_GET(self):
        if self.path in ("/", "/remote"):
            with open(rf"{sys.path[0]}\remote.html", "rb") as f:
                self.reply(200, f.read(), {"Content-Type": "text/html; charset=utf-8"})
        elif self.path == "/fonts/SF-Pro.ttf":
            fp = rf"{sys.path[0]}\fonts\SF-Pro.ttf"
            if os.path.exists(fp):
                with open(fp, "rb") as f:
                    self.reply(200, f.read(), {"Content-Type": "font/ttf", "Cache-Control": "public, max-age=31536000, immutable"})
            else:
                self.reply(404)
        elif self.path == "/state":
            mons = monitors()
            with STATE_LOCK:
                rem = max(0, int(SHUTDOWN["at"] - time.time())) if SHUTDOWN["at"] > 0 else 0
                payload = {
                    "tv_name": NAME, "ip": IP, "port": PORT, "running": running(),
                    "mode": "web" if "youtube.com/tv" not in mode_url else "tv",
                    "screen_idx": screen_idx,
                    "monitors": [{"index": i, "w": m[2], "h": m[3], "primary": m[4]} for i, m in enumerate(mons)],
                    "volume": VOL_STATE[0], "muted": VOL_STATE[1],
                    "shutdown": {"active": SHUTDOWN["at"] > 0, "remaining": rem, "at": SHUTDOWN["at"],
                                 "label": SHUTDOWN["label"], "fade": SHUTDOWN["fade"], "notify": SHUTDOWN["notify"]},
                    "schedules": STATE["schedules"], "history": STATE["history"],
                    "saved_mins": STATE["saved_mins"], "searches": STATE["searches"],
                    "settings": STATE["settings"],
                }
            self.reply(200, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json; charset=utf-8"})
        elif self.path == "/dd.xml":
            xml = (f'<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0">'
                   f'<specVersion><major>1</major><minor>0</minor></specVersion><device>'
                   f'<deviceType>urn:dial-multiscreen-org:device:dial:1</deviceType>'
                   f'<friendlyName>{escape(NAME)}</friendlyName><manufacturer>yt-tv</manufacturer>'
                   f'<modelName>PC</modelName><UDN>uuid:{UUID}</UDN></device></root>')
            self.reply(200, xml.encode(), {"Content-Type": "text/xml", "Application-URL": f"{BASE}/apps/"})
        elif self.path.rstrip("/") == "/apps/YouTube":
            state = "running" if running() else "stopped"
            xml = ('<?xml version="1.0" encoding="UTF-8"?>'
                   '<service xmlns="urn:dial-multiscreen-org:schemas:dial" dialVer="2.1">'
                   f'<name>YouTube</name><options allowStop="true"/><state>{state}</state>'
                   + ('<link rel="run" href="run"/>' if state == "running" else "") + '</service>')
            self.reply(200, xml.encode(), {"Content-Type": "text/xml"})
        else:
            self.reply(404)

    def do_POST(self):
        global NAME, screen, screen_idx
        if self.path.startswith("/key/"):
            name = self.path[5:]
            if name not in KEYS or not self._guarded():
                return self.reply(400)
            if not self.server.dry_run:
                press(name)
            return self.reply(204)
        if self.path == "/type":
            if not self._guarded():
                return self.reply(400)
            try:
                data = self._json_body()
                text = str(data.get("text", ""))[:200]
                submit = bool(data.get("submit", True))
            except Exception:
                return self.reply(400)
            if not self.server.dry_run and text:
                type_text(text, submit=submit)
                with STATE_LOCK:
                    STATE["searches"] = [text] + [s for s in STATE["searches"] if s != text]
                    STATE["searches"] = STATE["searches"][:8]
                    _save_state()
            return self.reply(204)
        if self.path == "/mouse":
            if not self._guarded():
                return self.reply(400)
            try:
                data = self._json_body()
                act = data.get("action")
                if act not in ("move", "click", "rclick", "scroll"):
                    raise ValueError
            except Exception:
                return self.reply(400)
            if not self.server.dry_run:
                mouse_action(act, data.get("dx", 0), data.get("dy", 0))
            return self.reply(204)
        if self.path.startswith("/volume/"):
            if not self._guarded():
                return self.reply(400)
            try:
                pct = int(self.path[8:])
                if not 0 <= pct <= 100:
                    raise ValueError
            except ValueError:
                return self.reply(400)
            if not self.server.dry_run:
                VOL_STATE[0] = pct  # update immediately so phone slider doesn't snap back
                VCMD.put(("set", pct / 100.0))
            return self.reply(204)
        if self.path.startswith("/monitor/"):
            if not self._guarded():
                return self.reply(400)
            mons = monitors()
            try:
                idx = int(self.path[9:])
                if not 0 <= idx < len(mons):
                    raise ValueError
            except ValueError:
                return self.reply(400)
            if not self.server.dry_run:
                screen_idx = idx
                screen = mons[idx][:4]
                with STATE_LOCK:
                    STATE["screen_idx"] = idx
                    _save_state()
                launch()
            return self.reply(204)
        if self.path.startswith("/tv/"):
            if not self._guarded():
                return self.reply(400)
            act = self.path[4:]
            if act == "rename":
                try:
                    new_name = str(self._json_body().get("name", "")).strip()[:40]
                    if not new_name:
                        raise ValueError
                except Exception:
                    return self.reply(400)
                if not self.server.dry_run:
                    NAME = new_name
                    with STATE_LOCK:
                        STATE["tv_name"] = new_name
                        _save_state()
                return self.reply(204)
            if act in ("launch", "refresh"):
                if not self.server.dry_run:
                    launch(target_url="https://www.youtube.com/tv")
                return self.reply(204)
            if act == "web":
                if not self.server.dry_run:
                    launch(target_url="https://www.youtube.com")
                return self.reply(204)
            if act == "stop":
                if not self.server.dry_run:
                    stop()
                return self.reply(204)
            return self.reply(404)
        if self.path == "/schedules":
            if not self._guarded():
                return self.reply(400)
            try:
                data = self._json_body()
                op = data.get("op")
                with STATE_LOCK:
                    if op == "add":
                        h, m = int(data["hour"]), int(data["minute"])
                        if not (0 <= h <= 23 and 0 <= m <= 59):
                            raise ValueError
                        item = {
                            "id": str(uuid.uuid4())[:8],
                            "name": str(data.get("name") or "Jadwal Mati")[:40],
                            "hour": h, "minute": m,
                            "days": [int(d) for d in data.get("days", []) if 0 <= int(d) <= 6],
                            "enabled": True,
                            "fade": bool(data.get("fade", True)),
                            "notify": bool(data.get("notify", True)),
                        }
                        if not self.server.dry_run:
                            STATE["schedules"].insert(0, item)
                            _save_state()
                    elif op == "toggle":
                        sid = str(data.get("id"))
                        for s in STATE["schedules"]:
                            if s["id"] == sid:
                                s["enabled"] = bool(data.get("enabled", not s["enabled"]))
                        if not self.server.dry_run:
                            _save_state()
                    elif op == "delete":
                        sid = str(data.get("id"))
                        if not self.server.dry_run:
                            STATE["schedules"] = [s for s in STATE["schedules"] if s["id"] != sid]
                            _save_state()
                    else:
                        raise ValueError
            except Exception:
                return self.reply(400)
            return self.reply(204)
        if self.path == "/settings":
            if not self._guarded():
                return self.reply(400)
            try:
                data = self._json_body()
                if not self.server.dry_run:
                    with STATE_LOCK:
                        for k in DEFAULT_STATE["settings"]:
                            if k in data:
                                STATE["settings"][k] = bool(data[k])
                        _save_state()
            except Exception:
                return self.reply(400)
            return self.reply(204)
        if self.path.startswith("/power/"):
            action = self.path[7:]
            if not self._guarded():
                return self.reply(400)
            try:
                if action == "off":
                    if not self.server.dry_run:
                        with STATE_LOCK:
                            _log_history("Matikan Langsung", f"{datetime.datetime.now().strftime('%H:%M')} • {NAME}", "Berhasil", 0)
                        subprocess.Popen(["shutdown", "/s", "/t", "0"])
                    return self.reply(204)
                if action == "cancel":
                    if self.server.dry_run:
                        return self.reply(204)
                    with STATE_LOCK:
                        had = SHUTDOWN["at"] > 0
                        lbl = SHUTDOWN["label"] or "Timer Mati"
                        SHUTDOWN["at"] = 0.0
                        if had:
                            _log_history(lbl, f"Dibatalkan • {NAME}", "Dilewati", 0)
                    os_ok = subprocess.run(["shutdown", "/a"], capture_output=True).returncode == 0
                    return self.reply(204 if (had or os_ok) else 409)
                if action.startswith("in/"):
                    mins = int(action[3:])
                    if not 1 <= mins <= 1440:
                        raise ValueError
                    if not self.server.dry_run:
                        with STATE_LOCK:
                            SHUTDOWN.update({"at": time.time() + mins * 60, "label": f"Timer Cepat • {mins} mnt",
                                             "mins": mins, "fade": True, "notify": True})
                    return self.reply(204)
                if action.startswith("extend/"):
                    mins = int(action[7:])
                    if not 1 <= mins <= 120:
                        raise ValueError
                    if not self.server.dry_run:
                        with STATE_LOCK:
                            if SHUTDOWN["at"] <= 0:
                                return self.reply(409)
                            SHUTDOWN["at"] += mins * 60
                            SHUTDOWN["mins"] += mins
                    return self.reply(204)
                return self.reply(404)
            except ValueError:
                return self.reply(400)
        if self.path.rstrip("/") != "/apps/YouTube":
            return self.reply(404)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode(errors="ignore")
        print(f"  {_T}●{_R} {_W}HP terhubung via Cast{_R} {_D}({body[:50]}){_R}")
        if not self.server.dry_run:
            launch(body.strip())
        self.reply(201, headers={"Location": f"{BASE}/apps/YouTube/run"})

    def do_DELETE(self):
        if self.path.rstrip("/") == "/apps/YouTube/run":
            stop()
            return self.reply(200)
        self.reply(404)

    def log_message(self, *a):
        pass


def ssdp():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # share 1900 with Windows SSDP service
    sock.bind(("", 1900))
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                    struct.pack("4s4s", socket.inet_aton("239.255.255.250"), socket.inet_aton(IP)))
    resp = (f"HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=1800\r\nEXT:\r\nLOCATION: {BASE}/dd.xml\r\n"
            f"SERVER: Windows UPnP/1.1 yt-tv/1.0\r\nST: {ST}\r\nUSN: uuid:{UUID}::{ST}\r\n\r\n").encode()
    while True:
        data, addr = sock.recvfrom(2048)
        if b"M-SEARCH" in data and (ST.encode() in data or b"ssdp:all" in data):
            sock.sendto(resp, addr)


def serve(dry_run=False):
    ThreadingHTTPServer.allow_reuse_address = False  # on Windows reuse would let two copies share the port silently
    srv = ThreadingHTTPServer(("", PORT), Dial)
    srv.dry_run = dry_run
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def selftest():
    global PORT, BASE
    PORT, BASE = 8009, f"http://{IP}:8009"  # don't collide with a running copy
    srv = serve(dry_run=True)
    get = lambda p: urllib.request.urlopen(BASE + p, timeout=3)
    r = get("/dd.xml")
    assert r.headers["Application-URL"] == f"{BASE}/apps/" and b"dial:1" in r.read()
    assert b"<state>stopped</state>" in get("/apps/YouTube").read()
    req = urllib.request.Request(BASE + "/apps/YouTube", data=b"pairingCode=abc", method="POST")
    r = urllib.request.urlopen(req, timeout=3)
    assert r.status == 201 and r.headers["Location"].endswith("/apps/YouTube/run")
    assert b"TV Remote" in get("/").read()
    key = lambda k, h: urllib.request.urlopen(urllib.request.Request(BASE + "/key/" + k, method="POST", headers=h), timeout=3).status
    assert key("ok", {"X-Remote": "1"}) == 204
    for bad, h in (("ok", {}), ("rm-rf", {"X-Remote": "1"})):
        try:
            key(bad, h)
            raise AssertionError("bad key request accepted")
        except urllib.error.HTTPError as e:
            assert e.code == 400
    power = lambda p, h={"X-Remote": "1"}: urllib.request.urlopen(
        urllib.request.Request(BASE + "/power/" + p, method="POST", headers=h), timeout=3).status
    assert power("in/30") == 204 and power("cancel") == 204  # dry_run: nothing actually runs
    assert json.loads(get("/state").read())["tv_name"] == NAME
    post = lambda p, d=None, h={"X-Remote": "1"}: urllib.request.urlopen(urllib.request.Request(
        BASE + p, data=None if d is None else json.dumps(d).encode(), method="POST",
        headers={**h, "Content-Type": "application/json"}), timeout=3).status
    assert post("/type", {"text": "halo"}) == 204
    assert post("/mouse", {"action": "click"}) == 204
    assert post("/volume/50") == 204
    assert post("/monitor/0") == 204
    assert post("/tv/rename", {"name": "Ruang TV"}) == 204
    assert post("/schedules", {"op": "add", "hour": 22, "minute": 30, "days": [0, 1]}) == 204
    assert post("/settings", {"dark": True}) == 204
    for bad, h in (("off", {}), ("in/0", {"X-Remote": "1"}), ("nuke", {"X-Remote": "1"})):
        try:
            power(bad, h)
            raise AssertionError("bad power request accepted")
        except urllib.error.HTTPError as e:
            assert e.code in (400, 404)
    srv.shutdown()
    assert monitors() and all(m[2] > 0 for m in monitors())
    assert 0 <= Volume().level() <= 1
    print("selftest OK")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit()
    _init_cli()
    _print_banner()
    default_name = STATE.get("tv_name") or NAME
    NAME = input(f"  {_O}?{_R} {_B}{_W}Nama TV{_R} {_D}[{default_name}]{_R}: ").strip() or default_name
    print()
    screen = pick_monitor()
    with STATE_LOCK:
        STATE["tv_name"] = NAME
        STATE["screen_idx"] = screen_idx
        _save_state()
    start_volume()
    try:
        serve()
    except OSError:
        print(f"  {_O}!{_R} {_W}Port {PORT} sudah dipakai aplikasi lain.{_R}\n")
        sys.exit(1)
    launch()  # open the TV screen now too, so "Link with TV code" also works
    _print_dashboard()
    try:
        ssdp()
    except KeyboardInterrupt:
        print(f"\n  {_D}Menutup TaktilTV...{_R}")
        stop()
