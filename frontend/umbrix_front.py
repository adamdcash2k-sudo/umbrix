#!/usr/bin/env python3
"""Umbrix Front — fast desktop front end, provider-agnostic planner, gated local hands.

Stdlib only. Planner = any OpenAI-compatible /chat/completions endpoint
(Groq default, Gemini/OpenRouter/Cerebras/local Bionic/mock presets).
The model only *proposes* JSON actions; this process validates every action
against a fixed allowlist before anything touches the desktop.
Gates: dry-run default, LIVE typed per task, destructive steps ask yes,
screenshot consent per task, Esc / STOP halts. API key: env var or
Windows DPAPI blob — never plaintext, never in chat, never in this repo.
"""
import argparse, base64, ctypes, json, os, re, subprocess, sys, threading, time
import urllib.request, urllib.error
from pathlib import Path

APP = "Umbrix Front"
VERSION = "0.1.0"
CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home())) / "UmbrixFront" if os.name == "nt" \
    else Path.home() / ".config" / "umbrix-front"
CONFIG_FILE = CONFIG_DIR / "config.json"
KEY_FILE = CONFIG_DIR / "key.dpapi"

PROVIDERS = {
    "groq":       {"label": "Groq (recommended, free)", "base": "https://api.groq.com/openai/v1",
                   "model": "qwen/qwen3.8-27b", "vision": True, "key_env": "GROQ_API_KEY"},
    "gemini":     {"label": "Gemini (free, trains on prompts)", "base": "https://generativelanguage.googleapis.com/v1beta/openai",
                   "model": "gemini-3.5-flash-lite", "vision": True, "key_env": "GEMINI_API_KEY"},
    "openrouter": {"label": "OpenRouter :free", "base": "https://openrouter.ai/api/v1",
                   "model": "nvidia/nemotron-3.5-super-vl:free", "vision": True, "key_env": "OPENROUTER_API_KEY"},
    "cerebras":   {"label": "Cerebras (trial credit, card req.)", "base": "https://api.cerebras.ai/v1",
                   "model": "qwen-3.8-27b", "vision": True, "key_env": "CEREBRAS_API_KEY"},
    "local":      {"label": "Local Bionic (text only, private)", "base": "http://127.0.0.1:1234/v1",
                   "model": "qwen2.5-coder-7b-instruct", "vision": False, "key_env": ""},
    "mock":       {"label": "Mock (offline test, no key)", "base": "", "model": "mock",
                   "vision": False, "key_env": ""},
}

OPEN_ALLOWLIST = {  # name -> candidate paths / shell target, no arbitrary executables
    "notepad": ["notepad.exe"], "calculator": ["calc.exe"], "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"], "chrome": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                                              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
    "edge": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"],
    "reaper": [r"E:\Program Files\reaper.exe", r"C:\Program Files\REAPER\reaper.exe"],
    "documents": ["__folder__:Documents"], "desktop": ["__folder__:Desktop"],
    "downloads": ["__folder__:Downloads"], "pictures": ["__folder__:Pictures"],
    "music": ["__folder__:Music"],
}
HOTKEY_ALLOW = {"enter", "tab", "esc", "space", "backspace", "delete", "home", "end",
                "pageup", "pagedown", "up", "down", "left", "right",
                "ctrl+c", "ctrl+v", "ctrl+x", "ctrl+a", "ctrl+s", "ctrl+z", "ctrl+f",
                "alt+tab", "alt+f4", "ctrl+shift+esc", "win+d", "win+e", "win+r"}
DESTRUCTIVE_KEYS = {"alt+f4", "delete", "ctrl+x"}
MAX_ACTIONS, MAX_STEPS, MAX_TYPE = 8, 6, 2000

SYSTEM = """You are Umbrix, Adam's desktop agent planner. Reply with ONLY one JSON object:
{"say":"short line to Adam","done":false,"actions":[{"type":"open_app","app":"notepad"}]}
Action types: open_app{app: notepad|calculator|paint|explorer|chrome|edge|reaper|documents|desktop|downloads|pictures|music},
click{x,y} coordinates 0-1000 across the screenshot, double_click{x,y}, type{text}, key{keys: e.g. enter, ctrl+s, alt+f4},
wait{seconds<=5}, done{}. Max 8 actions. Prefer open_app over clicking icons. Never propose shell commands,
URLs, file paths, sends, purchases, publishing, deleting, or account changes; if asked, say so and return no actions.
If the task is complete or needs Adam, set done=true with empty actions. Coordinates must target visible elements only."""


# ---------- config & key (DPAPI) ----------
def load_config():
    cfg = {"provider": "groq", "base": PROVIDERS["groq"]["base"], "model": PROVIDERS["groq"]["model"]}
    try:
        cfg.update(json.loads(CONFIG_FILE.read_text()))
    except Exception:
        pass
    return cfg

def save_config(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    safe = {k: v for k, v in cfg.items() if "key" not in k.lower()}
    CONFIG_FILE.write_text(json.dumps(safe, indent=2))

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]

def _dpapi(data: bytes, protect: bool):
    if os.name != "nt":
        raise RuntimeError("DPAPI is Windows-only; use the provider env var instead")
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    buf = ctypes.create_string_buffer(data, len(data))
    src, dst = _Blob(len(data), buf), _Blob()
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(dst)):
        raise RuntimeError("DPAPI failed")
    out = ctypes.string_at(dst.pbData, dst.cbData)
    ctypes.windll.kernel32.LocalFree(dst.pbData)
    return out

def save_key(key: str):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    KEY_FILE.write_bytes(_dpapi(key.encode(), True))

def load_key(provider: str) -> str:
    env = PROVIDERS.get(provider, {}).get("key_env", "")
    if env and os.environ.get(env):
        return os.environ[env]
    if os.environ.get("UMBRIX_API_KEY"):
        return os.environ["UMBRIX_API_KEY"]
    try:
        return _dpapi(KEY_FILE.read_bytes(), False).decode()
    except Exception:
        return ""

def clear_key():
    try:
        KEY_FILE.unlink()
    except FileNotFoundError:
        pass


# ---------- planner ----------
def parse_plan(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"say": text[:500], "done": True, "actions": []}
    try:
        plan = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"say": text[:500], "done": True, "actions": []}
    if not isinstance(plan, dict):
        return {"say": "", "done": True, "actions": []}
    plan["say"] = str(plan.get("say", ""))[:500]
    plan["done"] = bool(plan.get("done", False))
    plan["actions"] = plan.get("actions") if isinstance(plan.get("actions"), list) else []
    return plan

def validate_actions(actions) -> list:
    """Return cleaned actions or raise ValueError. The model gets no say past this."""
    if not isinstance(actions, list) or len(actions) > MAX_ACTIONS:
        raise ValueError(f"actions must be a list of at most {MAX_ACTIONS}")
    out = []
    for a in actions:
        if not isinstance(a, dict):
            raise ValueError("action is not an object")
        t = a.get("type")
        if t == "open_app":
            app = str(a.get("app", "")).lower().strip()
            if app not in OPEN_ALLOWLIST:
                raise ValueError(f"open_app not allowlisted: {app!r}")
            out.append({"type": t, "app": app})
        elif t in ("click", "double_click"):
            x, y = a.get("x"), a.get("y")
            if not all(isinstance(v, (int, float)) and 0 <= v <= 1000 for v in (x, y)):
                raise ValueError("click coordinates must be 0-1000")
            out.append({"type": t, "x": float(x), "y": float(y)})
        elif t == "type":
            txt = str(a.get("text", ""))
            if not txt or len(txt) > MAX_TYPE:
                raise ValueError("type text empty or too long")
            out.append({"type": t, "text": txt})
        elif t == "key":
            keys = str(a.get("keys", "")).lower().strip()
            if keys not in HOTKEY_ALLOW:
                raise ValueError(f"key not allowlisted: {keys!r}")
            out.append({"type": t, "keys": keys})
        elif t == "wait":
            s = a.get("seconds", 1)
            if not isinstance(s, (int, float)) or not 0 <= s <= 5:
                raise ValueError("wait must be 0-5 seconds")
            out.append({"type": t, "seconds": float(s)})
        elif t == "done":
            out.append({"type": t})
        else:
            raise ValueError(f"unknown action type: {t!r}")
    return out

def is_destructive(a) -> bool:
    return (a["type"] == "key" and a["keys"] in DESTRUCTIVE_KEYS) or \
           (a["type"] == "type" and any(w in a["text"].lower() for w in ("delete", "format ")))

def mock_plan(task: str) -> dict:
    t = task.lower()
    for app in OPEN_ALLOWLIST:
        if f"open {app}" in t:
            acts = [{"type": "open_app", "app": app}]
            m = re.search(r"type[: ]+(.+)$", task, re.I)
            if m and app == "notepad":
                acts += [{"type": "wait", "seconds": 1}, {"type": "type", "text": m.group(1).strip()}]
            return {"say": f"Mock plan: open {app}.", "done": False, "actions": acts}
    if "what can you do" in t:
        return {"say": "Mock Umbrix: I can open allowlisted apps, click, and type — gated by LIVE/yes. "
                       "Add a Groq key for real vision planning.", "done": True, "actions": []}
    return {"say": "Mock planner only understands 'open <app>' / 'open notepad, type <text>'. "
                   "Pick Groq + key for real tasks.", "done": True, "actions": []}

def call_planner(cfg, task, history, screenshot_b64=None, timeout=60):
    provider = cfg["provider"]
    if provider == "mock":
        return mock_plan(task)
    key = load_key(provider)
    if provider != "local" and not key:
        raise RuntimeError(f"No API key saved. Use 'API key…' (DPAPI) or set {PROVIDERS[provider]['key_env']}.")
    user = [{"type": "text", "text": f"Task: {task}\nHistory: {json.dumps(history[-6:])}"}]
    if screenshot_b64 and PROVIDERS[provider]["vision"]:
        user.append({"type": "image_url",
                     "image_url": {"url": f"data:image/jpeg;base64,{screenshot_b64}"}})
    body = json.dumps({"model": cfg["model"], "temperature": 0.1, "max_tokens": 512,
                       "messages": [{"role": "system", "content": SYSTEM},
                                    {"role": "user", "content": user}]}).encode()
    req = urllib.request.Request(cfg["base"].rstrip("/") + "/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 **({"Authorization": f"Bearer {key}"} if key else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Planner HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    return parse_plan(data["choices"][0]["message"]["content"])


# ---------- screenshot (Windows, .NET via PowerShell, resized JPEG) ----------
def screenshot_b64(max_w=1280) -> str:
    if os.name != "nt":
        raise RuntimeError("Screenshot capture is Windows-only in v0.1")
    out = Path(os.environ.get("TEMP", ".")) / "umbrix-shot.jpg"
    ps = f"""
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bmp=New-Object System.Drawing.Bitmap($b.Width,$b.Height)
$g=[System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size)
$w=[Math]::Min({max_w},$b.Width); $h=[int]($b.Height*$w/$b.Width)
$small=New-Object System.Drawing.Bitmap($bmp,$w,$h)
$small.Save('{out}',[System.Drawing.Imaging.ImageFormat]::Jpeg)
"""
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   check=True, capture_output=True, timeout=30,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    data = out.read_bytes()
    out.unlink(missing_ok=True)
    return base64.b64encode(data).decode()


# ---------- executor (Windows SendInput / mouse_event, allowlist only) ----------
VK = {"enter": 0x0D, "tab": 0x09, "esc": 0x1B, "space": 0x20, "backspace": 0x08,
      "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
      "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
      "ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B,
      **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz"}}

class Executor:
    def __init__(self, log, confirm):
        self.log, self.confirm = log, confirm
        self.stop = threading.Event()

    def _check_stop(self):
        if self.stop.is_set():
            raise InterruptedError("Stopped by Adam (Esc/STOP)")

    def run(self, actions, live: bool):
        for a in validate_actions(actions):
            self._check_stop()
            label = json.dumps(a)
            if not live:
                self.log(f"  dry-run, would: {label}")
                continue
            if is_destructive(a) and not self.confirm(f"Umbrix wants to: {label}\nAllow it?"):
                self.log(f"  refused by Adam: {label}")
                continue
            self.log(f"  doing: {label}")
            self._do(a)
            time.sleep(0.35)

    def _do(self, a):
        if os.name != "nt":
            raise RuntimeError("Executor is Windows-only")
        t = a["type"]
        if t == "done":
            return
        if t == "wait":
            for _ in range(int(a["seconds"] * 10)):
                self._check_stop(); time.sleep(0.1)
        elif t == "open_app":
            self._open(a["app"])
        elif t in ("click", "double_click"):
            u = ctypes.windll.user32
            w, h = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
            u.SetCursorPos(int(a["x"] / 1000 * w), int(a["y"] / 1000 * h))
            for _ in range(2 if t == "double_click" else 1):
                u.mouse_event(0x0002, 0, 0, 0, 0); u.mouse_event(0x0004, 0, 0, 0, 0)
                time.sleep(0.12)
        elif t == "type":
            for ch in a["text"]:
                self._check_stop()
                self._unicode(ch)
        elif t == "key":
            parts = a["keys"].split("+")
            u = ctypes.windll.user32
            for p in parts:
                u.keybd_event(VK[p], 0, 0, 0)
            for p in reversed(parts):
                u.keybd_event(VK[p], 0, 2, 0)

    def _unicode(self, ch):
        class KI(ctypes.Structure):
            _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                        ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]
        class IN(ctypes.Structure):
            _fields_ = [("type", ctypes.c_ulong), ("ki", KI), ("pad", ctypes.c_ubyte * 8)]
        for flags in (0x0004, 0x0004 | 0x0002):  # UNICODE, UNICODE|KEYUP
            inp = IN(1, KI(0, ord(ch), flags, 0, None))
            ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))

    def _open(self, app):
        for cand in OPEN_ALLOWLIST[app]:
            if cand.startswith("__folder__:"):
                path = Path.home() / cand.split(":", 1)[1]
                subprocess.Popen(["explorer.exe", str(path)])
                return
            if "\\" in cand and not Path(cand).exists():
                continue
            subprocess.Popen([cand])  # fixed allowlist target, no shell
            return
        raise RuntimeError(f"{app} not found at allowlisted paths")


def run_task(cfg, task, live, shot_consent, log, confirm, executor):
    """Planner loop: propose -> validate -> gated execute -> (re-see) -> repeat."""
    history = []
    for step in range(1, MAX_STEPS + 1):
        executor._check_stop()
        shot = None
        if shot_consent and PROVIDERS[cfg["provider"]]["vision"]:
            log("Screenshot taken (your per-task consent) — sending to planner…")
            shot = screenshot_b64()
        plan = call_planner(cfg, task, history, shot)
        if plan["say"]:
            log(f"◈ {plan['say']}")
        actions = validate_actions(plan["actions"])
        history.append({"step": step, "say": plan["say"], "actions": actions})
        if actions:
            executor.run(actions, live)
        if plan["done"] or not actions:
            log("Done." if plan["done"] else "No actions proposed — stopping.")
            return history
        if not live:
            log("Dry-run: plan shown, nothing clicked. Tick LIVE + type LIVE to act.")
            return history
    log(f"Stopped after {MAX_STEPS} steps (safety cap).")
    return history


# ---------- GUI ----------
def gui():
    import tkinter as tk
    from tkinter import messagebox, simpledialog, ttk
    cfg = load_config()
    root = tk.Tk(); root.title("◈ UMBRIX"); root.geometry("760x640")
    root.configure(bg="#0a0a12")
    style = ttk.Style(root); style.theme_use("clam")
    style.configure(".", background="#0a0a12", foreground="#e8e0f0", fieldbackground="#16121f")
    style.configure("TButton", background="#241a38", foreground="#e8e0f0", padding=6)
    tk.Label(root, text="◈ UMBRIX", font=("Georgia", 26, "bold"), fg="#c9a8ff", bg="#0a0a12").pack(pady=(12, 0))
    tk.Label(root, text="Fast brain, gated hands. Dry-run until you say LIVE.",
             fg="#8f86a8", bg="#0a0a12").pack()

    top = tk.Frame(root, bg="#0a0a12"); top.pack(fill="x", padx=14, pady=8)
    prov = tk.StringVar(value=cfg["provider"])
    ttk.Combobox(top, textvariable=prov, state="readonly", width=34,
                 values=list(PROVIDERS)).pack(side="left")
    model = tk.StringVar(value=cfg["model"])
    ttk.Entry(top, textvariable=model, width=34).pack(side="left", padx=6)
    base = tk.StringVar(value=cfg["base"])

    def on_provider(*_):
        p = PROVIDERS[prov.get()]
        base.set(p["base"]); model.set(p["model"])
        log(f"Provider: {p['label']} — model {p['model']}"
            + ("" if prov.get() in ("mock", "local") or load_key(prov.get())
               else " — no key saved yet (API key…)"))
    prov.trace_add("write", on_provider)

    logbox = tk.Text(root, height=18, bg="#100c1a", fg="#e8e0f0", wrap="word",
                     font=("Consolas", 11), state="disabled")
    logbox.pack(fill="both", expand=True, padx=14)
    def log(msg):
        root.after(0, lambda: (logbox.configure(state="normal"),
                               logbox.insert("end", str(msg) + "\n"),
                               logbox.see("end"), logbox.configure(state="disabled")))

    def confirm(msg):  # destructive yes-gate, from worker thread
        ev, ans = threading.Event(), {}
        def ask():
            ans["v"] = messagebox.askyesno("Umbrix — allow?", msg + "\n\nYes = do it. No = skip.")
            ev.set()
        root.after(0, ask); ev.wait(120)
        return bool(ans.get("v"))

    executor = Executor(log, confirm)
    shot_var, live_var = tk.BooleanVar(value=False), tk.BooleanVar(value=False)
    gates = tk.Frame(root, bg="#0a0a12"); gates.pack(fill="x", padx=14, pady=6)
    tk.Checkbutton(gates, text="Screenshot consent (this task only)", variable=shot_var,
                   bg="#0a0a12", fg="#e8e0f0", selectcolor="#241a38").pack(side="left")
    tk.Checkbutton(gates, text="LIVE (real clicks/typing)", variable=live_var,
                   bg="#0a0a12", fg="#ff9db0", selectcolor="#241a38").pack(side="left", padx=12)
    ttk.Button(gates, text="STOP (Esc)", command=executor.stop.set).pack(side="right")

    entry = ttk.Entry(root, font=("Segoe UI", 13)); entry.pack(fill="x", padx=14, pady=4)
    entry.insert(0, "open notepad")

    def key_dialog():
        k = simpledialog.askstring("API key", "Paste key — stored DPAPI-encrypted on this PC only.\n"
                                   "Never paste it in chat.", show="•", parent=root)
        if k:
            try:
                save_key(k.strip()); log("Key saved (DPAPI). It never leaves this machine except to the provider.")
            except Exception as e:
                messagebox.showerror("Key", str(e))

    def go():
        task = entry.get().strip()
        if not task:
            return
        live = live_var.get()
        if live:
            typed = simpledialog.askstring("LIVE gate", "Type LIVE to let Umbrix click/type for real:",
                                           parent=root)
            if typed != "LIVE":
                log("LIVE not confirmed — running dry-run."); live = False
        cfg.update(provider=prov.get(), base=base.get(), model=model.get())
        save_config(cfg)
        executor.stop.clear()
        consent = shot_var.get(); shot_var.set(False)  # consent is per task, then gone
        log(f"\nYou: {task}  [{'LIVE' if live else 'dry-run'}"
            f"{', screenshot consented' if consent else ', no screenshot'}]")
        def work():
            try:
                run_task(cfg, task, live, consent, log, confirm, executor)
            except Exception as e:
                log(f"Stopped: {e}")
        threading.Thread(target=work, daemon=True).start()

    btns = tk.Frame(root, bg="#0a0a12"); btns.pack(fill="x", padx=14, pady=8)
    ttk.Button(btns, text="Send task", command=go).pack(side="left")
    ttk.Button(btns, text="API key…", command=key_dialog).pack(side="left", padx=6)
    ttk.Button(btns, text="Clear key", command=lambda: (clear_key(), log("Saved key cleared."))).pack(side="left")
    tk.Label(root, text="Esc = stop · destructive steps ask yes · allowlist only · no sends/spend/publishing",
             fg="#8f86a8", bg="#0a0a12").pack(pady=4)
    root.bind("<Escape>", lambda e: executor.stop.set())
    entry.bind("<Return>", lambda e: go())
    # global double-Esc watcher (Windows)
    def esc_watch():
        if os.name != "nt":
            return
        last = 0
        while True:
            if ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000:
                now = time.time()
                if now - last < 1.0:
                    executor.stop.set(); log("Esc twice — stopped.")
                last = now
                time.sleep(0.3)
            time.sleep(0.05)
    threading.Thread(target=esc_watch, daemon=True).start()
    on_provider()
    log("Ready. Mock works now; Groq key unlocks real vision planning (see README).")
    entry.focus_set()
    root.mainloop()


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=APP)
    ap.add_argument("--self-test", action="store_true", help="offline mock + validation test")
    ap.add_argument("--mock-task", help="run one mock task dry-run and print the plan")
    ap.add_argument("--provider-check", choices=list(PROVIDERS),
                    help="GET /models on a provider (local Bionic needs no key)")
    a = ap.parse_args()
    if a.self_test:
        plan = mock_plan("open notepad, type hello knightmare")
        acts = validate_actions(plan["actions"])
        for bad in ([{"type": "open_app", "app": "cmd"}], [{"type": "key", "keys": "ctrl+alt+delete"}],
                    [{"type": "click", "x": 2000, "y": 0}], [{"type": "shell", "cmd": "x"}]):
            try:
                validate_actions(bad); print("FAIL: accepted", bad); return 1
            except ValueError:
                pass
        print(f"self-test OK {VERSION}: mock actions={acts}")
        return 0
    if a.mock_task:
        cfg = {"provider": "mock", "base": "", "model": "mock"}
        ex = Executor(print, lambda m: False)
        run_task(cfg, a.mock_task, live=False, shot_consent=False,
                 log=print, confirm=lambda m: False, executor=ex)
        return 0
    if a.provider_check:
        p = PROVIDERS[a.provider_check]
        req = urllib.request.Request(p["base"].rstrip("/") + "/models",
            headers={"Authorization": f"Bearer {load_key(a.provider_check)}"} if load_key(a.provider_check) else {})
        with urllib.request.urlopen(req, timeout=15) as r:
            ids = [m["id"] for m in json.loads(r.read()).get("data", [])]
        print(f"{a.provider_check}: {len(ids)} models; preset model present: {p['model'] in ids}")
        return 0
    gui()
    return 0

if __name__ == "__main__":
    sys.exit(main())
