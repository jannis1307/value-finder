"""Offizielle EU-Geschäftsberichte (ESEF, seit Geschäftsjahr 2020 Pflicht für börsennotierte EU-Firmen) über filings.xbrl.org.

Yahoo liefert für europäische Aktien nur ~4 Geschäftsjahre. Die ESEF-Berichte (maschinenlesbar, IFRS) reichen bis 2020
zurück; jeder Bericht enthält zusätzlich das Vorjahr -> meist 5–6 Jahre. Deutsche Firmen fehlen in der Sammlung oft
(der Bundesanzeiger liefert nicht zu) – dann bleibt es bei Yahoo.

Ablauf: Ticker -> LEI (aus dem Terminal-Zwischenspeicher state/terminal.json, Quelle Wikidata/GLEIF) -> Liste der
Berichte -> xBRL-JSON je Bericht -> Jahreswerte. Ergebnis in state/esef.json, je Firma 60 Tage gültig.
filings.xbrl.org drosselt schnell (HTTP 429): wenige Firmen pro Lauf, Pausen, bei 429 sofort aufhören.
Im Log stehen nur Zahlen, keine Ticker (Reihenfolge/Depot bleiben privat).
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(ROOT, "state", "esef.json")
TERMINAL = os.path.join(ROOT, "state", "terminal.json")
API = "https://filings.xbrl.org"
UA = {"User-Agent": "ValueFinder/1.0 (private, non-commercial; https://jannis1307.github.io/value-finder/)"}
GUELTIG_TAGE = 60
NOW = datetime.now(timezone.utc)

# IFRS-Begriffe je Kennzahl (Reihenfolge = Vorrang); gleiche Schlüssel wie fundamental.TAGS
BEGRIFFE = {
    "umsatz": ["Revenue", "RevenueFromContractsWithCustomers"],
    "brutto": ["GrossProfit"],
    "operativ": ["ProfitLossFromOperatingActivities"],
    "gewinn": ["ProfitLossAttributableToOwnersOfParent", "ProfitLoss"],
    "eps": ["DilutedEarningsLossPerShare", "BasicEarningsLossPerShare"],
    "aktien": ["AdjustedWeightedAverageShares", "WeightedAverageShares"],
    "ocf": ["CashFlowsFromUsedInOperatingActivities"],
    "capex": ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", "PurchaseOfPropertyPlantAndEquipment"],
    "dividenden": ["DividendsPaidClassifiedAsFinancingActivities", "DividendsPaid", "DividendsPaidToEquityHoldersOfParentClassifiedAsFinancingActivities"],
    "rueckkauf": ["PaymentsToAcquireOrRedeemEntitysShares"],
    "schulden": ["Borrowings"],
    "cash": ["CashAndCashEquivalents"],
    "eigenkapital": ["EquityAttributableToOwnersOfParent", "Equity"],
}
STICHTAG = {"schulden", "cash", "eigenkapital"}
SCHULDEN_TEILE = ["NoncurrentPortionOfNoncurrentBorrowings", "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings"]
POSITIV = {"capex", "dividenden", "rueckkauf"}


def log(*a):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] [ESEF]", *a, flush=True)


def _load(p, d):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return d


def _save(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, p)


class Gedrosselt(Exception):
    pass


def _get(requests, url, timeout=60):
    r = requests.get(url, headers=UA, timeout=timeout)
    if r.status_code == 429:
        raise Gedrosselt()
    r.raise_for_status()
    return r.json()


def _jahr(ende):
    d = datetime.fromisoformat(ende[:10])
    return d.year if d.month > 3 else d.year - 1   # Geschäftsjahr bis März zählt zum Vorjahr (wie fundamental.py)


def jahreswerte(xbrl_json):
    """xBRL-JSON eines Berichts -> ({kennzahl: {jahr: wert}}, währung). Nur Konzernwerte ohne Zusatz-Dimensionen."""
    werte, waehrungen = {}, {}
    for f in (xbrl_json.get("facts") or {}).values():
        dims = f.get("dimensions") or {}
        if set(dims) - {"concept", "entity", "period", "unit", "language"}:
            continue   # Segment-/Sparten-Werte überspringen
        begriff = str(dims.get("concept", ""))
        if not begriff.startswith("ifrs-full:"):
            continue
        name = begriff.split(":", 1)[1]
        try:
            v = float(f.get("value"))
        except (TypeError, ValueError):
            continue
        per = str(dims.get("period", ""))
        unit = str(dims.get("unit", ""))
        if "/" in per:
            a, e = per.split("/")
            tage = (datetime.fromisoformat(e[:10]) - datetime.fromisoformat(a[:10])).days
            if not 340 <= tage <= 380:
                continue
            ende, art = e, "zeitraum"
        else:
            ende, art = per, "stichtag"
        # Stichtage werden als "Ende des Tages" bzw. Folgetag 00:00 geschrieben -> einen Tag zurück, falls 1. des Monats
        if ende[8:10] == "01":
            d = datetime.fromisoformat(ende[:10])
            ende = (d - timedelta(days=1)).strftime("%Y-%m-%d")
        werte.setdefault(name, {})[(_jahr(ende), art)] = v
        if unit.startswith("iso4217:"):
            waehrungen[unit.split(":")[1]] = waehrungen.get(unit.split(":")[1], 0) + 1
    out = {}
    for k, begriffe in BEGRIFFE.items():
        art = "stichtag" if k in STICHTAG else "zeitraum"
        r = {}
        for b in begriffe:   # spätere Begriffe füllen nur Lücken
            for (j, a), v in (werte.get(b) or {}).items():
                if a == art:
                    r.setdefault(j, abs(v) if k in POSITIV else v)
        out[k] = r
    if not out["schulden"]:   # Summe aus lang- und kurzfristigen Krediten
        teile = [werte.get(b) or {} for b in SCHULDEN_TEILE]
        for (j, a) in set().union(*[set(t) for t in teile]):
            if a == "stichtag":
                out["schulden"][j] = sum(t.get((j, a), 0.0) for t in teile)
    waehrung = max(waehrungen, key=waehrungen.get) if waehrungen else None
    return out, waehrung


def firma(requests, lei, pause=2.0):
    """Alle ESEF-Berichte einer Firma -> ({kennzahl: {jahr: wert}}, währung, anzahl_berichte)."""
    liste = _get(requests, f"{API}/api/entities/{lei}/filings")
    berichte = []
    for f in liste.get("data") or []:
        a = f.get("attributes") or {}
        if a.get("json_url") and a.get("period_end"):
            berichte.append((a["period_end"], a.get("processed") or "", a["json_url"]))
    # je Geschäftsjahresende den zuletzt verarbeiteten Bericht (Korrekturen ersetzen Originale), neueste zuerst
    je_ende = {}
    for ende, proc, url in sorted(berichte):
        je_ende[ende] = url
    gesamt, waehrung = {k: {} for k in BEGRIFFE}, None
    for ende in sorted(je_ende, reverse=True)[:7]:
        time.sleep(pause)
        url = je_ende[ende]
        x = _get(requests, url if url.startswith("http") else API + url, timeout=120)
        w, wae = jahreswerte(x)
        if waehrung is None:
            waehrung = wae
        elif wae and wae != waehrung:
            continue   # Berichtswährung gewechselt -> älteren Bericht nicht mischen
        for k, r in w.items():
            for j, v in r.items():
                gesamt[k].setdefault(j, v)   # neuester Bericht gewinnt (enthält ggf. angepasste Vorjahreszahlen)
    return gesamt, waehrung, len(je_ende)


def lei_karte():
    """Ticker -> LEI für europäische Werte (aus dem Terminal-Zwischenspeicher)."""
    out = {}
    for t, e in (_load(TERMINAL, {}) or {}).items():
        lei = ((e or {}).get("netz2") or {}).get("lei")
        if lei and "." in t and not t.endswith((".HK", ".T", ".KS", ".NS", ".SR", ".TO")):
            out[t] = lei
    return out


def run(max_firmen=4, budget_s=60):
    """Holt bis zu max_firmen fällige Firmen. Gibt den Zwischenspeicher zurück {ticker: {...}}."""
    import requests
    cache = _load(CACHE, {}) or {}
    karte = lei_karte()
    def alter(t):
        e = cache.get(t) or {}
        try:
            return (NOW - datetime.fromisoformat(e["stand"])).days
        except Exception:
            return 10 ** 6
    faellig = sorted([t for t in karte if alter(t) > GUELTIG_TAGE or (cache.get(t) or {}).get("lei") != karte[t]],
                     key=lambda t: (alter(t) < 10 ** 6, t))   # nie geholte zuerst, sonst alphabetisch (nicht Depot-Reihenfolge)
    start, n, mit_daten = time.time(), 0, 0
    for t in faellig:
        if n >= max_firmen or time.time() - start > budget_s:
            break
        try:
            reihen, wae, anzahl = firma(requests, karte[t])
            jahre = sorted({j for r in reihen.values() for j in r})
            cache[t] = {"stand": NOW.isoformat(), "lei": karte[t], "waehrung": wae, "berichte": anzahl,
                        "reihen": {k: {str(j): v for j, v in r.items()} for k, r in reihen.items() if r}}
            mit_daten += bool(jahre)
            n += 1
        except Gedrosselt:
            log("gedrosselt (429) – nächster Lauf macht weiter")
            break
        except Exception as e:
            cache[t] = {"stand": NOW.isoformat(), "lei": karte[t], "fehler": type(e).__name__}
            n += 1
        time.sleep(2)
    _save(CACHE, cache)
    gesamt = sum(1 for e in cache.values() if e.get("reihen"))
    log(f"{n} Firmen abgefragt ({mit_daten} mit Berichten) · {gesamt} von {len(karte)} europäischen Firmen mit ESEF-Daten")
    return cache


def reihen_fuer(cache, t):
    """{kennzahl: {jahr(int): wert}} für fundamental.py, oder None."""
    e = (cache or {}).get(t) or {}
    if not e.get("reihen"):
        return None, None
    return {k: {int(j): v for j, v in r.items()} for k, r in e["reihen"].items()}, e.get("waehrung")
