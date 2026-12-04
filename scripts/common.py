"""Společné funkce pro skripty (načítání souborů, čas, stav zápasu)."""
import json
import os
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FINISHED = {"FT", "AET", "PEN", "AP", "Match Finished", "After Extra Time", "After Penalties"}


def path(name):
    return os.path.join(ROOT, name)


def load_json(name, default=None):
    p = name if os.path.isabs(name) else path(name)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_json(name, data):
    p = name if os.path.isabs(name) else path(name)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, p)


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def is_postponed(m):
    s = (m.get("status") or "").lower()
    return any(k in s for k in ("postpon", "cancel", "abandon", "pst", "canc", "abd"))


def is_finished(m, now=None):
    now = now or now_utc()
    if m.get("hs") is None or m.get("as") is None or is_postponed(m):
        return False
    if m.get("status") in FINISHED:
        return True
    ko = parse_ts(m.get("kickoff"))
    return bool(ko and now > ko + timedelta(hours=2, minutes=30))


def round_key(m):
    """Klíč kola: Z17 = 17. kolo základní části, N2 = 2. kolo nadstavby."""
    return f"{m.get('phase', 'Z')}{m.get('round')}"
