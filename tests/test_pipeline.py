"""Testy stahování, kontroly dat, nadstavby, modelu a tipů – běží offline nad ukázkovými daty.

Spuštění: python -m unittest discover -s tests -v
"""
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import common  # noqa: E402
import fetch  # noqa: E402
from model import predict  # noqa: E402
from tips import generate  # noqa: E402

with open(os.path.join(HERE, "sample-data.json"), encoding="utf-8") as f:
    SAMPLE = json.load(f)


def matches():
    return copy.deepcopy(SAMPLE["matches"])


class TestValidate(unittest.TestCase):
    def test_sample_is_valid(self):
        errors, _ = fetch.validate(matches(), SAMPLE["season"])
        self.assertEqual(errors, [])

    def test_duplicate_id(self):
        ms = matches(); ms[1]["id"] = ms[0]["id"]
        self.assertTrue(any("Duplicitní" in e for e in fetch.validate(ms, "2025-2026")[0]))

    def test_team_twice_in_round(self):
        ms = matches(); ms[1]["home"] = ms[0]["home"]
        self.assertTrue(any("víckrát" in e for e in fetch.validate(ms, "2025-2026")[0]))

    def test_bad_score(self):
        ms = matches(); ms[0]["hs"] = 99
        self.assertTrue(any("skóre" in e for e in fetch.validate(ms, "2025-2026")[0]))

    def test_missing_one_score(self):
        ms = matches(); ms[0]["as"] = None
        self.assertTrue(fetch.validate(ms, "2025-2026")[0])

    def test_wrong_season_date(self):
        ms = matches(); ms[0]["kickoff"] = "2019-01-01T15:00:00Z"
        self.assertTrue(any("nepatří" in e for e in fetch.validate(ms, "2025-2026")[0]))

    def test_shrink_and_lost_results(self):
        ms = matches()
        self.assertTrue(any("klesl" in e for e in fetch.validate(ms[:100], "2025-2026", ms)[0]))
        lost = matches()
        for m in lost[:5]:
            m["hs"] = m["as"] = None
        self.assertTrue(any("zmizel" in e for e in fetch.validate(lost, "2025-2026", ms)[0]))

    def test_empty(self):
        self.assertTrue(fetch.validate([], "2025-2026")[0])


class TestPhases(unittest.TestCase):
    def test_nadstavba_detected_with_round_30(self):
        ms = matches()
        for m in ms:
            m.pop("phase")
        got = {m["id"]: m["phase"] for m in fetch.assign_phases(ms)}
        self.assertEqual(got, {m["id"]: m["phase"] for m in SAMPLE["matches"]})

    def test_nadstavba_detected_without_round_30(self):
        ms = [m for m in matches() if not (m["phase"] == "Z" and m["round"] >= 20)]
        expected = {m["id"]: m["phase"] for m in ms}
        for m in ms:
            m.pop("phase")
        got = {m["id"]: m["phase"] for m in fetch.assign_phases(ms)}
        self.assertEqual(got, expected)


class TestModel(unittest.TestCase):
    def test_prediction(self):
        ms = matches()
        target = next(m for m in ms if m["phase"] == "N" and m["round"] == 4)
        p = predict(target, ms)
        self.assertAlmostEqual(p["pH"] + p["pD"] + p["pA"], 1.0, delta=0.01)
        self.assertIsInstance(p["h"], int)
        self.assertIn("Šance", p["why"])

    def test_uses_only_past_matches(self):
        ms = matches()
        target = next(m for m in ms if m["id"] == "z050")
        p1 = predict(target, ms)
        later = [dict(m, hs=9, **{"as": 0}) if m["kickoff"] > target["kickoff"] else m for m in ms]
        self.assertEqual(p1, predict(target, later))


class TestTips(unittest.TestCase):
    def setUp(self):
        self.data = copy.deepcopy(SAMPLE)
        self.n4 = [m for m in self.data["matches"] if m["phase"] == "N" and m["round"] == 4]
        self.first = min(common.parse_ts(m["kickoff"]) for m in self.n4)

    def test_generated_before_round(self):
        tips, changed = generate(self.data, None, now=self.first - timedelta(days=2))
        self.assertTrue(changed)
        self.assertEqual(len(tips["rounds"]["N4"]["tips"]), len(self.n4))
        self.assertFalse(tips["rounds"]["N4"]["locked"])

    def test_not_too_early(self):
        tips, _ = generate(self.data, None, now=self.first - timedelta(days=30))
        self.assertNotIn("N4", tips["rounds"])

    def test_frozen_after_round_start(self):
        tips, _ = generate(self.data, None, now=self.first - timedelta(days=1))
        before = copy.deepcopy(tips["rounds"]["N4"]["tips"])
        # nová data (např. jiné výsledky) po začátku kola nesmí tipy změnit
        for m in self.data["matches"]:
            if m["phase"] == "N" and m["round"] == 3:
                m["hs"], m["as"] = 7, 0
        tips, _ = generate(self.data, tips, now=self.first + timedelta(minutes=5))
        self.assertEqual(tips["rounds"]["N4"]["tips"], before)
        self.assertTrue(tips["rounds"]["N4"]["locked"])

    def test_regenerated_before_start_with_new_data(self):
        tips, _ = generate(self.data, None, now=self.first - timedelta(days=3))
        t1 = tips["rounds"]["N4"]["generatedAt"]
        for m in self.data["matches"]:
            if m["phase"] == "N" and m["round"] == 3:
                m["hs"], m["as"] = 0, 5
        tips, changed = generate(self.data, tips, now=self.first - timedelta(days=1))
        self.assertTrue(changed)
        self.assertNotEqual(tips["rounds"]["N4"]["generatedAt"], t1)

    def test_late_added_match_gets_tip(self):
        tips, _ = generate(self.data, None, now=self.first - timedelta(days=1))
        late = dict(self.n4[0], id="late1", kickoff=common.iso(self.first + timedelta(days=3)))
        self.data["matches"].append(late)
        tips, _ = generate(self.data, tips, now=self.first + timedelta(hours=1))
        self.assertIn("late1", tips["rounds"]["N4"]["tips"])

    def test_missed_round_has_no_tips_for_started_matches(self):
        tips, _ = generate(self.data, None, now=self.first + timedelta(days=30))
        self.assertEqual(tips["rounds"]["N4"]["tips"], {})


class FakeApi:
    """Napodobí TheSportsDB nad ukázkovými daty; limit = po kolika dotazech přijde 429."""

    def __init__(self, data=None, limit=9, next_r=None, fail_round=None):
        self.data = data if data is not None else raw_matches()
        self.limit, self.calls, self.next_r, self.fail_round = limit, 0, next_r, fail_round

    def _tick(self):
        self.calls += 1
        if self.calls > self.limit:
            raise fetch.RateLimited("429")

    def next_round(self, league):
        self._tick()
        return self.next_r

    def round(self, league, season, r):
        self._tick()
        if r == self.fail_round:
            raise RuntimeError("API nedostupné")
        return [dict(m) for m in self.data if m["round"] == r and season == "2025-2026"]

    def foreign(self, teams):
        return []


def raw_matches():
    ms = matches()
    for m in ms:
        m.pop("phase")
    return ms


class TestRun(unittest.TestCase):
    """Celý běh fetch.py v dočasné složce."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        shutil.copy(os.path.join(HERE, "..", "config.json"), self.tmp)
        self.old_root = common.ROOT
        common.ROOT = self.tmp
        cfg = common.load_json("config.json")
        cfg["season"], cfg["previous_season"] = "2025-2026", None
        common.save_json("config.json", cfg)

    def tearDown(self):
        common.ROOT = self.old_root
        shutil.rmtree(self.tmp)

    def fill(self):
        for _ in range(10):
            self.assertEqual(fetch.run(api=FakeApi()), 0)
            if common.load_json("data.json")["fetch"]["complete"]:
                return
        self.fail("data se nedoplnila")

    def test_incremental_fill(self):
        self.assertEqual(fetch.run(api=FakeApi(next_r=17)), 0)
        d = common.load_json("data.json")
        self.assertFalse(d["fetch"]["complete"])
        self.assertIn(17, d["fetch"]["rounds"])          # aktuální kolo jako první
        self.assertLessEqual(len(d["fetch"]["rounds"]), 9)
        self.assertTrue(common.load_json("status.json")["ok"])
        self.fill()
        d = common.load_json("data.json")
        self.assertEqual(len(d["matches"]), len(SAMPLE["matches"]))
        self.assertEqual({m["id"]: m["phase"] for m in d["matches"]}, {m["id"]: m["phase"] for m in SAMPLE["matches"]})

    def test_complete_run_fetches_few_rounds(self):
        self.fill()
        api = FakeApi(limit=100, next_r=4)
        self.assertEqual(fetch.run(api=api), 0)
        self.assertLessEqual(api.calls, 8)

    def test_bad_data_keeps_old_file(self):
        self.fill()
        with open(os.path.join(self.tmp, "data.json"), "rb") as f:
            before = f.read()
        bad = raw_matches()
        for m in bad:
            if m["round"] == 4:
                m["hs"] = 99
        self.assertEqual(fetch.run(api=FakeApi(data=bad, limit=100, next_r=4)), 1)
        with open(os.path.join(self.tmp, "data.json"), "rb") as f:
            self.assertEqual(f.read(), before)
        st = common.load_json("status.json")
        self.assertFalse(st["ok"])
        self.assertTrue(st["errors"])

    def test_network_error_keeps_old_file(self):
        self.fill()
        self.assertEqual(fetch.run(api=FakeApi(next_r=5, fail_round=5)), 1)
        self.assertEqual(len(common.load_json("data.json")["matches"]), len(SAMPLE["matches"]))
        self.assertIn("API nedostupné", common.load_json("status.json")["errors"][0])

    def test_rate_limit_without_any_data_fails(self):
        self.assertEqual(fetch.run(api=FakeApi(limit=0)), 1)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "data.json")))


if __name__ == "__main__":
    unittest.main()
