"""Stáhne data Chance Ligy z TheSportsDB, zkontroluje je a uloží do data.json.

- Stahuje postupně: každý běh nejvýš MAX_REQUESTS dotazů (nejdřív aktuální kola,
  pak chybějící kola, pak minulou sezónu). Celá sezóna se doplní během několika běhů.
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
from teams import add_team_ids  # noqa: E402

log = logging.getLogger("fetch")

KEY = os.environ.get("THESPORTSDB_KEY") or "123"
BASE = f"https://www.thesportsdb.com/api/v1/json/{KEY}"
PAUSE = 4              # pauza mezi dotazy (s)
MAX_REQUESTS = 9       # nejvýš tolik dotazů za jeden běh (veřejný klíč 429 po ~10 dotazech)
RATE_LIMIT_WAIT = 65   # při odpovědi 429 jednou počkat přes minutu
MAX_ROUND = 40
NADSTAVBA_ROUNDS = 5   # Rozpis LFA 2026/27, čl. 2.5: skupiny se hrají jednokolově (5 kol)


# ---------------------------------------------------------------- stahování
class RateLimited(Exception):
    """TheSportsDB odmítá další dotazy (429) nebo došel rozpočet dotazů pro tento běh."""


class Api:
    """Volání TheSportsDB s rozpočtem dotazů na jeden běh.

    Veřejný klíč 123 sdílí víc lidí a TheSportsDB po zhruba 10 dotazech odpovídá 429.
    Proto jeden běh udělá nejvýš MAX_REQUESTS dotazů a zbytek dostahuje příští běh.
    """

    def __init__(self, budget=None):
        self.left = MAX_REQUESTS if budget is None else budget

    def get(self, url_path):
        url = f"{BASE}/{url_path}"
        last_err = None
        for attempt in range(3):
            if self.left <= 0:
                raise RateLimited("vyčerpán rozpočet dotazů pro tento běh")
            self.left -= 1
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "chance-liga-app"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    body = r.read().decode("utf-8")
                time.sleep(PAUSE)
                return json.loads(body) if body.strip() else {}
            except urllib.error.HTTPError as e:
                last_err = e
                if e.code == 429:
                    if attempt >= 1:
                        raise RateLimited(f"TheSportsDB odmítá dotazy (429) u {url_path}") from e
                    log.warning("429 u %s – čekám %d s", url_path, RATE_LIMIT_WAIT)
                    time.sleep(RATE_LIMIT_WAIT)
                else:
                    log.warning("Pokus %d selhal (%s): %s", attempt + 1, url_path, e)
                    time.sleep(10 * (attempt + 1))
            except Exception as e:  # noqa: BLE001
                last_err = e
                log.warning("Pokus %d selhal (%s): %s", attempt + 1, url_path, e)
                time.sleep(10 * (attempt + 1))
        raise RuntimeError(f"Stahování selhalo: {url_path}: {last_err}")

    def round(self, league_id, season, r):
        events = (self.get(f"eventsround.php?id={league_id}&r={r}&s={season}") or {}).get("events") or []
        return [match_from_event(e) for e in events]

    def next_round(self, league_id):
        events = (self.get(f"eventsnextleague.php?id={league_id}") or {}).get("events") or []
        rounds = [to_int(e.get("intRound")) for e in events if to_int(e.get("intRound"))]
        return min(rounds) if rounds else None

    def foreign(self, teams):
        out = []
        for t in teams:
            if not t.get("enabled"):
                continue
            last = (self.get(f"eventslast.php?id={t['id']}") or {}).get("results") or []
            nxt = (self.get(f"eventsnext.php?id={t['id']}") or {}).get("events") or []
            out.append({"id": t["id"], "name": t["name"],
                        "last": [match_from_event(e) | {"league": e.get("strLeague")} for e in last],
                        "next": [match_from_event(e) | {"league": e.get("strLeague")} for e in nxt]})
        return out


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


def plan_rounds(state, matches, next_r, base_rounds, now=None):
    """Pořadí kol ke stažení: nejdřív "horká" kola (aktuální ± 1, zápasy kolem dneška
    a odehrané bez výsledku), pak dosud nestažená kola a nakonec 2 kola na obnovu
    (dokola, aby se zachytily přeložené zápasy)."""
    now = now or now_utc()
    allr = list(range(1, base_rounds + 1))
    fetched = set(state.get("rounds", []))
    hot = []
    if next_r:
        hot += [r for r in (next_r, next_r - 1, next_r + 1) if 1 <= r <= base_rounds]
    for m in sorted(matches, key=lambda x: x.get("kickoff") or ""):
        ko = parse_ts(m.get("kickoff"))
        r = m.get("round")
        if not ko or r is None or not 1 <= r <= base_rounds:
            continue
        pending = ko < now and m.get("hs") is None and not is_postponed(m)
        if pending or now - timedelta(days=3) <= ko <= now + timedelta(days=9):
            hot.append(r)
    missing = [r for r in allr if r not in fetched]
    cursor = state.get("cursor", 0)
    rot = [allr[(cursor + i) % len(allr)] for i in range(len(allr))]
    order = []
    for r in hot + missing + rot[:2]:
        if r not in order:
            order.append(r)
    return order


def merge_round(matches, r, new):
    """Nahradí zápasy kola r (obou fází – nadstavba má stejná čísla kol) novými."""
    if not new:
        return matches
    return [m for m in matches if m.get("round") != r] + new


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


def run(api=None, now=None):
    api = api or Api()
    now = now or now_utc()
    cfg = load_json("config.json")
    old = load_json("data.json", {}) or {}
    league, season, prev = cfg["league_id"], cfg["season"], cfg.get("previous_season")
    base_rounds = cfg.get("base_rounds", 30)
    same = old.get("season") == season
    old_current = old.get("matches") if same else None
    matches = [dict(m) for m in (old_current or [])]
    state = dict(old.get("fetch") or {}) if same else {}
    if same and "fetch" not in old:
        # data ze starší verze skriptu (stahovala vše najednou) – kola, která v nich jsou, bereme jako stažená
        state["rounds"] = sorted({m["round"] for m in matches if m.get("round")})
        state["prevRounds"] = sorted({m["round"] for m in (old.get("previous") or []) if m.get("round")})
    state.setdefault("rounds", [])
    previous =[dict(m) for m in (old.get("previous") or [])] if old.get("previousSeason") == prev else []
    if old.get("previousSeason") != prev:
        state["prevRounds"] = []
    state.setdefault("prevRounds", [])

    warnings, fetched_now, limited = [], [], None
    try:
        try:
            next_r = api.next_round(league)
        except RateLimited:
            raise
        except Exception as e:  # noqa: BLE001
            warnings.append(f"Nepodařilo se zjistit aktuální kolo: {e}")
            next_r = None
        order = plan_rounds(state, matches, next_r, base_rounds, now)
        log.info("Aktuální kolo podle API: %s, plán kol: %s", next_r, order)
        for r in order:
            new = api.round(league, season, r)
            matches = merge_round(matches, r, new)
            if r not in state["rounds"]:
                state["rounds"].append(r)
            fetched_now.append(r)
            log.info("  %s kolo %d: %d zápasů", season, r, len(new))
        # minulá sezóna: až po dokončení té aktuální, se zbývajícím rozpočtem
        if prev and all(x in state["rounds"] for x in range(1, base_rounds + 1)):
            for r in range(1, base_rounds + 1):
                if r in state["prevRounds"]:
                    continue
                new = api.round(league, prev, r)
                previous = merge_round(previous, r, [dict(m) for m in new])
                state["prevRounds"].append(r)
                log.info("  %s kolo %d: %d zápasů", prev, r, len(new))
    except RateLimited as e:
        limited = str(e)
        log.warning("%s – zbytek se stáhne při dalším běhu.", e)
    except Exception as e:  # noqa: BLE001
        log.error("%s", e)
        if not fetched_now:
            write_status(False, [str(e)], warnings, old.get("updated"))
            return 1
        warnings.append(str(e))

    if not fetched_now and not matches:
        msg = limited or "Nepodařilo se stáhnout žádná data."
        write_status(False, [msg], warnings, old.get("updated"))
        return 1

    state["rounds"] = sorted(set(state["rounds"]))
    state["prevRounds"] = sorted(set(state["prevRounds"]))
    state["complete"] = all(r in state["rounds"] for r in range(1, base_rounds + 1))
    state["prevComplete"] = not prev or all(r in state["prevRounds"] for r in range(1, base_rounds + 1))
    # posunout ukazatel obnovy o 2 kola
    state["cursor"] = (state.get("cursor", 0) + 2) % base_rounds

    matches = assign_phases(matches, base_rounds)
    previous = assign_phases(previous, base_rounds) if previous else []
    unknown = add_team_ids(matches + previous)
    if unknown:
        warnings.append("Neznámé týmy (doplň do history/teams.json): " + ", ".join(sorted(unknown)))
    errors, w2 = validate(matches, season, old_current, base_rounds)
    warnings += w2
    if previous:
        perr, _ = validate(previous, prev, None, base_rounds)
        if perr:
            warnings.append("Minulá sezóna nevypadá v pořádku, nepoužívám ji: " + perr[0])
            previous, state["prevRounds"], state["prevComplete"] = [], [], False
    if errors:
        for e in errors:
            log.error("%s", e)
        log.error("Data neprošla kontrolou – data.json zůstává beze změny.")
        write_status(False, errors, warnings, old.get("updated"))
        return 1

    foreign = old.get("foreign", [])
    if state["complete"] and not limited:
        try:
            foreign = api.foreign(cfg.get("foreign_teams", []))
        except Exception as e:  # noqa: BLE001
            warnings.append(f"Zahraniční týmy: {e}")

    if limited:
        warnings.append(f"Limit TheSportsDB: {limited}. Staženo {len(fetched_now)} kol, zbytek příště.")
    for w in warnings:
        log.warning("%s", w)
    updated = iso(now_utc())
    save_json("data.json", {
        "updated": updated,
        "league": cfg.get("league_name", "Chance Liga"),
        "season": season,
        "previousSeason": prev,
        "baseRounds": base_rounds,
        "names": cfg.get("team_names", {}),
        "fetch": state,
        "matches": matches,
        "previous": previous,
        "foreign": foreign,
    })
    write_status(True, [], warnings, updated)
    log.info("Hotovo: %d zápasů (%d/%d kol), minulá sezóna %d zápasů.",
             len(matches), len(state["rounds"]), base_rounds, len(previous))
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sys.exit(run())
