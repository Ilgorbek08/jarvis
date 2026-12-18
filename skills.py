"""Jarvis skills: everything Jarvis can actually do on the laptop.

Each skill is a plain Python function registered with @tool. Claude sees the
name, description and parameters, decides when to call it, and gets back the
returned text. Windows-only libraries are imported inside the functions so the
module still loads anywhere.
"""

import datetime as dt
import difflib
import json
import os
import re
import subprocess
import threading
import time
import uuid
import webbrowser
from pathlib import Path
from urllib.parse import quote_plus

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
NOTES_FILE = DATA_DIR / "notes.md"
REMINDERS_FILE = DATA_DIR / "reminders.json"
HOME = Path.home()

TOOLS = {}  # name -> (spec, function)


def tool(name, description, properties=None, required=()):
    def deco(fn):
        TOOLS[name] = (
            {
                "name": name,
                "description": description,
                "input_schema": {
                    "type": "object",
                    "properties": properties or {},
                    "required": list(required),
                },
            },
            fn,
        )
        return fn

    return deco


# ---------------------------------------------------------------- apps

APP_ALIASES = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "command prompt": "cmd.exe",
    "cmd": "cmd.exe",
    "terminal": "wt.exe",
    "powershell": "powershell.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "files": "explorer.exe",
    "task manager": "taskmgr.exe",
    "control panel": "control.exe",
    "settings": "ms-settings:",
    "wifi settings": "ms-settings:network-wifi",
    "bluetooth settings": "ms-settings:bluetooth",
    "display settings": "ms-settings:display",
    "sound settings": "ms-settings:sound",
    "camera": "microsoft.windows.camera:",
    "microsoft store": "ms-windows-store:",
    "store": "ms-windows-store:",
    "snipping tool": "ms-screenclip:",
}

_start_apps_cache = None


def _start_apps():
    """All apps in the Start menu (desktop and Store apps) via Get-StartApps."""
    global _start_apps_cache
    if _start_apps_cache is None:
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
                capture_output=True, text=True, timeout=20,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).stdout
            data = json.loads(out) if out.strip() else []
            if isinstance(data, dict):
                data = [data]
            _start_apps_cache = [(d["Name"], d["AppID"]) for d in data if d.get("Name")]
        except Exception:
            _start_apps_cache = []
    return _start_apps_cache


def _best_match(query, names, cutoff=0.6):
    q = query.lower().strip()
    lowered = {n.lower(): n for n in names}
    if q in lowered:
        return lowered[q]
    # "word" -> "Microsoft Word" (a whole word at the end) beats "WordPad".
    ends = [n for l, n in lowered.items() if l.endswith(" " + q)]
    if ends:
        return min(ends, key=len)
    starts = [n for l, n in lowered.items() if l.startswith(q)]
    if starts:
        return min(starts, key=len)
    contains = [n for l, n in lowered.items() if q in l]
    if contains:
        return min(contains, key=len)
    close = difflib.get_close_matches(q, list(lowered), n=1, cutoff=cutoff)
    return lowered[close[0]] if close else None


@tool("open_app",
      "Open an application installed on this Windows laptop, e.g. Chrome, Telegram, "
      "Word, Spotify, Notepad, Calculator, Settings, File Explorer.",
      {"name": {"type": "string", "description": "App name in English, as it appears in the Start menu"}},
      ["name"])
def open_app(name):
    key = name.lower().strip()
    if key in APP_ALIASES:
        os.startfile(APP_ALIASES[key])
        return f"Opened {name}."
    apps = _start_apps()
    match = _best_match(key, [n for n, _ in apps])
    if match:
        app_id = dict(apps)[match]
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])
        return f"Opened {match}."
    for candidate in (name, name + ".exe"):
        try:
            os.startfile(candidate)
            return f"Opened {name}."
        except OSError:
            pass
    return f"Could not find an app called '{name}' on this laptop."


@tool("close_app",
      "Close (quit) a running application by name, e.g. Chrome, Telegram, Notepad.",
      {"name": {"type": "string"}}, ["name"])
def close_app(name):
    import psutil
    q = re.sub(r"\.exe$", "", name.lower().strip()).replace(" ", "")
    protected = {"system", "explorer", "winlogon", "csrss", "lsass", "svchost", "python", "pythonw"}
    killed = set()
    for p in psutil.process_iter(["name"]):
        pname = (p.info["name"] or "").lower()
        stem = pname.removesuffix(".exe")
        if stem in protected:
            continue
        if stem == q or (len(q) >= 4 and q in stem):
            try:
                p.terminate()
                killed.add(pname)
            except Exception:
                pass
    return f"Closed {', '.join(sorted(killed))}." if killed else f"No running app matched '{name}'."


# ---------------------------------------------------------------- web

SEARCH_URLS = {
    "google": "https://www.google.com/search?q={}",
    "youtube": "https://www.youtube.com/results?search_query={}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={}",
    "maps": "https://www.google.com/maps/search/{}",
}


@tool("open_website",
      "Open a website in the default browser, or open a search page on Google, YouTube, "
      "Wikipedia or Google Maps. Give either url, or search_query (with site).",
      {"url": {"type": "string", "description": "e.g. youtube.com or https://kun.uz"},
       "search_query": {"type": "string"},
       "site": {"type": "string", "enum": list(SEARCH_URLS), "description": "Where to search; default google"}})
def open_website(url=None, search_query=None, site="google"):
    if url:
        if not re.match(r"^https?://", url):
            url = "https://" + url
        webbrowser.open(url)
        return f"Opened {url}."
    if search_query:
        webbrowser.open(SEARCH_URLS.get(site, SEARCH_URLS["google"]).format(quote_plus(search_query)))
        return f"Searching {site or 'google'} for {search_query}."
    return "Nothing to open: give a url or search_query."


# ---------------------------------------------------------------- system

def _press_key(vk, times=1):
    import ctypes
    for _ in range(times):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.02)


def _volume_endpoint():
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    speakers = AudioUtilities.GetSpeakers()
    endpoint = getattr(speakers, "EndpointVolume", None)  # newer pycaw
    if endpoint is not None:
        return endpoint
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(iface, POINTER(IAudioEndpointVolume))


def _set_volume(percent=None, delta=None, mute=None):
    try:
        ev = _volume_endpoint()
        if mute is not None:
            ev.SetMute(1 if mute else 0, None)
            return "Muted." if mute else "Unmuted."
        current = ev.GetMasterVolumeLevelScalar() * 100
        target = percent if percent is not None else current + delta
        target = max(0, min(100, target))
        ev.SetMute(0, None)
        ev.SetMasterVolumeLevelScalar(target / 100, None)
        return f"Volume set to {round(target)} percent."
    except Exception:
        # Fallback: simulate the keyboard volume keys (2% per press).
        if mute is not None:
            _press_key(0xAD)
            return "Toggled mute."
        if delta is None:
            _press_key(0xAE, 50)
            delta = percent
        _press_key(0xAF if delta > 0 else 0xAE, int(abs(delta) // 2))
        return "Volume changed."


def _set_brightness(percent=None, delta=None):
    import screen_brightness_control as sbc
    current = sbc.get_brightness()[0]
    target = max(0, min(100, percent if percent is not None else current + delta))
    sbc.set_brightness(target)
    return f"Brightness set to {round(target)} percent."


@tool("system_control",
      "Control the laptop: volume, brightness, media playback, lock, sleep, screenshot, "
      "shutdown and restart. For shutdown or restart, FIRST ask the user to confirm out "
      "loud, and only call with confirmed=true after they say yes.",
      {"action": {"type": "string", "enum": [
          "volume_set", "volume_up", "volume_down", "mute", "unmute",
          "brightness_set", "brightness_up", "brightness_down",
          "media_play_pause", "media_next", "media_previous",
          "screenshot", "lock", "sleep", "shutdown", "restart", "cancel_shutdown"]},
       "value": {"type": "number", "description": "Percent for *_set (0-100) or step for *_up/_down (default 10)"},
       "confirmed": {"type": "boolean"}},
      ["action"])
def system_control(action, value=None, confirmed=False):
    step = value if value is not None else 10
    if action == "volume_set":
        return _set_volume(percent=value if value is not None else 50)
    if action == "volume_up":
        return _set_volume(delta=step)
    if action == "volume_down":
        return _set_volume(delta=-step)
    if action in ("mute", "unmute"):
        return _set_volume(mute=(action == "mute"))
    if action == "brightness_set":
        return _set_brightness(percent=value if value is not None else 70)
    if action == "brightness_up":
        return _set_brightness(delta=step)
    if action == "brightness_down":
        return _set_brightness(delta=-step)
    if action.startswith("media_"):
        _press_key({"media_play_pause": 0xB3, "media_next": 0xB0, "media_previous": 0xB1}[action])
        return "Done."
    if action == "screenshot":
        from PIL import ImageGrab
        folder = HOME / "Pictures" / "Jarvis"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"screenshot_{dt.datetime.now():%Y-%m-%d_%H-%M-%S}.png"
        ImageGrab.grab(all_screens=True).save(path)
        return f"Screenshot saved to {path}."
    if action == "lock":
        import ctypes
        ctypes.windll.user32.LockWorkStation()
        return "Locked."
    if action == "sleep":
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        return "Going to sleep."
    if action in ("shutdown", "restart"):
        if not confirmed:
            return "Not done: ask the user to confirm first, then call again with confirmed=true."
        subprocess.Popen(["shutdown", "/s" if action == "shutdown" else "/r", "/t", "30"])
        return f"{action.capitalize()} in 30 seconds. Say 'cancel shutdown' to stop it."
    if action == "cancel_shutdown":
        subprocess.Popen(["shutdown", "/a"])
        return "Shutdown cancelled."
    return f"Unknown action {action}."


@tool("system_status", "Battery level and charging state, CPU and memory use, free disk space.")
def system_status():
    import psutil
    parts = []
    bat = psutil.sensors_battery()
    if bat:
        parts.append(f"battery {round(bat.percent)}% ({'charging' if bat.power_plugged else 'on battery'})")
    parts.append(f"CPU {psutil.cpu_percent(interval=0.5)}%")
    parts.append(f"memory {psutil.virtual_memory().percent}% used")
    disk = psutil.disk_usage(str(HOME.anchor or "C:\\"))
    parts.append(f"{disk.free / 1e9:.0f} GB free on {HOME.anchor or 'C:'}")
    return ", ".join(parts)


# ---------------------------------------------------------------- weather

WEATHER_CODES = {
    0: "clear", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain",
    65: "heavy rain", 66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow",
    75: "heavy snow", 77: "snow grains", 80: "rain showers", 81: "rain showers",
    82: "violent rain showers", 85: "snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail",
}

DEFAULT_CITY = "Tashkent"


@tool("get_weather",
      "Current weather and 3-day forecast for a city (defaults to the user's home city).",
      {"city": {"type": "string", "description": "City name in English"}})
def get_weather(city=None):
    import requests
    city = city or DEFAULT_CITY
    geo = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                       params={"name": city, "count": 1}, timeout=10).json()
    if not geo.get("results"):
        return f"Could not find a city called {city}."
    place = geo["results"][0]
    w = requests.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto",
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "forecast_days": 3,
    }, timeout=10).json()
    c, d = w["current"], w["daily"]
    lines = [f"{place['name']}, {place.get('country', '')}: now {c['temperature_2m']}°C "
             f"(feels {c['apparent_temperature']}°C), {WEATHER_CODES.get(c['weather_code'], 'unknown')}, "
             f"humidity {c['relative_humidity_2m']}%, wind {c['wind_speed_10m']} km/h."]
    for i, day in enumerate(d["time"]):
        lines.append(f"{day}: {d['temperature_2m_min'][i]}..{d['temperature_2m_max'][i]}°C, "
                     f"{WEATHER_CODES.get(d['weather_code'][i], 'unknown')}, "
                     f"rain chance {d['precipitation_probability_max'][i]}%.")
    return "\n".join(lines)


# ---------------------------------------------------------------- files

SKIP_DIRS = {"appdata", "node_modules", ".git", "$recycle.bin", "__pycache__", ".venv", "venv"}


def _search_roots():
    roots = []
    for name in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"):
        for base in (HOME, HOME / "OneDrive"):
            p = base / name
            if p.is_dir():
                roots.append(p)
    return roots


@tool("search_files",
      "Find files or folders on the laptop by name (searches Desktop, Documents, Downloads, "
      "Pictures, Music, Videos). Returns full paths, newest first.",
      {"query": {"type": "string", "description": "Words that appear in the file name"},
       "extension": {"type": "string", "description": "Optional, e.g. pdf, docx, mp4"}},
      ["query"])
def search_files(query, extension=None, roots=None, time_limit=8.0):
    words = [w for w in re.split(r"\s+", query.lower().strip()) if w]
    ext = ("." + extension.lower().lstrip(".")) if extension else None
    hits, deadline = [], time.time() + time_limit
    for root in roots or _search_roots():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            for n in filenames + dirnames:
                low = n.lower()
                if all(w in low for w in words) and (not ext or low.endswith(ext)):
                    p = Path(dirpath) / n
                    try:
                        hits.append((p.stat().st_mtime, p))
                    except OSError:
                        pass
            if time.time() > deadline:
                break
    if not hits:
        return f"No files matching '{query}'."
    hits.sort(reverse=True)
    return "\n".join(str(p) for _, p in hits[:15])


@tool("open_path",
      "Open a file with its default app, or open a folder in File Explorer. Use a full path "
      "(from search_files), or a known folder name: Desktop, Documents, Downloads, Pictures, Music, Videos.",
      {"path": {"type": "string"},
       "show_in_folder": {"type": "boolean", "description": "Open the containing folder with the file selected"}},
      ["path"])
def open_path(path, show_in_folder=False):
    p = Path(path)
    if not p.is_absolute():
        p = HOME / path
    if not p.exists():
        return f"{p} does not exist."
    if show_in_folder:
        subprocess.Popen(["explorer.exe", "/select,", str(p)])
    else:
        os.startfile(str(p))
    return f"Opened {p}."


# ---------------------------------------------------------------- notes

@tool("take_note", "Save a note for the user (kept in Jarvis/data/notes.md).",
      {"text": {"type": "string"}}, ["text"])
def take_note(text):
    with open(NOTES_FILE, "a", encoding="utf-8") as f:
        f.write(f"- [{dt.datetime.now():%Y-%m-%d %H:%M}] {text.strip()}\n")
    return "Note saved."


@tool("read_notes", "Read the user's saved notes (most recent last).",
      {"last_n": {"type": "integer", "description": "How many recent notes, default 10"}})
def read_notes(last_n=10):
    if not NOTES_FILE.exists():
        return "There are no notes yet."
    lines = [l for l in NOTES_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    return "\n".join(lines[-int(last_n or 10):]) or "There are no notes yet."


# ---------------------------------------------------------------- reminders

class Reminders:
    """Reminders saved to disk; a background thread announces them when due."""

    def __init__(self, announce):
        self.announce = announce
        self.lock = threading.Lock()
        self.items = []
        if REMINDERS_FILE.exists():
            try:
                self.items = json.loads(REMINDERS_FILE.read_text(encoding="utf-8"))
            except Exception:
                self.items = []

    def _save(self):
        REMINDERS_FILE.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")

    def add(self, text, due):
        with self.lock:
            item = {"id": uuid.uuid4().hex[:6], "text": text, "due": due.isoformat(timespec="seconds")}
            self.items.append(item)
            self._save()
        return item

    def list(self):
        with self.lock:
            return sorted(self.items, key=lambda i: i["due"])

    def cancel(self, rid):
        with self.lock:
            before = len(self.items)
            self.items = [i for i in self.items if i["id"] != rid]
            self._save()
            return len(self.items) < before

    def due_now(self):
        now = dt.datetime.now()
        with self.lock:
            due = [i for i in self.items if dt.datetime.fromisoformat(i["due"]) <= now]
            if due:
                self.items = [i for i in self.items if i not in due]
                self._save()
        return due

    def start(self):
        def loop():
            while True:
                for item in self.due_now():
                    try:
                        self.announce(item["text"])
                    except Exception as e:
                        print("Reminder error:", e)
                time.sleep(10)

        threading.Thread(target=loop, daemon=True).start()


REMINDERS = None  # set by main.py


def _parse_time(at_time):
    now = dt.datetime.now()
    try:
        due = dt.datetime.fromisoformat(at_time)
    except ValueError:
        h, m = map(int, re.findall(r"\d+", at_time)[:2])
        due = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if due <= now:
            due += dt.timedelta(days=1)
    return due


@tool("set_reminder",
      "Set a reminder that Jarvis will say out loud. Give minutes_from_now, or at_time as "
      "'HH:MM' (24h, today or tomorrow) or a full ISO datetime like 2026-12-20T09:00.",
      {"text": {"type": "string", "description": "What to remind about, in the user's language"},
       "minutes_from_now": {"type": "number"},
       "at_time": {"type": "string"}},
      ["text"])
def set_reminder(text, minutes_from_now=None, at_time=None):
    if minutes_from_now is not None:
        due = dt.datetime.now() + dt.timedelta(minutes=float(minutes_from_now))
    elif at_time:
        due = _parse_time(at_time)
    else:
        return "Need minutes_from_now or at_time."
    REMINDERS.add(text, due)
    return f"Reminder set for {due:%A %H:%M}."


@tool("list_reminders", "List upcoming reminders with their ids.")
def list_reminders():
    items = REMINDERS.list()
    return "\n".join(f"{i['id']}: {i['due']} - {i['text']}" for i in items) or "No reminders."


@tool("cancel_reminder", "Cancel a reminder by id (get ids from list_reminders).",
      {"id": {"type": "string"}}, ["id"])
def cancel_reminder(id):
    return "Cancelled." if REMINDERS.cancel(id) else "No reminder with that id."


# ---------------------------------------------------------------- conversation

END_REQUESTED = threading.Event()


@tool("end_conversation",
      "Call when the user says goodbye, thanks you to finish, or tells you to stop listening. "
      "Jarvis then goes back to waiting for the wake word.")
def end_conversation():
    END_REQUESTED.set()
    return "OK, going quiet."


# ---------------------------------------------------------------- dispatcher

def tool_specs():
    return [spec for spec, _ in TOOLS.values()]


def run_tool(name, args):
    if name not in TOOLS:
        return f"Unknown tool {name}."
    try:
        return str(TOOLS[name][1](**(args or {})))
    except Exception as e:
        return f"Error in {name}: {type(e).__name__}: {e}"
