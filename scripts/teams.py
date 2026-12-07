"""Jednotná ID týmů – převod názvů z různých zdrojů (TheSportsDB, FBref, OpenFootball…) na ID.

Seznam týmů a jejich aliasů je v history/teams.json (dá se upravovat bez programování).
Postup párování názvu:
  1. přesná shoda s ID, názvem nebo aliasem po normalizaci (bez diakritiky, malá písmena,
     bez zkratek FC/FK/SK/AC/MFK/SFC/1., bez interpunkce),
  2. zkrácený název (např. FBref "České Budĕjov.") – jednoznačná shoda začátku (aspoň 6 znaků).
"""
import json
import os
import re
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEAMS_PATH = os.path.join(ROOT, "history", "teams.json")
DROP = {"fc", "fk", "sk", "ac", "mfk", "sfc", "1", "1fc", "1fk", "afc", "cf", "club"}


def norm(name):
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s.replace("1.", "1 "))
    return " ".join(w for w in s.split() if w not in DROP)


class Teams:
    def __init__(self, path=TEAMS_PATH):
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        self.names = {}
        self.index = {}
        for tid, t in raw.items():
            if tid.startswith("_"):
                continue
            self.names[tid] = t["name"]
            for alias in [tid.replace("-", " "), t["name"], *t.get("aliases", [])]:
                key = norm(alias)
                other = self.index.get(key)
                if other and other != tid:
                    raise ValueError(f"Alias '{alias}' patří dvěma týmům: {other} a {tid}")
                self.index[key] = tid

    def resolve(self, name):
        """Vrátí ID týmu, nebo None, když název nezná."""
        key = norm(name)
        if not key:
            return None
        if key in self.index:
            return self.index[key]
        if len(key) >= 6:
            hits = {tid for k, tid in self.index.items() if k.startswith(key)}
            if len(hits) == 1:
                return hits.pop()
        return None

    def fallback_id(self, name):
        """ID pro neznámý tým (aby aplikace fungovala dál) – z normalizovaného názvu."""
        return "x-" + norm(name).replace(" ", "-")


def add_team_ids(matches, teams=None):
    """Doplní zápasům jednotná ID týmů (hid, aid). Vrátí množinu neznámých názvů."""
    try:
        teams = teams or Teams()
    except (OSError, ValueError):
        return set()
    unknown = set()
    for m in matches:
        for side, key in (("home", "hid"), ("away", "aid")):
            tid = teams.resolve(m.get(side))
            if not tid:
                unknown.add(m.get(side))
                tid = teams.fallback_id(m.get(side))
            m[key] = tid
    return unknown


def dedupe(*groups):
    """Spojí skupiny zápasů; stejný zápas (den, domácí ID, hosté ID) nechá jen z první skupiny."""
    seen, out = set(), []
    for g in groups:
        for m in g:
            key = ((m.get("kickoff") or "")[:10], m.get("hid") or m.get("home"), m.get("aid") or m.get("away"))
            if key in seen:
                continue
            seen.add(key)
            out.append(m)
    return out
