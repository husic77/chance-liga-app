"""Vytvoří ukázková testovací data (tests/sample-*.json).

Spuštění: python tests/make_sample.py
Data jsou vymyšlená (náhodné výsledky se stálým semínkem), jen se skutečnými názvy týmů.
Ukázková sezóna 2025-2026: základní část (30 kol) odehraná, v nadstavbě odehraná
kola 1–3, kola 4–5 jsou v budoucnu. Stránka je zobrazí přes adresu ...?demo=1
"""
import os
import random
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
from common import save_json, iso  # noqa: E402
from tips import generate  # noqa: E402

TEAMS = ["Slavia Prague", "Sparta Prague", "Viktoria Plzeň", "Slovan Liberec", "Mladá Boleslav", "Teplice",
         "Baník Ostrava", "Sigma Olomouc", "Hradec Králové", "Bohemians 1905", "Jablonec", "Pardubice",
         "Slovácko", "Zlín", "Zbrojovka Brno", "Artis Brno"]
STRENGTH = {t: 1.0 + (16 - i) * 0.05 for i, t in enumerate(TEAMS)}
NAMES = {"Slavia Prague": "Slavia Praha", "Sparta Prague": "Sparta Praha", "Bohemians 1905": "Bohemians Praha 1905"}


def round_robin(teams):
    t = teams[:]
    rounds = []
    for _ in range(len(t) - 1):
        rounds.append([(t[i], t[-1 - i]) for i in range(len(t) // 2)])
        t = [t[0]] + [t[-1]] + t[1:-1]
    return rounds


def score(rng, h, a):
    lam_h, lam_a = 1.45 * STRENGTH[h] / STRENGTH[a] ** 0.5, 1.1 * STRENGTH[a] / STRENGTH[h] ** 0.5
    def pois(lam):  # Knuthův algoritmus
        k, p, limit = 0, 1.0, 2.718281828 ** -lam
        while True:
            p *= rng.random()
            if p <= limit:
                return k
            k += 1
    return min(pois(lam_h), 6), min(pois(lam_a), 6)


def build():
    rng = random.Random(42)
    first = round_robin(TEAMS)
    rounds = first + [[(a, h) for h, a in r] for r in first]
    start = datetime(2025, 7, 19, 15, 0, tzinfo=timezone.utc)
    matches = []
    for r, pairs in enumerate(rounds, 1):
        for i, (h, a) in enumerate(pairs):
            ko = start + timedelta(days=7 * (r - 1), hours=2 * (i % 3))
            hs, as_ = score(rng, h, a)
            matches.append({"id": f"z{r:02d}{i}", "round": r, "phase": "Z", "kickoff": iso(ko), "home": h, "away": a,
                            "hs": hs, "as": as_, "status": "FT", "venue": ""})
    # pořadí po základní části (stačí body a skóre – jen pro rozdělení do skupin)
    pts = {t: [0, 0, 0] for t in TEAMS}
    for m in matches:
        for t, gf, ga in ((m["home"], m["hs"], m["as"]), (m["away"], m["as"], m["hs"])):
            pts[t][0] += 3 if gf > ga else 1 if gf == ga else 0
            pts[t][1] += gf - ga
            pts[t][2] += gf
    order = sorted(TEAMS, key=lambda t: pts[t], reverse=True)
    groups = [order[:6], order[10:]]
    n_start = start + timedelta(days=7 * 30 + 14)
    for g_i, g in enumerate(groups):
        for r, pairs in enumerate(round_robin(g)[:5], 1):
            for i, (h, a) in enumerate(pairs):
                ko = n_start + timedelta(days=7 * (r - 1), hours=2 * i + g_i)
                if r >= 4:
                    ko = datetime(2027, 5, 1 + 7 * (r - 4), 15 + i, 0, tzinfo=timezone.utc)
                hs, as_ = score(rng, h, a) if r <= 3 else (None, None)
                matches.append({"id": f"n{g_i}{r}{i}", "round": r, "phase": "N", "kickoff": iso(ko), "home": h,
                                "away": a, "hs": hs, "as": as_, "status": "FT" if r <= 3 else "NS", "venue": ""})
    return matches


def main():
    matches = build()
    data = {"updated": "2026-12-04T12:00:00Z", "league": "Chance Liga (ukázková data)", "season": "2025-2026",
            "previousSeason": None, "baseRounds": 30, "names": NAMES, "matches": matches, "previous": [],
            "foreign": []}
    save_json(os.path.join(HERE, "sample-data.json"), data)

    # tipy aplikace: kolo po kole tak, jak by je generovala Action (den před koly)
    tips = None
    for key in ["Z28", "Z29", "Z30", "N1", "N2", "N3", "N4"]:
        ms = [m for m in matches if f"{m['phase']}{m['round']}" == key]
        first = min(datetime.fromisoformat(m["kickoff"].replace("Z", "+00:00")) for m in ms)
        tips, _ = generate(data, tips, now=first - timedelta(days=1), days_ahead=1.5)
    tips["updated"] = "2026-12-04T12:00:00Z"
    save_json(os.path.join(HERE, "sample-tips.json"), tips)
    save_json(os.path.join(HERE, "sample-status.json"),
              {"lastRun": "2026-12-04T12:00:00Z", "ok": True, "errors": [], "warnings": [],
               "dataUpdated": "2026-12-04T12:00:00Z"})
    print(f"Hotovo: {len(matches)} zápasů, tipy pro {len(tips['rounds'])} kol.")


if __name__ == "__main__":
    main()
