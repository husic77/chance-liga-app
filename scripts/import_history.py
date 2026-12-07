"""Import historických zápasů z ručně stažených souborů do aplikace.

Vstup: soubory ve složce history/raw/ (podsložky nevadí):
  *.txt   OpenFootball Football.TXT (např. 2024-25_cz1.txt z github.com/openfootball/europe)
  *.json  OpenFootball JSON (football.json, např. 2018-19/cz.1.json)
  *.csv   FBref export ("Share & Export → Get table as CSV"), nebo jednotný formát (viz níže)

Výstup:
  history/matches.csv  jednotný formát, čitelný i v Excelu (vždy přegenerován)
  history.json         kompaktní verze pro aplikaci a tipy

Jednotný formát CSV (hlavička povinná, prázdné hodnoty povoleny tam, kde není nutné):
  match_id,season,competition,stage,round,date,time,home_id,away_id,home_name,away_name,
  ft_home,ft_away,ht_home,ht_away,odds_home,odds_draw,odds_away,source
  - season     "2024-2025"
  - competition "CZE1" (1. liga)
  - stage      Z = základní část, T = skupina o titul, S = skupina o záchranu,
               P = play-off / baráž, N = nadstavba (neurčeno)
  - date       RRRR-MM-DD, time HH:MM (místní čas, nepovinné)
  - home_id/away_id  ID z history/teams.json (když chybí, dopočítá se z názvu)
  - odds_*     kurzy 1/X/2 (desetinné), nepovinné

Zápasy aktuální sezóny (config.json → season) se přeskakují – ty bere aplikace z API.
Stejný zápas z více zdrojů se sloučí (doplní se poločas a kurzy).
Při neznámém názvu týmu skript skončí chybou a vypíše, co doplnit do history/teams.json.
"""
import csv
import glob
import json
import logging
import os
import re
import sys
from collections import defaultdict
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from teams import Teams  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "history", "raw")
OUT_CSV = os.path.join(ROOT, "history", "matches.csv")
OUT_JSON = os.path.join(ROOT, "history.json")
COLUMNS = ["match_id", "season", "competition", "stage", "round", "date", "time", "home_id", "away_id",
           "home_name", "away_name", "ft_home", "ft_away", "ht_home", "ht_away",
           "odds_home", "odds_draw", "odds_away", "source"]
MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
log = logging.getLogger("history")


def season_of(d):
    """Sezóna podle data: červenec–prosinec = rok/rok+1, leden–červen = rok-1/rok."""
    return f"{d.year}-{d.year + 1}" if d.month >= 7 else f"{d.year - 1}-{d.year}"


def stage_of(label):
    s = (label or "").lower()
    if "championship" in s or "titul" in s or "meisterrunde" in s:
        return "T"
    if "relegation" in s or "záchran" in s or "zachran" in s or "abstieg" in s:
        return "S"
    if any(k in s for k in ("playoff", "play-off", "platzierung", "middle", "europa", "ecl", "conference",
                            "semifinal", "final", "baráž", "baraz")):
        return "P"
    return "Z"


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _float(v):
    try:
        x = float(str(v).replace(",", ".").strip())
        return x if x > 1 else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- čtečky formátů
TXT_OLD = re.compile(r"^\s*(?:(\d{1,2}[:.]\d{2})\s+)?(.+?)\s+v\s+(.+?)\s+(\d+)-(\d+)(?:\s+\((\d+)-(\d+)\))?\s*$")
TXT_NEW = re.compile(r"^\s*(?:(\d{1,2}[:.]\d{2})\s+)?(\S.*?)\s{2,}(\d+)-(\d+)(?:\s+\((\d+)-(\d+)\))?\s{2,}(\S.*?)\s*$")
TXT_DATE = re.compile(r"^\s*(?:[A-Z][a-z]{2}\s+)?([A-Z][a-z]{2})\s+(\d{1,2})(?:\s+(\d{4}))?\s*$")


def read_openfootball_txt(path):
    rows, stage, rnd, cur, last_time = [], "Z", None, None, None
    season_start = None
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    for line in lines:
        m = re.match(r"^=.*?(\d{4})/(\d{2})", line)
        if m:
            season_start = int(m.group(1))
        if line.startswith("▪"):
            label = line.lstrip("▪ ").strip()
            stage = stage_of(label.split(",")[0] if "," in label else label)
            if label.lower().startswith("regular season"):
                stage = "Z"
            num = re.search(r"(\d+)\s*$", label)
            rnd = int(num.group(1)) if num else (2 if label.lower().endswith("final") and "semi" not in label.lower() else 1)
            last_time = None
            continue
        dm = TXT_DATE.match(line)
        if dm:
            mon, day, year = MONTHS[dm.group(1)], int(dm.group(2)), dm.group(3)
            if year:
                y = int(year)
            elif season_start:
                y = season_start if mon >= 7 else season_start + 1
            else:
                y = cur.year if cur else None
            cur = date(y, mon, day)
            last_time = None
            continue
        if cur is None or not line.strip() or line.lstrip().startswith(("#", "(")):
            continue
        mo = TXT_OLD.match(line)
        if mo:
            t, home, away, fh, fa, hh, ha = mo.groups()
        else:
            mn = TXT_NEW.match(line)
            if not mn:
                continue
            t, home, fh, fa, hh, ha, away = mn.groups()
        last_time = (t or last_time or "").replace(".", ":") or None
        rows.append(dict(season=season_of(cur), competition="CZE1", stage=stage, round=rnd, date=cur.isoformat(),
                         time=last_time, home_name=home.strip(), away_name=away.strip(), ft_home=int(fh),
                         ft_away=int(fa), ht_home=_int(hh), ht_away=_int(ha), source="openfootball"))
    return rows


def read_openfootball_json(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    rows = []
    for m in data.get("matches", []):
        ft = (m.get("score") or {}).get("ft") or ([m["score1"], m["score2"]] if m.get("score1") is not None else None)
        if not ft or ft[0] is None:
            continue
        ht = (m.get("score") or {}).get("ht") or [None, None]
        d = datetime.strptime(m["date"], "%Y-%m-%d").date()
        label = m.get("round") or ""
        num = re.search(r"(\d+)\s*$", label)
        rows.append(dict(season=season_of(d), competition="CZE1", stage=stage_of(label), round=int(num.group(1)) if num else None,
                         date=d.isoformat(), time=m.get("time"), home_name=m["team1"], away_name=m["team2"],
                         ft_home=int(ft[0]), ft_away=int(ft[1]), ht_home=_int(ht[0]), ht_away=_int(ht[1]),
                         source="openfootball"))
    return rows


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        text = f.read()
    lines = [l for l in text.splitlines() if l.strip() and not l.startswith("#")]
    # FBref export může mít nad hlavičkou ještě řádek se skupinami sloupců – najdi skutečnou hlavičku
    start = next((i for i, l in enumerate(lines) if re.search(r"(^|,)(Home|home_name|home_id)(,|$)", l)), 0)
    reader = csv.DictReader(lines[start:])
    fields = reader.fieldnames or []
    rows = []
    if "Home" in fields and "Score" in fields:          # FBref
        for r in reader:
            if r.get("Home") in (None, "", "Home"):
                continue
            sc = re.match(r"^\s*(\d+)\s*[–\-:]\s*(\d+)", r.get("Score") or "")
            if not sc:
                continue
            d = datetime.strptime(r["Date"].strip(), "%Y-%m-%d").date()
            label = " ".join(filter(None, [r.get("Round"), r.get("Notes")]))
            rows.append(dict(season=season_of(d), competition="CZE1",
                             stage=stage_of(label) if label else None, round=_int(r.get("Wk")),
                             date=d.isoformat(), time=(r.get("Time") or "").strip()[:5] or None,
                             home_name=r["Home"].strip(), away_name=r["Away"].strip(),
                             ft_home=int(sc.group(1)), ft_away=int(sc.group(2)), ht_home=None, ht_away=None,
                             source="fbref"))
    elif "date" in fields and ("home_name" in fields or "home_id" in fields):   # jednotný formát
        for r in reader:
            if _int(r.get("ft_home")) is None:
                continue
            d = datetime.strptime(r["date"].strip(), "%Y-%m-%d").date()
            rows.append(dict(season=r.get("season") or season_of(d), competition=r.get("competition") or "CZE1",
                             stage=r.get("stage") or None, round=_int(r.get("round")), date=d.isoformat(),
                             time=r.get("time") or None, home_id=r.get("home_id") or None, away_id=r.get("away_id") or None,
                             home_name=r.get("home_name") or r.get("home_id"), away_name=r.get("away_name") or r.get("away_id"),
                             ft_home=_int(r["ft_home"]), ft_away=_int(r["ft_away"]),
                             ht_home=_int(r.get("ht_home")), ht_away=_int(r.get("ht_away")),
                             odds_home=_float(r.get("odds_home")), odds_draw=_float(r.get("odds_draw")),
                             odds_away=_float(r.get("odds_away")), source=r.get("source") or os.path.basename(path)))
    else:
        raise ValueError(f"{os.path.basename(path)}: neznámý formát CSV (sloupce {fields[:8]}…)")
    return rows


def read_file(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".txt":
        return read_openfootball_txt(path)
    if ext == ".json":
        return read_openfootball_json(path)
    if ext == ".csv":
        return read_csv(path)
    return []


# ---------------------------------------------------------------- zpracování
def infer_stages(rows):
    """Kde zdroj neříká fázi (FBref, CSV bez stage): zápasy, ve kterých už oba týmy odehrály
    celou základní část (2 × (počet týmů − 1) zápasů), jsou nadstavba (N)."""
    by_season = defaultdict(list)
    for r in rows:
        by_season[r["season"]].append(r)
    for ms in by_season.values():
        if all(r.get("stage") for r in ms):
            continue
        teams = {r["home_id"] for r in ms} | {r["away_id"] for r in ms}
        regular = 2 * (len(teams) - 1)
        played = defaultdict(int)
        for r in sorted(ms, key=lambda x: (x["date"], x.get("time") or "")):
            if not r.get("stage"):
                both_done = played[r["home_id"]] >= regular and played[r["away_id"]] >= regular
                r["stage"] = "N" if both_done else "Z"
            played[r["home_id"]] += 1
            played[r["away_id"]] += 1


def merge(rows):
    """Sloučí stejný zápas z více zdrojů (stejné datum ± 0 dní, domácí a hosté)."""
    out = {}
    for r in rows:
        key = (r["date"], r["home_id"], r["away_id"])
        if key not in out:
            out[key] = dict(r)
            continue
        cur = out[key]
        if (cur["ft_home"], cur["ft_away"]) != (r["ft_home"], r["ft_away"]):
            log.warning("Rozdílný výsledek %s %s–%s: %s:%s (%s) vs %s:%s (%s) – ponechávám první",
                        r["date"], r["home_id"], r["away_id"], cur["ft_home"], cur["ft_away"], cur["source"],
                        r["ft_home"], r["ft_away"], r["source"])
        for k in ("ht_home", "ht_away", "odds_home", "odds_draw", "odds_away", "time", "round"):
            if cur.get(k) is None and r.get(k) is not None:
                cur[k] = r[k]
        if cur.get("stage") in (None, "Z", "N") and r.get("stage") in ("T", "S", "P"):
            cur["stage"] = r["stage"]
        if r["source"] not in cur["source"].split("+"):
            cur["source"] += "+" + r["source"]
    return list(out.values())


def validate(rows):
    errors = []
    per_season = defaultdict(set)
    for r in rows:
        if r["home_id"] == r["away_id"]:
            errors.append(f"{r['date']}: stejný domácí a hostující tým ({r['home_name']}).")
        for k in ("ft_home", "ft_away"):
            if r[k] is None or not 0 <= r[k] <= 20:
                errors.append(f"{r['date']} {r['home_name']}–{r['away_name']}: nesmyslné skóre.")
        if r.get("ht_home") is not None and (r["ht_home"] > r["ft_home"] or r["ht_away"] > r["ft_away"]):
            errors.append(f"{r['date']} {r['home_name']}–{r['away_name']}: poločas je vyšší než konečný výsledek.")
        per_season[r["season"]].update([r["home_id"], r["away_id"]])
    for s, t in per_season.items():
        if not 12 <= len(t) <= 20:
            errors.append(f"Sezóna {s}: nečekaný počet týmů {len(t)}.")
    return errors


def run(raw_dir=RAW, out_csv=OUT_CSV, out_json=OUT_JSON, skip_season=None, teams=None):
    teams = teams or Teams()
    files = sorted(p for p in glob.glob(os.path.join(raw_dir, "**", "*"), recursive=True)
                   if os.path.isfile(p) and os.path.splitext(p)[1].lower() in (".txt", ".json", ".csv"))
    if not files:
        log.info("Ve složce history/raw nejsou žádné soubory – nic k importu.")
        return 0
    rows, unknown = [], defaultdict(set)
    for p in files:
        try:
            got = read_file(p)
        except Exception as e:  # noqa: BLE001
            log.error("%s: %s", os.path.relpath(p, ROOT), e)
            return 1
        log.info("%s: %d zápasů", os.path.relpath(p, raw_dir), len(got))
        for r in got:
            for side in ("home", "away"):
                tid = r.get(f"{side}_id") or teams.resolve(r[f"{side}_name"])
                if tid and tid not in teams.names:
                    tid = teams.resolve(tid)
                if not tid:
                    unknown[r[f"{side}_name"]].add(os.path.basename(p))
                r[f"{side}_id"] = tid
        rows += got
    if unknown:
        for name, srcs in sorted(unknown.items()):
            log.error("Neznámý tým '%s' (soubor %s) – doplň ho do aliases v history/teams.json", name, ", ".join(sorted(srcs)))
        return 1
    if skip_season:
        before = len(rows)
        rows = [r for r in rows if r["season"] != skip_season]
        if before != len(rows):
            log.info("Přeskočeno %d zápasů aktuální sezóny %s (bere se z API).", before - len(rows), skip_season)
    for r in rows:   # zápas 0:0 má i poločas 0:0 (OpenFootball ho u 0:0 nevypisuje)
        if r["ft_home"] == 0 and r["ft_away"] == 0 and r.get("ht_home") is None:
            r["ht_home"] = r["ht_away"] = 0
    infer_stages(rows)
    rows = merge(rows)
    errors = validate(rows)
    if errors:
        for e in errors[:30]:
            log.error("%s", e)
        log.error("Historie neprošla kontrolou – výstupy zůstávají beze změny.")
        return 1
    rows.sort(key=lambda r: (r["date"], r.get("time") or "", r["home_id"]))
    for r in rows:
        r["match_id"] = f"{r['date']}-{r['home_id']}-{r['away_id']}"
        r["home_name"], r["away_name"] = teams.names[r["home_id"]], teams.names[r["away_id"]]

    os.makedirs(os.path.dirname(out_csv), exist_ok=True)
    with open(out_csv, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in COLUMNS})

    fields = ["date", "season", "stage", "round", "home", "away", "fh", "fa", "hh", "ha", "oh", "od", "oa"]
    compact = [[r["date"], r["season"], r["stage"], r.get("round"), r["home_id"], r["away_id"], r["ft_home"], r["ft_away"],
                r.get("ht_home"), r.get("ht_away"), r.get("odds_home"), r.get("odds_draw"), r.get("odds_away")] for r in rows]
    seasons = defaultdict(int)
    for r in rows:
        seasons[r["season"]] += 1
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump({"competition": "CZE1", "seasons": dict(sorted(seasons.items())),
                   "teams": {tid: teams.names[tid] for tid in sorted({r["home_id"] for r in rows} | {r["away_id"] for r in rows})},
                   "fields": fields, "rows": compact}, f, ensure_ascii=False, separators=(",", ":"))
    for s, n in sorted(seasons.items()):
        log.info("Sezóna %s: %d zápasů", s, n)
    log.info("Hotovo: %d zápasů → history/matches.csv a history.json", len(rows))
    return 0


def load_history(path=OUT_JSON):
    """Načte history.json jako seznam zápasů ve formátu aplikace (pro model a tipy)."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        h = json.load(f)
    idx = {k: i for i, k in enumerate(h["fields"])}
    out = []
    for row in h["rows"]:
        out.append({"id": f"h{row[idx['date']]}-{row[idx['home']]}-{row[idx['away']]}",
                    "kickoff": row[idx["date"]] + "T15:00:00Z", "season": row[idx["season"]], "phase": row[idx["stage"]],
                    "round": row[idx["round"]], "hid": row[idx["home"]], "aid": row[idx["away"]],
                    "home": h["teams"][row[idx["home"]]], "away": h["teams"][row[idx["away"]]],
                    "hs": row[idx["fh"]], "as": row[idx["fa"]], "status": "FT", "prev": True, "hist": True})
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
            current = json.load(f).get("season")
    except OSError:
        current = None
    sys.exit(run(skip_season=current))
