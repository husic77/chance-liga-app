"""Stáhne data Chance Ligy z TheSportsDB, zkontroluje je a uloží do data.json.

- Při chybě nebo nesmyslných datech NEPŘEPÍŠE data.json, chybu zaloguje
  a zapíše do status.json (stránka ji pak zobrazí).
- API klíč se čte z proměnné prostředí THESPORTSDB_KEY (výchozí veřejný klíč "123").
- Spouští ho GitHub Action (.github/workflows/update.yml).
"""
import json
import logging
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_json, save_json, now_utc, iso, parse_ts, is_postponed  # noqa: E402

log = logging.getLogger("fetch")

KEY = os.environ.get("THESPORTSDB_KEY") or "123"
BASE = f"https://www.thesportsdb.com/api/v1/json/{KEY}"
PAUSE = 4              # bezplatný limit je sdílený – max 15 požadavků/min
ATTEMPTS = 6
RATE_LIMIT_WAIT = 65   # při odpovědi 429 počkat přes minutu
MAX_ROUND = 40
STOP_AFTER_EMPTY = 3
NADSTAVBA_ROUNDS = 5   # Rozpis LFA 2026/27, čl. 2.5: skupiny se hrají jednokolově (5 kol)


# ---------------------------------------------------------------- stahování
def get(url_path):
    url = f"{BASE}/{url_path}"
    last_err = None
    for attempt in range(ATTEMPTS):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "chance-liga-app"})
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read().decode("utf-8")
            time.sleep(PAUSE)
            return json.loads(body) if body.strip() else {}
        except urllib.error.HTTPError as e:
            last_err = e
            # 429 = příliš mnoho požadavků (veřejný klíč sdílí víc lidí) -> počkat minutu
            wait = RATE_LIMIT_WAIT if e.code == 429 else 10 * (attempt + 1)
            log.warning("Pokus %d selhal (%s): %s – čekám %d s", attempt + 1, url_path, e, wait)
            time.sleep(wait)
        except Exception as e:  # noqa: BLE001
            last_err = e
            log.warning("Pokus %d selhal (%s): %s", attempt + 1, url_path, e)
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"Stahování selhalo: {url_path}: {last_err}")


def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def match_from_event(e):
    ts = e.get("strTimestamp")
    if not ts and e.get("dateEvent"):
        ts = f"{e['dateEvent']}T{(e.get('strTime') or '00:00:00')[:8]}"
    if ts and not ts.endswith("Z") and "+" not in ts[10:]:
        ts = ts + "Z"
    return {
        "id": str(e.get("idEvent") or ""),
        "round": to_int(e.get("intRound")),
        "kickoff": ts,
        "home": e.get("strHomeTeam"),
        "away": e.get("strAwayTeam"),
        "hs": to_int(e.get("intHomeScore")),
        "as": to_int(e.get("intAwayScore")),
        "status": e.get("strStatus") or "",
        "venue": e.get("strVenue") or "",
    }


def fetch_season(league_id, season):
    matches, empty = [], 0
    for r in range(1, MAX_ROUND + 1):
        events = (get(f"eventsround.php?id={league_id}&r={r}&s={season}") or {}).get("events") or []
        if not events:
            empty += 1
            if (matches and empty >= STOP_AFTER_EMPTY) or (not matches and r >= 5):
                break
            continue
        empty = 0
        matches.extend(match_from_event(e) for e in events)
        log.info("  %s kolo %d: %d zápasů", season, r, len(events))
    return matches


def fetch_foreign(teams):
    out = []
    for t in teams:
        if not t.get("enabled"):
            continue
        last = (get(f"eventslast.php?id={t['id']}") or {}).get("results") or []
        nxt = (get(f"eventsnext.php?id={t['id']}") or {}).get("events") or []
        out.append({"id": t["id"], "name": t["name"],
                    "last": [match_from_event(e) | {"league": e.get("strLeague")} for e in last],
                    "next": [match_from_event(e) | {"league": e.get("strLeague")} for e in nxt]})
    return out


# ---------------------------------------------------------------- nadstavba
def assign_phases(matches, base_rounds=30):
    """TheSportsDB čísluje kola nadstavby znovu od 1 (ověřeno na sezóně 2025/26).
    Zápas je v nadstavbě (phase "N"), pokud je v kole 1–5 a hraje se po posledním
    zápase 30. kola; když 30. kolo v datech ještě není, pokud je o víc než 60 dní
    později než první zápas stejného kola. Ostatní = základní část (phase "Z")."""
    base_end = max((parse_ts(m["kickoff"]) for m in matches
                    if m["round"] == base_rounds and parse_ts(m["kickoff"])), default=None)
    first_in_round = {}
    for m in matches:
        ko = parse_ts(m["kickoff"])
        if ko and (m["round"] not in first_in_round or ko < first_in_round[m["round"]]):
            first_in_round[m["round"]] = ko
    for m in matches:
        ko = parse_ts(m["kickoff"])
        phase = "Z"
        if ko and m["round"] is not None and m["round"] <= NADSTAVBA_ROUNDS:
            if base_end is not None:
                if ko > base_end:
                    phase = "N"
            elif ko > first_in_round[m["round"]] + timedelta(days=60):
                phase = "N"
        m["phase"] = phase
    return matches


# ---------------------------------------------------------------- kontrola dat
def validate(matches, season, old_matches=None, base_rounds=30):
    """Vrátí (chyby, varování). Při jakékoli chybě se data neuloží."""
    errors, warnings = [], []
    if not matches:
        return ["API nevrátilo žádné zápasy."], warnings

    ids = Counter(m["id"] for m in matches)
    dup = [i for i, c in ids.items() if c > 1 or not i]
    if dup:
        errors.append(f"Duplicitní nebo prázdná ID zápasů: {dup[:5]}")

    y1, y2 = (int(x) for x in season.split("-"))
    teams = set()
    per_round = defaultdict(list)
    for m in matches:
        mid = m["id"]
        if not m["home"] or not m["away"] or m["home"] == m["away"]:
            errors.append(f"Zápas {mid}: chybí nebo shodné týmy.")
            continue
        teams.update([m["home"], m["away"]])
        if m["round"] is None or not 1 <= m["round"] <= MAX_ROUND:
            errors.append(f"Zápas {mid}: neplatné kolo {m['round']}.")
        ko = parse_ts(m["kickoff"])
        if not ko:
            errors.append(f"Zápas {mid}: neplatný čas výkopu {m['kickoff']}.")
        elif not (y1 - 1 <= ko.year <= y2 + 1):
            errors.append(f"Zápas {mid}: datum {m['kickoff']} nepatří do sezóny {season}.")
        hs, as_ = m["hs"], m["as"]
        if (hs is None) != (as_ is None):
            errors.append(f"Zápas {mid}: chybí jedno ze skóre.")
        elif hs is not None and not (0 <= hs <= 30 and 0 <= as_ <= 30):
            errors.append(f"Zápas {mid}: nesmyslné skóre {hs}:{as_}.")
        if m["status"] in ("FT", "Match Finished") and hs is None:
            errors.append(f"Zápas {mid}: je ukončený, ale nemá skóre.")
        per_round[(m["phase"], m["round"])].append(m)

    if not 12 <= len(teams) <= 20:
        errors.append(f"Nečekaný počet týmů: {len(teams)} (čekáno 16).")

    for (phase, r), ms in per_round.items():
        cnt = Counter(t for m in ms if not is_postponed(m) for t in (m["home"], m["away"]))
        twice = [t for t, c in cnt.items() if c > 1]
        if twice:
            errors.append(f"{phase}{r}: tým hraje v jednom kole víckrát: {twice}.")
        if phase == "Z" and len(ms) > len(teams) // 2 + 1:
            errors.append(f"{r}. kolo má {len(ms)} zápasů, to je víc než {len(teams) // 2}.")

    zr = {r for (p, r) in per_round if p == "Z"}
    if zr and max(zr) > base_rounds:
        warnings.append(f"V základní části je kolo {max(zr)} (> {base_rounds}).")

    if old_matches:
        if len(matches) < 0.9 * len(old_matches):
            errors.append(f"Počet zápasů klesl z {len(old_matches)} na {len(matches)}.")
        new_by_id = {m["id"]: m for m in matches}
        lost = [o["id"] for o in old_matches
                if o.get("hs") is not None and new_by_id.get(o["id"], {}).get("hs") is None]
        if len(lost) > 3:
            errors.append(f"U {len(lost)} už odehraných zápasů zmizel výsledek.")
        elif lost:
            warnings.append(f"U zápasů {lost} zmizel výsledek.")
    return errors, warnings


# ---------------------------------------------------------------- hlavní běh
def write_status(ok, errors=(), warnings=(), data_updated=None):
    save_json("status.json", {"lastRun": iso(now_utc()), "ok": ok, "errors": list(errors),
                              "warnings": list(warnings), "dataUpdated": data_updated})


def run(fetch=fetch_season, fetch_foreign_fn=fetch_foreign):
    cfg = load_json("config.json")
    old = load_json("data.json", {}) or {}
    season, prev = cfg["season"], cfg.get("previous_season")
    base_rounds = cfg.get("base_rounds", 30)
    old_current = old.get("matches") if old.get("season") == season else None

    try:
        log.info("Stahuji sezónu %s …", season)
        current = assign_phases(fetch(cfg["league_id"], season), base_rounds)
    except Exception as e:  # noqa: BLE001
        log.error("%s", e)
        write_status(False, [str(e)], data_updated=old.get("updated"))
        return 1

    errors, warnings = validate(current, season, old_current, base_rounds)

    previous = old.get("previous") or []
    if prev and not errors and (not previous or old.get("previousSeason") != prev):
        try:
            log.info("Stahuji minulou sezónu %s …", prev)
            p = assign_phases(fetch(cfg["league_id"], prev), base_rounds)
            perr, _ = validate(p, prev, None, base_rounds)
            if perr:
                warnings.append("Minulá sezóna nevypadá v pořádku, nepoužívám ji: " + perr[0])
            else:
                previous = p
        except Exception as e:  # noqa: BLE001
            warnings.append(f"Minulou sezónu se nepodařilo stáhnout: {e}")

    for w in warnings:
        log.warning("%s", w)
    if errors:
        for e in errors:
            log.error("%s", e)
        log.error("Data neprošla kontrolou – data.json zůstává beze změny.")
        write_status(False, errors, warnings, old.get("updated"))
        return 1

    try:
        foreign = fetch_foreign_fn(cfg.get("foreign_teams", []))
    except Exception as e:  # noqa: BLE001
        warnings.append(f"Zahraniční týmy: {e}")
        foreign = old.get("foreign", [])

    updated = iso(now_utc())
    save_json("data.json", {
        "updated": updated,
        "league": cfg.get("league_name", "Chance Liga"),
        "season": season,
        "previousSeason": prev,
        "baseRounds": base_rounds,
        "names": cfg.get("team_names", {}),
        "matches": current,
        "previous": previous,
        "foreign": foreign,
    })
    write_status(True, [], warnings, updated)
    log.info("Hotovo: %d zápasů, minulá sezóna %d.", len(current), len(previous))
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sys.exit(run())
