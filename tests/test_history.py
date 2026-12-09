"""Testy importu historie, jednotných ID týmů a vzájemných zápasů (H2H) v modelu."""
import csv
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import import_history as ih  # noqa: E402
from model import h2h_summary, predict  # noqa: E402
from teams import Teams, add_team_ids, dedupe  # noqa: E402

TEAMS = Teams()


class TestTeams(unittest.TestCase):
    def test_aliases(self):
        for name, tid in [("Slavia Prague", "slavia-praha"), ("SK Slavia Praha", "slavia-praha"),
                          ("AC Sparta Praha", "sparta-praha"), ("Viktoria Plzen", "viktoria-plzen"),
                          ("FC Fastav Zlín", "zlin"), ("1.FC Slovácko", "slovacko"), ("1. FC Slovácko", "slovacko"),
                          ("České Budĕjov.", "ceske-budejovice"), ("Hradec Kralove", "hradec-kralove"),
                          ("FK Mlada Boleslav", "mlada-boleslav"), ("Bohemians 1905", "bohemians-1905"),
                          ("Zbrojovka Brno", "zbrojovka-brno"), ("Artis Brno", "artis-brno")]:
            self.assertEqual(TEAMS.resolve(name), tid, name)

    def test_unknown(self):
        self.assertIsNone(TEAMS.resolve("Real Madrid"))

    def test_current_thesportsdb_names(self):
        # názvy, které TheSportsDB používá v sezónách 2025/26 a 2026/27
        for n in ["Viktoria Plzeň", "Slovan Liberec", "Zlín", "Baník Ostrava", "Teplice", "Bohemians 1905",
                  "Zbrojovka Brno", "Sparta Prague", "Slavia Prague", "Slovácko", "Jablonec", "Sigma Olomouc",
                  "Hradec Králové", "Pardubice", "Artis Brno", "Mladá Boleslav", "Karviná", "Dukla Praha"]:
            self.assertIsNotNone(TEAMS.resolve(n), n)


class TestReaders(unittest.TestCase):
    def test_openfootball_old(self):
        rows = ih.read_openfootball_txt(os.path.join(FIX, "old.txt"))
        self.assertEqual(len(rows), 5)
        r = rows[2]
        self.assertEqual((r["date"], r["time"], r["ft_home"], r["ht_home"]), ("2018-07-21", "17:00", 0, None))
        self.assertEqual([x["stage"] for x in rows], ["Z", "Z", "Z", "T", "P"])
        self.assertEqual(rows[3]["date"], "2019-05-05")
        self.assertEqual(rows[4]["date"], "2019-06-01")   # rok doplněn podle sezóny
        self.assertEqual(rows[0]["season"], "2018-2019")

    def test_openfootball_new(self):
        rows = ih.read_openfootball_txt(os.path.join(FIX, "new.txt"))
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0]["home_name"], rows[0]["away_name"], rows[0]["ft_home"], rows[0]["ht_home"]),
                         ("FK Teplice", "Bohemians 1905", 3, 1))
        self.assertEqual(rows[1]["time"], "17:00")          # čas převzat z předchozího řádku

    def test_fbref(self):
        rows = ih.read_csv(os.path.join(FIX, "fbref.csv"))
        self.assertEqual(len(rows), 2)                      # neodehraný zápas a prázdné řádky přeskočeny
        self.assertEqual((rows[0]["ft_home"], rows[0]["ft_away"], rows[0]["season"]), (3, 1, "2021-2022"))
        self.assertEqual(rows[1]["home_name"], "České Budĕjov.")

    def test_canonical_with_odds(self):
        rows = ih.read_csv(os.path.join(FIX, "canonical.csv"))
        self.assertEqual(rows[0]["odds_away"], 1.8)
        self.assertEqual(rows[0]["home_id"], "dukla-praha")


class TestRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.raw = os.path.join(self.tmp, "raw")
        os.makedirs(self.raw)
        self.csv = os.path.join(self.tmp, "matches.csv")
        self.json = os.path.join(self.tmp, "history.json")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_import(self, *files, skip=None):
        for f in files:
            shutil.copy(os.path.join(FIX, f), self.raw)
        return ih.run(self.raw, self.csv, self.json, skip_season=skip, teams=TEAMS)

    def test_merge_sources_and_outputs(self):
        # stejný zápas z OpenFootball (poločas) a z CSV s kurzy -> jeden řádek s obojím
        self.assertEqual(self.run_import("old.txt", "canonical.csv"), 1)   # málo týmů v sezóně = chyba kontroly
        ih_validate = ih.validate
        try:
            ih.validate = lambda rows: []
            self.assertEqual(self.run_import(), 0)
        finally:
            ih.validate = ih_validate
        with open(self.csv, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        dukla = [r for r in rows if r["home_id"] == "dukla-praha"][0]
        self.assertEqual((dukla["ht_home"], dukla["odds_home"], dukla["source"]), ("1", "4.5", "betexplorer+openfootball"))
        sparta = [r for r in rows if r["home_id"] == "sparta-praha"][0]
        self.assertEqual((sparta["ht_home"], sparta["ht_away"]), ("0", "0"))   # 0:0 => poločas 0:0
        with open(self.json, encoding="utf-8") as f:
            h = json.load(f)
        self.assertEqual(h["seasons"], {"2018-2019": 5})
        self.assertEqual(len(ih.load_history(self.json)), 5)

    def test_unknown_team_fails(self):
        with open(os.path.join(self.raw, "x.csv"), "w", encoding="utf-8") as f:
            f.write("date,home_name,away_name,ft_home,ft_away\n2019-08-01,Real Madrid,Slavia Praha,1,0\n")
        self.assertEqual(ih.run(self.raw, self.csv, self.json, teams=TEAMS), 1)
        self.assertFalse(os.path.exists(self.json))

    def test_full_openfootball_season_if_present(self):
        src = os.path.join(HERE, "..", "history", "raw")
        if not os.path.isdir(src):
            self.skipTest("bez history/raw")
        self.assertEqual(ih.run(src, self.csv, self.json, teams=TEAMS), 0)
        # každá sezóna je celá: každý tým odehrál aspoň celou základní část (30 kol; 2020/21 se 18 týmy 34 kol)
        with open(self.csv, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        played = {}
        for r in rows:
            for t in (r["home_id"], r["away_id"]):
                played[(r["season"], t)] = played.get((r["season"], t), 0) + 1
        short = {k: n for k, n in played.items() if n < 30}
        self.assertEqual(short, {}, "neúplné sezóny")


class TestStages(unittest.TestCase):
    def test_infer_nadstavba_without_labels(self):
        teams = [f"t{i}" for i in range(4)]       # 4 týmy -> základní část 6 zápasů na tým
        rows, day = [], 1
        for k in range(2):
            for i in range(4):
                for j in range(i + 1, 4):
                    h, a = (teams[i], teams[j]) if k == 0 else (teams[j], teams[i])
                    rows.append(dict(season="2019-2020", date=f"2019-08-{day:02d}", home_id=h, away_id=a, stage=None))
                    day += 1
        rows.append(dict(season="2019-2020", date="2019-09-30", home_id="t0", away_id="t1", stage=None))
        ih.infer_stages(rows)
        self.assertEqual([r["stage"] for r in rows].count("Z"), 12)
        self.assertEqual(rows[-1]["stage"], "N")


def m(date, home, away, hs, as_):
    return {"kickoff": f"{date}T15:00:00Z", "home": home, "away": away, "hs": hs, "as": as_, "status": "FT"}


class TestH2H(unittest.TestCase):
    def test_ids_join_history_and_api(self):
        api = [m("2026-08-01", "Slavia Prague", "Sparta Prague", 2, 0)]
        hist = [dict(m("2019-03-01", "Slavia Praha", "Sparta Praha", 1, 1), hid="slavia-praha", aid="sparta-praha")]
        add_team_ids(api, TEAMS)
        allm = dedupe(api, hist)
        cutoff = datetime(2026, 12, 1, tzinfo=timezone.utc)
        eff, s = h2h_summary("slavia-praha", "sparta-praha", allm, cutoff)
        self.assertEqual(s["n"], 2)
        self.assertEqual((s["w"], s["d"], s["l"]), (1, 1, 0))
        self.assertGreater(eff, 0)

    def test_recent_and_same_venue_weigh_more(self):
        cutoff = datetime(2026, 12, 1, tzinfo=timezone.utc)
        old_win = [dict(m("2017-01-01", "A", "B", 3, 0))]
        new_win = [dict(m("2026-06-01", "A", "B", 3, 0))]
        reversed_win = [dict(m("2026-06-01", "B", "A", 0, 3))]
        e_old, _ = h2h_summary("A", "B", old_win, cutoff)
        e_new, _ = h2h_summary("A", "B", new_win, cutoff)
        e_rev, _ = h2h_summary("A", "B", reversed_win, cutoff)
        self.assertGreater(e_new, e_rev)
        self.assertGreater(e_rev, e_old)
        self.assertEqual(h2h_summary("A", "B", [dict(m("2010-01-01", "A", "B", 3, 0))], cutoff)[1], None)  # > 10 let

    def test_dedupe_prefers_first_group(self):
        a = dict(m("2025-08-01", "Slavia Prague", "Sparta Prague", 2, 0), hid="slavia-praha", aid="sparta-praha")
        b = dict(m("2025-08-01", "Slavia Praha", "Sparta Praha", 9, 9), hid="slavia-praha", aid="sparta-praha")
        self.assertEqual(dedupe([a], [b]), [a])

    def test_predict_mentions_history(self):
        hist = [dict(m(f"20{y}-0{k}-10", "Slavia Praha", "Sparta Praha", 2, 1), hid="slavia-praha", aid="sparta-praha")
                for y in (19, 20, 23, 24) for k in (3, 5)]
        target = {"kickoff": "2026-12-12T15:00:00Z", "home": "Slavia Prague", "away": "Sparta Prague",
                  "hs": None, "as": None, "status": "NS"}
        add_team_ids([target], TEAMS)
        p = predict(target, hist)
        self.assertIn("od roku 2019", p["why"])
        self.assertGreater(p["pH"], p["pA"])


if __name__ == "__main__":
    unittest.main()
