"""Statistický model tipu aplikace (Poissonovo rozdělení).

Vstupy: průměry vstřelených/obdržených gólů doma a venku (váha klesá s časem – poločas
rozpadu 1 rok, takže loňské zápasy mají váhu 0,5, předloňské 0,25…), domácí výhoda
(z ligových průměrů), forma (posledních 5 zápasů) a vzájemné zápasy (H2H, i z importované
historie). Používají se jen zápasy odehrané PŘED výkopem tipovaného zápasu.
Týmy se párují podle jednotných ID (hid/aid), když chybí, podle názvu.
"""
import math

from common import is_finished, parse_ts

K = 4                 # "smrštění" k ligovému průměru (kolik fiktivních průměrných zápasů přidáme)
HALF_LIFE_DAYS = 365  # síla týmů: váha zápasu se každý rok půlí
MAX_AGE_DAYS = 4 * 365
H2H_MAX = 8           # vzájemné zápasy: nejvýš 8 posledních …
H2H_YEARS = 10        # … z posledních 10 let
H2H_HALF_LIFE = 730   # váha H2H se půlí za 2 roky
H2H_REVERSED = 0.8    # zápas s opačným domácím/hostem má menší váhu
H2H_PRIOR = 2         # kolik "neutrálních" zápasů přimícháme (málo H2H = slabý vliv)
H2H_EFFECT = 0.05     # 1 gól průměrného rozdílu = ±5 % očekávaných gólů


def _ko(m):
    return parse_ts(m["kickoff"])


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _dec(x):
    return f"{x:.1f}".replace(".", ",")


def _pct(x):
    return f"{round(x * 100)} %"


def hid(m):
    return m.get("hid") or m["home"]


def aid(m):
    return m.get("aid") or m["away"]


def _result(team, m):
    gf = m["hs"] if hid(m) == team else m["as"]
    ga = m["as"] if hid(m) == team else m["hs"]
    return "V" if gf > ga else "P" if gf < ga else "R"


def form(team, history, n=5):
    ms = sorted((m for m in history if team in (hid(m), aid(m))), key=_ko)[-n:]
    return [_result(team, m) for m in ms]


def h2h_summary(home, away, history, cutoff):
    """Vzájemné zápasy před výkopem: posledních H2H_MAX za H2H_YEARS let.
    Vrací vážený průměrný rozdíl skóre z pohledu domácího týmu (zápasy se stejným
    domácím mají plnou váhu, s prohozenými týmy 0,8; váha klesá s časem),
    "smrštěný" k nule podle počtu zápasů, a souhrn pro vysvětlení."""
    ms = [m for m in history if {hid(m), aid(m)} == {home, away}
          and (cutoff - _ko(m)).days <= H2H_YEARS * 365]
    ms = sorted(ms, key=_ko, reverse=True)[:H2H_MAX]
    if not ms:
        return 0.0, None
    sw = swd = 0.0
    w_, d_, l_, gf, ga = 0, 0, 0, 0, 0
    for m in ms:
        same = hid(m) == home
        diff = (m["hs"] - m["as"]) if same else (m["as"] - m["hs"])
        w = 0.5 ** ((cutoff - _ko(m)).days / H2H_HALF_LIFE) * (1.0 if same else H2H_REVERSED)
        sw += w
        swd += w * diff
        gf += m["hs"] if same else m["as"]
        ga += m["as"] if same else m["hs"]
        w_ += diff > 0; d_ += diff == 0; l_ += diff < 0  # noqa: E702
    eff = _clamp(swd / sw, -2, 2) * sw / (sw + H2H_PRIOR)
    return eff, {"n": len(ms), "since": min(_ko(m) for m in ms).year, "w": w_, "d": d_, "l": l_,
                 "gf": gf, "ga": ga, "last": ms[0], "eff": eff}


def pl(n, one, few, many):
    """Český tvar podle počtu: 1 výhra, 2–4 výhry, 0/5+ výher."""
    return f"{n} {one if n == 1 else few if 2 <= n <= 4 else many}"


def poisson(k, lam):
    return math.exp(-lam) * lam ** k / math.factorial(k)


def predict(match, all_matches, names=None, now=None):
    names = names or {}
    cz = lambda t: names.get(t, t)  # noqa: E731
    cutoff = _ko(match)
    hist = [m for m in all_matches if is_finished(m, now) and _ko(m) and _ko(m) < cutoff]
    home, away = hid(match), aid(match)

    W = HG = AG = 0.0
    T = {}

    def tt(t):
        return T.setdefault(t, dict(hn=0.0, hgf=0.0, hga=0.0, an=0.0, agf=0.0, aga=0.0))

    for m in hist:
        age = (cutoff - _ko(m)).days
        if age > MAX_AGE_DAYS:
            continue
        w = 0.5 ** (age / HALF_LIFE_DAYS)
        W += w; HG += w * m["hs"]; AG += w * m["as"]
        h, a = tt(hid(m)), tt(aid(m))
        h["hn"] += w; h["hgf"] += w * m["hs"]; h["hga"] += w * m["as"]
        a["an"] += w; a["agf"] += w * m["as"]; a["aga"] += w * m["hs"]

    avg_h = HG / W if W >= 10 else 1.55
    avg_a = AG / W if W >= 10 else 1.15
    H, A = tt(home), tt(away)
    att_h = (H["hgf"] + K * avg_h) / ((H["hn"] + K) * avg_h)
    def_h = (H["hga"] + K * avg_a) / ((H["hn"] + K) * avg_a)
    att_a = (A["agf"] + K * avg_a) / ((A["an"] + K) * avg_a)
    def_a = (A["aga"] + K * avg_h) / ((A["an"] + K) * avg_h)
    lh = avg_h * att_h * def_a
    la = avg_a * att_a * def_h

    fh, fa = form(home, hist), form(away, hist)
    ppg = lambda f: sum(3 if r == "V" else 1 if r == "R" else 0 for r in f) / len(f) if f else 1.4  # noqa: E731
    f_h = _clamp(1 + 0.06 * (ppg(fh) - 1.4), 0.9, 1.1)
    f_a = _clamp(1 + 0.06 * (ppg(fa) - 1.4), 0.9, 1.1)
    lh *= f_h / math.sqrt(f_a)
    la *= f_a / math.sqrt(f_h)

    d, hs = h2h_summary(home, away, hist, cutoff)
    lh *= 1 + H2H_EFFECT * d
    la *= 1 - H2H_EFFECT * d
    lh, la = _clamp(lh, 0.2, 4), _clamp(la, 0.2, 4)

    p = {"H": 0.0, "D": 0.0, "A": 0.0}
    best = {"H": (0, 0, -1), "D": (0, 0, -1), "A": (0, 0, -1)}
    for i in range(9):
        for j in range(9):
            pr = poisson(i, lh) * poisson(j, la)
            o = "H" if i > j else "A" if i < j else "D"
            p[o] += pr
            if pr > best[o][2]:
                best[o] = (i, j, pr)
    o = "H" if p["H"] >= p["D"] and p["H"] >= p["A"] else "A" if p["A"] >= p["D"] else "D"

    per = lambda g, n: _dec(g / n) if n else "–"  # noqa: E731
    lead = {"H": f"Favoritem jsou domácí {cz(match['home'])}.",
            "A": f"Favoritem jsou hosté {cz(match['away'])}.",
            "D": "Vyrovnaný zápas, model čeká remízu."}[o]
    why = " ".join([
        lead,
        f"{cz(match['home'])} doma dává {per(H['hgf'], H['hn'])} a dostává {per(H['hga'], H['hn'])} gólu na zápas, "
        f"{cz(match['away'])} venku dává {per(A['agf'], A['an'])} a dostává {per(A['aga'], A['an'])}.",
        f"Forma: {cz(match['home'])} {''.join(fh) or '–'}, {cz(match['away'])} {''.join(fa) or '–'}.",
        (f"Vzájemné zápasy ({pl(hs['n'], 'poslední zápas', 'poslední zápasy', 'posledních zápasů')} od roku {hs['since']}): "
         f"{cz(match['home'])} {pl(hs['w'], 'výhra', 'výhry', 'výher')}, {pl(hs['d'], 'remíza', 'remízy', 'remíz')}, "
         f"{pl(hs['l'], 'prohra', 'prohry', 'proher')}, skóre {hs['gf']}:{hs['ga']}; "
         f"naposledy {_ko(hs['last']).strftime('%-d. %-m. %Y')} {cz(hs['last']['home'])} – {cz(hs['last']['away'])} "
         f"{hs['last']['hs']}:{hs['last']['as']}.") if hs else "Vzájemné zápasy v datech nejsou.",
        f"Očekávané góly {_dec(lh)} : {_dec(la)}. Šance: výhra domácích {_pct(p['H'])}, "
        f"remíza {_pct(p['D'])}, výhra hostů {_pct(p['A'])}.",
    ])
    return {"h": best[o][0], "a": best[o][1], "pH": round(p["H"], 3), "pD": round(p["D"], 3),
            "pA": round(p["A"], 3), "why": why}
