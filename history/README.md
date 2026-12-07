# Historie zápasů (ruční import)

Aplikace umí použít historické zápasy 1. české ligy z jiných zdrojů. Z historie počítá **vzájemné zápasy (H2H)**, sílu týmů a tipy. Nemusí je tak stahovat z TheSportsDB.

## Jak přidat data
1. Stažený soubor nahraj do složky `history/raw/` (na GitHubu: **Add file → Upload files**, nebo přetáhni celou složku).
2. Hotovo. GitHub Action při dalším běhu soubory načte, sjednotí názvy týmů, zkontroluje je a vytvoří:
   - `history/matches.csv`: všechny zápasy v jednotném formátu (dá se otevřít v Excelu),
   - `history.json`: totéž v kompaktní podobě pro aplikaci.
3. Když import narazí na neznámý název týmu, Action skončí chybou a vypíše ho. Stačí ho doplnit do `aliases` správného týmu v `history/teams.json`.

Zápasy aktuální sezóny se z historie přeskakují, protože ty bere aplikace z API. Stejný zápas z více zdrojů se sloučí a doplní se poločas a kurzy.

## Podporované soubory
| Soubor | Zdroj | Poznámka |
|---|---|---|
| `*.txt` | [OpenFootball](https://github.com/openfootball/europe/tree/master/czech-republic) (`RRRR-RR_cz1.txt`) | licence CC0, má poločas a fáze nadstavby |
| `*.json` | OpenFootball [football.json](https://github.com/openfootball/football.json) (`cz.1.json`) | |
| `*.csv` | [FBref](https://fbref.com/en/comps/66/history/Czech-First-League-Seasons): stránka sezóny → **Scores & Fixtures** → nad tabulkou **Share & Export → Get table as CSV** → zkopírovat do souboru `fbref-RRRR-RR.csv` | bez poločasu, nadstavbu aplikace pozná sama |
| `*.csv` | jednotný formát (viz níže), např. ruční přepis s kurzy | |

**Už naimportováno (OpenFootball):** 2018/19, 2020/21, 2023/24, 2024/25.
**Chybí (doplnit z FBrefu ručním exportem):** 2016/17, 2017/18, 2019/20, 2021/22, 2022/23, 2025/26. FBref zakazuje automatické stahování, proto export dělej ručně, jednu stránku za druhou.

## Jednotný formát CSV
Hlavička (pořadí sloupců nevadí, nepovinné sloupce můžou chybět):

```
match_id,season,competition,stage,round,date,time,home_id,away_id,home_name,away_name,ft_home,ft_away,ht_home,ht_away,odds_home,odds_draw,odds_away,source
```

| Sloupec | Povinný | Význam |
|---|---|---|
| `date` | ano | datum `RRRR-MM-DD` |
| `home_name` / `away_name` nebo `home_id` / `away_id` | ano | tým (název z libovolného zdroje, nebo ID z `teams.json`) |
| `ft_home`, `ft_away` | ano | konečný výsledek |
| `ht_home`, `ht_away` | ne | poločas |
| `season` | ne | `2024-2025`; když chybí, určí se z data (červenec–červen) |
| `competition` | ne | `CZE1` = 1. liga |
| `stage` | ne | `Z` základní část, `T` skupina o titul, `S` skupina o záchranu, `P` play-off/baráž, `N` nadstavba (neurčeno); když chybí, dopočítá se |
| `round`, `time` | ne | kolo, čas výkopu `HH:MM` |
| `odds_home`, `odds_draw`, `odds_away` | ne | kurzy 1 / X / 2 (desetinné) |
| `source` | ne | odkud data jsou |

## Jednotná ID týmů
`history/teams.json` obsahuje pro každý klub ID (např. `slavia-praha`), zobrazovaný název a seznam aliasů ze všech zdrojů („Slavia Prague“, „SK Slavia Praha“…). Názvy se porovnávají bez diakritiky a bez zkratek FC/FK/SK/AC/MFK. Funguje to i u zkrácených názvů (FBref „České Budĕjov.“). Stejná ID dostávají i zápasy z TheSportsDB, takže historie se spáruje s aktuálními zápasy.

## Jak aplikace historii používá
- **Vzájemné zápasy (H2H) před zápasem:**
  - Bere jen zápasy obou týmů odehrané **před výkopem**, nejvýš **8 posledních** za **10 let**.
  - Novější zápas má větší váhu (váha se půlí každé 2 roky). Zápas se stejným domácím týmem má plnou váhu, s prohozenými týmy 0,8.
  - Z toho vychází vážený průměrný rozdíl skóre z pohledu domácích. Při malém počtu zápasů se „smrští“ k nule (přimíchají se 2 neutrální zápasy).
  - 1 gól průměrného rozdílu posune očekávané góly o ±5 %.
- **Síla týmů:** všechny zápasy za poslední 4 roky, váha se půlí každý rok. Pomáhá hlavně u týmů, které se do ligy vrátily.
- **Na stránce:** v detailu týmu → **Vzájemné zápasy** je bilance z celé historie a posledních 10 zápasů (i s poločasem).
- **Kurzy** se ukládají, ale tipy je zatím nepoužívají.

Zdroj dat OpenFootball: https://github.com/openfootball/europe (CC0 1.0).
