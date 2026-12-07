# Chance Liga – tipovačka

Mobilní webová aplikace pro českou Chance Ligu 2026/27: tabulka (včetně nadstavby), výsledky a termíny, oblíbené týmy (výchozí Slavia) a tipovací hra proti aplikaci.

## Jak to funguje
- **GitHub Action** (2× denně, ráno a pozdě večer) stáhne data z TheSportsDB, zkontroluje je a uloží `data.json`. Veřejný klíč TheSportsDB po zhruba 10 dotazech odmítá další, proto jeden běh stáhne nejvýš 9 věcí: nejdřív aktuální kola, pak chybějící kola a nakonec minulou sezónu. Napoprvé se celá data doplní zhruba za 8 běhů (ručním spouštěním rychleji – mezi běhy nech aspoň 5 minut). Pak vygeneruje tipy aplikace do `tips.json` a výsledek běhu zapíše do `status.json`.
- **Stránka** (`index.html`) čte jen tyto tři soubory. Žádný API klíč ve stránce není.
- **Moje tipy** se ukládají v prohlížeči telefonu. V Nastavení je jde stáhnout jako soubor JSON a zase nahrát.

## Soubory
| Soubor | K čemu je |
|---|---|
| `index.html` | celá aplikace |
| `data.json`, `tips.json`, `status.json` | data, tipy aplikace a stav posledního stažení (vytváří Action) |
| `config.json` | liga, sezóna, české názvy týmů, zahraniční týmy (zatím vypnuté) |
| `scripts/fetch.py` | stažení a kontrola dat |
| `scripts/tips.py`, `scripts/model.py` | tipy aplikace (Poissonův model) |
| `history/` | ruční import historických zápasů (`raw/` = stažené soubory, `teams.json` = jednotná ID týmů) – viz `history/README.md` |
| `history.json` | importovaná historie pro aplikaci (vytváří Action) |
| `scripts/import_history.py`, `scripts/teams.py` | import historie, párování názvů týmů |
| `tests/` | testy a ukázková data (`tests/make_sample.py` je vytvoří znovu) |
| `.github/workflows/update.yml` | plán automatického běhu |
| `manifest.json`, `sw.js`, `icon*` | uložení na plochu telefonu |

## Nasazení krok za krokem

### 1. Repozitář
1. Přihlas se na https://github.com (nebo si zdarma založ účet).
2. Vpravo nahoře **+** → **New repository**.
3. **Repository name:** `chance-liga-app`, zvol **Public** (GitHub Pages zdarma funguje jen pro veřejné repozitáře), zaškrtni **Add a README file** → **Create repository**.

### 2. Nahrání souborů
1. V repozitáři klikni **Add file** → **Upload files**.
2. Rozbal zip a do okna přetáhni **obsah** rozbalené složky (všechny soubory i složky `scripts`, `tests` a `.github`).
3. Dole klikni **Commit changes**.
4. Zkontroluj, že v repozitáři vidíš složku `.github/workflows` se souborem `update.yml`.
   Pokud chybí (Windows ji někdy nepřetáhne): **Add file** → **Create new file**, do názvu napiš `.github/workflows/update.yml`, vlož obsah souboru ze zipu a dej **Commit changes**.

### 3. Povolení zápisu pro Actions (důležité)
1. **Settings** (ozubené kolo nahoře v repozitáři) → vlevo **Actions** → **General**.
2. Nahoře v **Actions permissions** nech **Allow all actions and reusable workflows**.
3. Sjeď dolů na **Workflow permissions** → zvol **Read and write permissions** → **Save**.
   Bez toho Action nemůže uložit `data.json` a skončí chybou „Permission denied“ / „403“.

### 4. První stažení dat
1. Záložka **Actions**. Pokud se objeví tlačítko **I understand my workflows, go ahead and enable them**, klikni na něj.
2. Vlevo **Aktualizace dat** → vpravo **Run workflow** → zelené **Run workflow**.
3. Počkej asi 1 minutu, až bude u běhu zelená fajfka ✅. První běh stáhne aktuální kola, zbytek se doplní dalšími běhy.
4. V repozitáři přibudou `data.json`, `status.json` a (pokud je do 8 dní kolo) `tips.json`.
   Když je u běhu červený křížek ❌, klikni na něj → krok **Stáhnout a zkontrolovat data** ukáže důvod. Stará data zůstanou zachovaná.

### 5. Zapnutí webu (GitHub Pages)
1. **Settings** → vlevo **Pages**.
2. **Source:** **Deploy from a branch**, **Branch:** `main`, složka **/(root)** → **Save**.
3. Za 1–2 minuty se nahoře objeví adresa `https://TVOJE-JMENO.github.io/chance-liga-app/`.
4. Ukázka s vymyšlenými daty (i s nadstavbou): stejná adresa s `?demo=1` na konci.

### 6. Na plochu telefonu
- **Android (Chrome):** otevři adresu → menu ⋮ → **Přidat na plochu** / **Nainstalovat aplikaci**.
- **iPhone (Safari):** tlačítko Sdílet → **Přidat na plochu**.

Hotovo. Data se dál aktualizují sama 2× denně – kolem 6:40 a 23:35 (v letním čase o hodinu později; GitHub může běh o pár minut posunout). GitHub ti pošle e-mail, když běh selže.

### Volitelné: vlastní API klíč
Používá se veřejný bezplatný klíč `123`. Pokud si někdy koupíš vlastní: **Settings** → **Secrets and variables** → **Actions** → **New repository secret**, název `THESPORTSDB_KEY`, hodnota = klíč.

## Pravidla (ověřeno z oficiálních zdrojů)
- **Průběžné pořadí** při rovnosti bodů: brankový rozdíl, pak vstřelené branky – Soutěžní řád FAČR § 17 odst. 4.
- **Pořadí po 30. kole:** body, vzájemné zápasy (body, rozdíl, branky), celkový rozdíl, branky, fair-play, los – Rozpis celostátních soutěží LFA 2026/2027, čl. 3.1.
- **Nadstavba:** skupina o titul (1.–6.) a o záchranu (11.–16.) jednokolově s přenesenými body, 7.–10. play-off na dva zápasy (čl. 2.5). Konečné pořadí ve skupinách při rovnosti bodů: body ze základní části, vzájemné zápasy v základní části, rozdíl a branky z celé soutěže, fair-play, los (čl. 3.2).
- Fair-play tabulka v datech není – takovou shodu aplikace označí hvězdičkou.

## Tipy aplikace
- Generuje je Action, nejdřív 8 dní před prvním zápasem kola. Do začátku kola se při každém běhu přepočítají z nejnovějších dat (s časem vygenerování).
- Výkopem prvního zápasu kola se tipy **zamknou a už se nepřepisují**. Přeložený zápas, který do kola přibude později, dostane tip dodatečně (před svým výkopem).
- Moje tipy se zamykají výkopem každého zápasu.

## Omezení zdroje dat (TheSportsDB zdarma)
- Kola nadstavby čísluje znovu od 1 – aplikace je rozpozná podle data.
- Zápasy play-off o 7.–10. místo v datech nejsou.
- Podmínky: bezplatný klíč je určen pro vývoj a osobní projekty, aplikaci nelze bez placeného tarifu publikovat v obchodě s aplikacemi, API se nesmí přeprodávat, uvedení zdroje je dobrovolné (stránka ho uvádí). Loga týmů se kvůli licencím obrázků nepoužívají.
