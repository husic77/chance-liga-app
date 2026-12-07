"""Vygeneruje tipy aplikace do tips.json.

Pravidla:
- Kolo, které ještě nezačalo a jeho první zápas je do N dní (config tip_days_ahead),
  dostane tipy na všechny zápasy. Při každém běhu před začátkem kola se tipy
  přepočítají z nejnovějších dat (uloží se čas vygenerování).
- Jakmile kolo začne (výkop prvního zápasu), tipy kola se už NIKDY nepřepisují.
- Zápas, který do už začatého kola přibyl (např. přeložený) a ještě se nehrál,
  dostane tip dodatečně; existující tipy zůstávají.
- Zápas, který začal dřív, než aplikace stihla tipovat, tip nemá.
"""
import logging
import os
import sys
from collections import defaultdict
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_json, save_json, now_utc, iso, parse_ts, is_postponed, round_key  # noqa: E402
from model import predict  # noqa: E402
from teams import add_team_ids, dedupe  # noqa: E402
from import_history import load_history  # noqa: E402

log = logging.getLogger("tips")


def generate(data, tips, now=None, days_ahead=8, history=None):
    now = now or now_utc()
    season = data["season"]
    if not tips or tips.get("season") != season:
        if tips and tips.get("rounds"):
            log.info("Nová sezóna – staré tipy přesouvám do archivu.")
        old = dict(tips or {})
        archive = old.pop("archive", [])
        if old.get("rounds"):
            archive.append(old)
        tips = {"season": season, "rounds": {}, "archive": archive}
    rounds = tips.setdefault("rounds", {})
    current = [dict(m) for m in data["matches"]]
    previous = [dict(m, prev=True) for m in data.get("previous", [])]
    add_team_ids(current + previous)
    # aktuální sezóna > minulá z API > importovaná historie (stejný zápas jen jednou)
    allm = dedupe(current, previous, history or [])
    names = data.get("names", {})

    groups = defaultdict(list)
    for m in current:
        if not is_postponed(m) and parse_ts(m["kickoff"]):
            groups[round_key(m)].append(m)

    changed = False
    for key, ms in groups.items():
        first = min(parse_ts(m["kickoff"]) for m in ms)
        entry = rounds.get(key)
        if now < first:
            if first - now > timedelta(days=days_ahead):
                continue
            new = {m["id"]: dict(predict(m, allm, names, now), generatedAt=iso(now)) for m in ms}
            old_vals = {k: (v["h"], v["a"], v["why"]) for k, v in (entry or {}).get("tips", {}).items()}
            new_vals = {k: (v["h"], v["a"], v["why"]) for k, v in new.items()}
            if old_vals != new_vals:
                rounds[key] = {"firstKickoff": iso(first), "generatedAt": iso(now), "locked": False, "tips": new}
                changed = True
                log.info("%s: tipy vygenerovány (%d zápasů).", key, len(new))
        else:
            entry = entry or {"firstKickoff": iso(first), "generatedAt": None, "tips": {}}
            if not entry.get("locked"):
                entry["locked"] = True
                changed = True
            for m in ms:  # dodatečné tipy jen pro zápasy, které ještě nezačaly
                if m["id"] not in entry["tips"] and now < parse_ts(m["kickoff"]):
                    entry["tips"][m["id"]] = dict(predict(m, allm, names, now), generatedAt=iso(now))
                    changed = True
                    log.info("%s: dodatečný tip pro zápas %s.", key, m["id"])
            rounds[key] = entry
    return tips, changed


def main():
    data = load_json("data.json")
    if not data:
        log.warning("data.json neexistuje – tipy negeneruji.")
        return 0
    cfg = load_json("config.json", {})
    history = load_history()
    if history:
        log.info("Historie: %d zápasů z history.json.", len(history))
    tips, changed = generate(data, load_json("tips.json"), days_ahead=cfg.get("tip_days_ahead", 8), history=history)
    if changed:
        tips["updated"] = iso(now_utc())
        save_json("tips.json", tips)
        log.info("tips.json uložen.")
    else:
        log.info("Tipy beze změny.")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sys.exit(main())
