# Zadání: aplikace o české Chance Lize s tipovací hrou

## Cíl
Jednoduchá mobilní webová aplikace (jedna stránka, hostovaná na GitHub Pages, jde uložit na plochu telefonu) jen pro **českou fotbalovou ligu (Chance Liga, sezóna 2026/27)**. Uživatel si nastaví oblíbený tým (Slavia). Součástí je hra: před každým kolem natipuje přesné výsledky uživatel i aplikace, po odehrání se tipy vyhodnotí a porovnají.

Jazyk aplikace: čeština.

## Fáze 0 – nejdřív ověř zdroje dat (než začneš kódovat)
Zjisti a **prakticky otestuj** (reálné dotazy), který zdroj dnes zdarma dodá data Chance Ligy pro aktuální sezónu 2026/27. Výstup: krátká tabulka „zdroj / co funguje / limity / cena“ a doporučení.

Kandidáti, které jsem našel (nutno ověřit, nic z toho není potvrzené):
- **TheSportsDB** – má Czech First League (league id 4631), bezplatný klíč. Ověř, zda vrací aktuální sezónu 2026/27 (výsledky, termíny, tabulku) a jaké má limity free verze.
- **API-Football (api-sports.io)** – free plán 100 požadavků/den, uvádí i předzápasové kurzy. Údajně ale free plán pokrývá jen sezóny 2022–2024, tedy aktuální sezónu možná ne. Ověř.
- **Sportmonks** – česká liga je v placených plánech (od cca 24–29 €/měsíc), free plán má jen dánskou a skotskou ligu. Kurzy jsou v placených balíčcích.
- **TheStatsAPI** – má Czech First League včetně 26/27 a 7 sezón historie, ale jen 7denní zkušební verzi.
- **FootyStats** – má českou ligu, CSV/JSON; ověř podmínky free přístupu.
- **football-data.org** – česká liga ve free plánu pravděpodobně není a kurzy nemá; zahrnout jen pro úplnost.

Ověř také, zda stejný zdroj pokryje několik oblíbených týmů z jiných lig, a spočítej, kolik požadavků denně aplikace spotřebuje (celá česká liga + 3–5 oblíbených týmů), aby se vešla do bezplatného limitu. Počítej s tím, že data se stahují jen několikrát denně a stránka čte uložený `data.json`.

Kurzy: ber jako **volitelný bonus**. Pokud se neověří bezplatný zdroj, aplikace musí fungovat bez nich.

Pokud žádný zdarma použitelný zdroj nevyjde, navrhni nejlevnější variantu a zeptej se mě, než ji zvolíš.

## Funkce (verze 1)
1. **Tabulka** ligy.
2. **Výsledky a termíny** zápasů po kolech.
3. **Oblíbené týmy** (výchozí Slavia, maximálně pár, např. 3–5): zvýrazněné v tabulce, vlastní přehled (forma posledních 5 zápasů, domácí/venkovní bilance, nejbližší zápasy). Aplikace je hlavně pro českou ligu, ale oblíbený tým může být i z jiné ligy – pro něj stačí zobrazit jen nejbližší zápasy, poslední výsledky a formu (bez celé tabulky a tipovací hry).
4. **Statistiky týmu:** vstřelené/obdržené góly, forma, vzájemné zápasy dvou týmů (pokud to zdroj dat umožní).
5. **Tipovací hra proti aplikaci:**
   - před kolem zadám přesné výsledky všech zápasů kola, aplikace vygeneruje své tipy,
   - po odehrání se vyhodnotí: 3 body přesný výsledek, 1 bod správný vítěz/remíza, 0 jinak,
   - průběžné skóre „já vs. aplikace“ za kolo i celkově, historie kol,
   - tipy se ukládají (localStorage), aby po zavření nezmizely; tipy nejdou měnit po začátku zápasu.
6. **Tip aplikace** = statistický model (Poissonovo rozdělení z průměrů vstřelených/obdržených gólů, domácí výhoda, forma, vzájemné zápasy; kurzy jako doplňující vstup, pokud jsou dostupné). U každého tipu krátké vysvětlení („proč“) generované šablonou. Volání AI/jazykového modelu až později, ne ve verzi 1.

## Technická omezení
- Jeden soubor `index.html` (nebo minimum souborů), bez build kroku, funguje na mobilu.
- **API klíč nesmí být viditelný ve stránce.** Doporučené řešení: GitHub Action na plánu (např. několikrát denně a po zápasech) stáhne data a uloží je jako `data.json` do repozitáře; stránka čte jen tento soubor. Pokud zdroj nepotřebuje klíč, může volat přímo, ale respektuj limity (cache).
- Respektuj denní/minutové limity zdroje a licenční podmínky.
- Při chybě nebo vyčerpaném limitu zobraz poslední uložená data s datem aktualizace.

## Hotovo, když
- Aplikace ukazuje reálná aktuální data Chance Ligy 2026/27.
- Mohu zadat tipy na nadcházející kolo, aplikace dá své, po odehrání se vyhodnotí a ukáže skóre.
- Slavia je zvýrazněna a má vlastní přehled.
- Postup nasazení na GitHub Pages je popsán krok za krokem (nejsem programátor).

## Jak postupovat
1. Fáze 0 (průzkum zdrojů) a shrnutí mi pošli dřív, než začneš stavět.
2. Pak navrhni jednoduchý plán a teprve potom implementuj.
3. Ptej se mě po jedné otázce, ať to jde dobře odpovídat z telefonu.
