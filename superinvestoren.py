"""
Value Finder – Superinvestoren-Radar
====================================
Was haben bekannte Langfrist-Investoren im letzten Quartal gekauft, aufgestockt, reduziert oder verkauft?
Quelle: Pflichtmeldungen 13F an die US-Börsenaufsicht SEC (öffentlich, frei nutzbar). Gemeldet werden nur
US-Aktien, 45 Tage nach Quartalsende – das ist also immer ein Blick zurück, kein Echtzeit-Signal.

Einmal am Tag wird geprüft, ob ein Fonds eine neue Meldung abgegeben hat; nur dann wird sie geladen.
Ausgabe: web/terminal/guru.json (keine Depotdaten – nur öffentliche SEC-Meldungen).
"""

import gzip
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(ROOT, "state", "guru.json")
OUT = os.path.join(ROOT, "web", "terminal", "guru.json")
# Die SEC sperrt GitHubs Server (HTTP 403). Dann gelten die Meldungen aus dieser Datei, die über einen normalen
# Browser geholt und ins Repo gelegt wurden (Claude erneuert sie nach jeder Meldesaison: Feb, Mai, Aug, Nov).
SEED = os.path.join(ROOT, "sec_13f_seed.json.gz")
NOW = datetime.now(timezone.utc)

# Langfrist- und Qualitätsinvestoren (CIK = Nummer bei der SEC, Namensprüfung schützt vor Verwechslung)
FONDS = [
    ("brk", 1067983, "Berkshire Hathaway", "Warren Buffett", "BERKSHIRE"),
    ("fundsmith", 1569205, "Fundsmith", "Terry Smith", "FUNDSMITH"),
    ("akre", 1112520, "Akre Capital", "Chuck Akre", "AKRE"),
    ("markel", 1096343, "Markel Group", "Tom Gayner", "MARKEL"),
    ("gates", 1166559, "Gates Foundation Trust", "Bill & Melinda Gates Stiftung", "GATES"),
    ("pershing", 1336528, "Pershing Square", "Bill Ackman", "PERSHING"),
    ("himalaya", 1709323, "Himalaya Capital", "Li Lu", "HIMALAYA"),
    ("baupost", 1061768, "Baupost Group", "Seth Klarman", "BAUPOST"),
    ("polen", 1034524, "Polen Capital", "Qualitätswachstum (ganze Firma)", "POLEN"),
    ("giverny", 1641864, "Giverny Capital", "François Rochon", "GIVERNY"),
    ("lindsell", 1484150, "Lindsell Train", "Nick Train", "LINDSELL"),
    ("russo", 860643, "Gardner Russo & Quinn", "Tom Russo", "RUSSO"),
    ("djco", 783412, "Daily Journal", "Charlie Mungers frühere Firma", "DAILY JOURNAL"),
    # Erweiterung Dez. 2026 (Nummern einzeln bei 13f.info geprüft)
    ("pabrai", 1549575, "Dalal Street", "Mohnish Pabrai", "DALAL"),
    ("ruane", 1720792, "Ruane, Cunniff & Goldfarb", "Sequoia Fund", "RUANE"),
    ("semper", 1115373, "Semper Augustus", "Christopher Bloomstran", "SEMPER"),
    ("tweedy", 732905, "Tweedy, Browne", "Value-Klassiker (Graham-Schule)", "TWEEDY"),
    ("kahn", 1039565, "Kahn Brothers", "Graham-Schüler Irving Kahn", "KAHN"),
    ("southeastern", 807985, "Southeastern Asset Mgmt", "Mason Hawkins", "SOUTHEASTERN"),
    ("weitz", 883965, "Weitz Investment", "Wally Weitz", "WEITZ"),
    ("davis", 1036325, "Davis Advisors", "Chris Davis", "DAVIS"),
    ("harris", 813917, "Harris Associates (Oakmark)", "Bill Nygren", "HARRIS"),
    ("dodgecox", 200217, "Dodge & Cox", "Value-Fondshaus", "DODGE"),
    ("firsteagle", 1325447, "First Eagle", "Global Value", "FIRST EAGLE"),
    ("wedgewood", 859804, "Wedgewood Partners", "David Rolfe", "WEDGEWOOD"),
    ("cantillon", 1279936, "Cantillon Capital", "William von Mueffling", "CANTILLON"),
    ("durable", 1798849, "Durable Capital", "Henry Ellenbogen", "DURABLE"),
    ("tci", 1647251, "TCI Fund", "Chris Hohn", "TCI"),
    ("egerton", 1581811, "Egerton Capital", "John Armitage", "EGERTON"),
    ("gotham", 1510387, "Gotham Asset Mgmt", "Joel Greenblatt", "GOTHAM"),
    ("fairholme", 1056831, "Fairholme", "Bruce Berkowitz", "FAIRHOLME"),
    ("oaktree", 949509, "Oaktree Capital", "Howard Marks", "OAKTREE"),
    ("greenlight", 1079114, "Greenlight Capital", "David Einhorn", "GREENLIGHT"),
    ("thirdpoint", 1040273, "Third Point", "Dan Loeb", "THIRD POINT"),
    ("appaloosa", 1656456, "Appaloosa", "David Tepper", "APPALOOSA"),
    ("duquesne", 1536411, "Duquesne Family Office", "Stanley Druckenmiller", "DUQUESNE"),
    ("scion", 1649339, "Scion Asset Mgmt", "Michael Burry", "SCION"),
    ("valueact", 1418814, "ValueAct", "Mason Morfit", "VALUEACT"),
    ("trian", 1345471, "Trian", "Nelson Peltz", "TRIAN"),
    ("icahn", 921669, "Icahn", "Carl Icahn", "ICAHN"),
    ("elliott", 1048445, "Elliott Management", "Paul Singer", "ELLIOTT"),
    ("abrams", 1358706, "Abrams Capital", "David Abrams", "ABRAMS"),
    ("glenview", 1138995, "Glenview Capital", "Larry Robbins", "GLENVIEW"),
    ("lonepine", 1061165, "Lone Pine", "Stephen Mandel (Gründer)", "LONE PINE"),
    ("viking", 1103804, "Viking Global", "Andreas Halvorsen", "VIKING"),
    ("tiger", 1167483, "Tiger Global", "Chase Coleman", "TIGER"),
    ("coatue", 1135730, "Coatue", "Philippe Laffont", "COATUE"),
    ("hhlr", 1762304, "HHLR (Hillhouse)", "Zhang Lei", "HHLR"),
    ("soros", 1029160, "Soros Fund Mgmt", "George Soros", "SOROS"),
    ("bridgewater", 1350694, "Bridgewater", "Ray Dalio (Gründer)", "BRIDGEWATER"),
]
POS_MAX = 40          # so viele Positionen je Fonds veröffentlichen (die größten + alle neuen)
SCHWELLE = 0.05       # ab ±5 % Stückzahl gilt eine Position als aufgestockt/reduziert

STOP = {"INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "COS", "LTD", "LIMITED", "PLC", "NV", "N", "V",
        "SA", "AG", "SE", "LP", "LLC", "HLDGS", "HLDG", "HOLDINGS", "HOLDING", "GROUP", "GRP", "DEL", "NEW", "THE",
        "OF", "CL", "CLASS", "COMPANIES", "FORMERLY", "A", "B", "C", "COM", "ORD", "SHS", "ADR", "SPONSORED", "SPON", "DE", "MD", "NY", "NJ",
        "PA", "TX", "VA", "NV", "OH", "MN", "WA", "MA", "CA", "IL", "FL", "AND", "LTEE", "AB", "ASA", "OYJ", "SPA", "BHD"}
ABK = {"INTL": "INTERNATIONAL", "FINL": "FINANCIAL", "SVCS": "SERVICES", "SVC": "SERVICE", "PETE": "PETROLEUM",
       "MTRS": "MOTORS", "CHEM": "CHEMICAL", "SYS": "SYSTEMS", "ENTMT": "ENTERTAINMENT", "NATL": "NATIONAL",
       "COMMUNICATIONS": "COMMUNICATIONS", "TECHNOLOGIES": "TECHNOLOGIES", "PPTYS": "PROPERTIES", "MGMT": "MANAGEMENT",
       "INDS": "INDUSTRIES", "LABS": "LABORATORIES", "PHARMACEUTICALS": "PHARMACEUTICALS", "BANCORPORATION": "BANCORP",
       "ELEC": "ELECTRIC", "HOTELS": "HOTELS", "RES": "RESOURCES", "MFG": "MANUFACTURING", "INVT": "INVESTMENT"}


def log(*a):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] [Superinvestoren]", *a, flush=True)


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
        json.dump(o, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    os.replace(tmp, p)


def woerter(name):
    s = re.sub(r"/[A-Z]{2,3}/?", " ", str(name or "").upper()).replace("&", " AND ")
    s = re.sub(r"[^A-Z0-9]+", " ", s.replace("'", ""))
    return [ABK.get(w, w) for w in s.split() if w not in STOP]


def _wort(x, y):
    """Wort x (SEC) passt zu y (13F, oft abgekürzt: INSTRS, RESH, SOUTHN, WKS …)."""
    if x == y or x.startswith(y) or (len(x) >= 5 and y.startswith(x)):
        return True
    if len(y) < 2 or x[0] != y[0]:
        return False
    i = 0
    for ch in x:                         # Abkürzung = Buchstaben in derselben Reihenfolge
        if i < len(y) and ch == y[i]:
            i += 1
    return i == len(y)


def _passt(a, b, gekuerzt=False):
    """13F-Kurzname a gegen SEC-Firmenname b. gekuerzt: 13F-Namen sind auf 28 Zeichen abgeschnitten."""
    if gekuerzt and a and len(a[-1]) <= 5 and len(a) > 1:
        a = a[:-1]                       # abgeschnittenes letztes Wort („IN“, „HOLDI“) weglassen
        return len(a) <= len(b) and all(_wort(x, y) for x, y in zip(b, a))
    return len(a) == len(b) and all(_wort(x, y) for x, y in zip(b, a))


class Sec:
    def __init__(self, requests):
        import fundamental
        self.r = requests
        self.ua = (_load(fundamental.CIK_FILE, {}) or {}).get("ua") or fundamental.UAS[0]
        self.letzt = 0.0

    def get(self, url, json_=True):
        warte = 0.15 - (time.time() - self.letzt)   # SEC erlaubt 10 Anfragen/Sekunde
        if warte > 0:
            time.sleep(warte)
        self.letzt = time.time()
        r = self.r.get(url, headers={"User-Agent": self.ua, "Accept-Encoding": "gzip, deflate"}, timeout=40)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        return r.json() if json_ else r.text


def _tabelle(text):
    """Informationstabelle aus der kompletten Einreichung (.txt) lesen -> {schluessel: {...}}"""
    m = re.search(r"<(?:\w+:)?informationTable[\s\S]*?</(?:\w+:)?informationTable>", text)
    if not m:
        raise RuntimeError("keine Informationstabelle")
    x = re.sub(r"""\s[\w:]+=("[^"]*"|'[^']*')""", "", m.group(0))   # Attribute (Namensräume, Schema) entfernen
    root = ET.fromstring(re.sub(r"(</?)\w+:", r"\1", x))
    pos = {}
    for it in root.iter("infoTable"):
        g = lambda k: (it.findtext(k) or "").strip()
        if g("putCall"):               # Optionen auslassen – nur echte Aktienbestände
            continue
        sh = it.find("shrsOrPrnAmt")
        if sh is not None and (sh.findtext("sshPrnamtType") or "SH").strip() != "SH":
            continue
        try:
            wert = float(g("value") or 0)
            stk = float((sh.findtext("sshPrnamt") if sh is not None else 0) or 0)
        except ValueError:
            continue
        cusip = g("cusip").upper()
        e = pos.setdefault(cusip, {"name": g("nameOfIssuer"), "klasse": g("titleOfClass"), "wert": 0.0, "stk": 0.0})
        e["wert"] += wert
        e["stk"] += stk
    return pos


def _meldungen(sec, cik):
    """Die letzten beiden 13F-HR (verschiedene Quartale) -> [(accession, quartal, eingereicht)], Name"""
    j = sec.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    r = (j.get("filings") or {}).get("recent") or {}
    L, gesehen = [], set()
    for form, acc, fd, rd in zip(r.get("form", []), r.get("accessionNumber", []), r.get("filingDate", []), r.get("reportDate", [])):
        if form != "13F-HR" or not rd or rd in gesehen:
            continue
        gesehen.add(rd)
        L.append((acc, rd, fd))
        if len(L) == 2:
            break
    return L, j.get("name") or ""


# ---------------------------------------------------------------- 13f.info (wenn die SEC sperrt)
# Die SEC sperrt GitHub-Actions-Server. 13f.info stellt dieselben öffentlichen 13F-Meldungen bereit und erlaubt
# automatisches Lesen (robots.txt: nur /search gesperrt) – kein Umgehen der SEC-Sperre, sondern ein anderer Anbieter.
INFO = "https://13f.info"
INFO_UA = {"User-Agent": "ValueFinder/1.0 (private, non-commercial; https://jannis1307.github.io/value-finder/)"}


def _info_meldungen(requests, cik):
    """Die letzten beiden 13F-HR (verschiedene Quartale) -> [(accession, quartal, eingereicht)], Name – wie _meldungen."""
    r = requests.get(f"{INFO}/manager/{cik:010d}", headers=INFO_UA, timeout=30)
    r.raise_for_status()
    t = r.text
    m = re.search(r"<title>(.*?) 13F Filings", t, re.S)
    name = (m.group(1).strip() if m else "").replace("&amp;", "&")
    L, gesehen = [], set()
    for zeile in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S):
        zellen = [re.sub(r"<[^>]+>", "", z).strip() for z in re.findall(r"<td[^>]*>(.*?)</td>", zeile, re.S)]
        if len(zellen) < 7 or zellen[4] != "13F-HR":
            continue
        q = re.match(r"Q([1-4]) (\d{4})", zellen[0])
        acc = re.sub(r"\D", "", zellen[6])
        if not q or len(acc) != 18:
            continue
        quartal = f"{q.group(2)}-{['03-31', '06-30', '09-30', '12-31'][int(q.group(1)) - 1]}"
        if quartal in gesehen:
            continue
        gesehen.add(quartal)
        try:
            mo, ta, ja = zellen[5].split("/")
            eingereicht = f"{ja}-{int(mo):02d}-{int(ta):02d}"
        except ValueError:
            eingereicht = ""
        L.append((f"{acc[:10]}-{acc[10:12]}-{acc[12:]}", quartal, eingereicht))
        if len(L) == 2:
            break
    return L, name


def _info_tabelle(requests, acc, cmap):
    """Positionen einer Meldung -> {cusip: {...}} wie _tabelle; Ticker von 13f.info gleich in die CUSIP-Zuordnung."""
    r = requests.get(f"{INFO}/data/13f/{acc.replace('-', '')}", headers=INFO_UA, timeout=60)
    r.raise_for_status()
    pos = {}
    for z in (r.json() or {}).get("data") or []:
        if len(z) < 7 or not z[3]:
            continue
        if any(str(x).upper() in ("PUT", "CALL") for x in z[7:]):   # Optionen auslassen – nur echte Aktienbestände
            continue
        try:
            wert, stk = float(z[4] or 0) * 1000, float(z[6] or 0)   # Wert bei 13f.info in Tausend Dollar
        except (TypeError, ValueError):
            continue
        cusip = str(z[3]).upper()
        e = pos.setdefault(cusip, {"name": z[1] or "", "klasse": z[2] or "", "wert": 0.0, "stk": 0.0})
        e["wert"] += wert
        e["stk"] += stk
        tk = str(z[0] or "").strip().upper().replace(".", "-")
        if tk and cmap.get(cusip) is None:
            cmap[cusip] = {"t": tk, "cik": None}
    return pos


def _sec_titel(sec, st):
    c = st.get("titel") or {}
    if c.get("stand") and NOW - datetime.fromisoformat(c["stand"]) < timedelta(days=14):
        return c["L"]
    j = sec.get("https://www.sec.gov/files/company_tickers.json")
    L = [[v["ticker"].upper(), int(v["cik_str"]), v["title"]] for v in j.values()]
    st["titel"] = {"stand": NOW.isoformat(), "L": L}
    return L


def _zuordnen(st, sec, requests, universum, figi_erlaubt=True):
    """CUSIP -> Ticker: erst über den Firmennamen (SEC-Liste), Rest über OpenFIGI (frei, ohne Schlüssel)."""
    cmap = st.setdefault("cusip", {})
    neu_hier = set()
    offen = {}
    for f in (st.get("fonds") or {}).values():
        for m in f.get("meldungen") or []:
            for cu, p in m["pos"].items():
                if cu not in cmap or cmap[cu] is None:
                    offen.setdefault(cu, set()).add(p["name"])     # dieselbe Aktie heißt je Fonds etwas anders
                    if cu not in cmap:
                        neu_hier.add(cu)
    if not offen:
        return
    try:
        titel = _sec_titel(sec, st)
    except Exception as e:
        log("SEC-Firmenliste nicht geladen:", e)
        titel = (st.get("titel") or {}).get("L") or []
    nach_wort, zusammen, sortiert = {}, {}, {}
    for tk, cik, ti in titel:
        w = woerter(ti)
        if w:
            nach_wort.setdefault(w[0][:1], []).append((tk, cik, w))
            zusammen.setdefault("".join(w), []).append((tk, cik, w))       # SIRIUSXM = SIRIUS XM
            sortiert.setdefault(" ".join(sorted(w)), []).append((tk, cik, w))   # DISNEY WALT = WALT DISNEY
    figi = []
    for cu, namen_cu in offen.items():
        for name in sorted(namen_cu, key=len):
            w = woerter(name)
            gek = len(name.strip()) >= 26
            kand = [k for k in nach_wort.get(w[0][:1], []) if k[2][0][:2] == w[0][:2] and _passt(w, k[2], gek)] if w else []
            if len({k[1] for k in kand}) != 1 and w:
                kand = zusammen.get("".join(w)) or sortiert.get(" ".join(sorted(w))) or kand
            if len({k[1] for k in kand}) == 1:
                break
        ciks = {k[1] for k in kand}
        if len(ciks) == 1:
            tks = [k[0] for k in kand]
            bevorzugt = [t for t in tks if t in universum]
            cmap[cu] = {"t": (bevorzugt or tks)[0], "cik": kand[0][1]}
        elif cmap.get(cu) is None and not (st.get("figi_fehl") or {}).get(cu) and (figi_erlaubt or cu in neu_hier):
            figi.append(cu)
    # OpenFIGI: ohne Schlüssel 25 Anfragen/Minute, 10 Wertpapiere je Anfrage
    fehl = st.setdefault("figi_fehl", {})
    for i in range(0, min(len(figi), 200), 10):
        teil = figi[i:i + 10]
        try:
            r = requests.post("https://api.openfigi.com/v3/mapping", timeout=30,
                              json=[{"idType": "ID_CUSIP", "idValue": c, "exchCode": "US"} for c in teil])
            if r.status_code == 429:
                break
            for c, z in zip(teil, r.json()):
                d = (z.get("data") or [{}])[0]
                if d.get("ticker"):
                    cmap[c] = {"t": d["ticker"].replace("/", "-").upper(), "cik": None}
                else:
                    fehl[c] = NOW.date().isoformat()
        except Exception as e:
            log("OpenFIGI-Fehler:", e)
            break
        time.sleep(2.6)
    for cu in offen:
        cmap.setdefault(cu, None)


def _ausgabe(st, namen):
    cmap = st.get("cusip") or {}
    fonds = []
    neueste = max([(f.get("meldungen") or [{}])[0].get("quartal") or "" for f in (st.get("fonds") or {}).values()] or [""])
    for fid, cik, name, wer, _ in FONDS:
        f = (st.get("fonds") or {}).get(fid)
        if not f or not f.get("meldungen"):
            continue
        if neueste and (datetime.fromisoformat(neueste) - datetime.fromisoformat(f["meldungen"][0]["quartal"])).days > 120:
            continue   # meldet nicht mehr (oder unter anderem Namen) – alte Zahlen würden den Überblick verfälschen
        jetzt = f["meldungen"][0]
        vorher = f["meldungen"][1]["pos"] if len(f["meldungen"]) > 1 else None

        def firmen(pos):
            o = {}
            for cu, p in pos.items():
                z = cmap.get(cu) or {}
                key = z.get("t") or ("?" + " ".join(woerter(p["name"])))
                e = o.setdefault(key, {"t": z.get("t"), "n": p["name"], "wert": 0.0, "stk": 0.0})
                e["wert"] += p["wert"]
                e["stk"] += p["stk"]
            return o
        A = firmen(jetzt["pos"])
        V = firmen(vorher) if vorher is not None else None
        summe = sum(x["wert"] for x in A.values()) or 1.0
        L = []
        for k, x in A.items():
            if V is None:
                art, d = None, None
            elif k not in V or V[k]["stk"] <= 0:
                art, d = "neu", None
            else:
                d = x["stk"] / V[k]["stk"] - 1
                art = "plus" if d > SCHWELLE else "minus" if d < -SCHWELLE else "="
            L.append({"t": x["t"], "n": namen.get(x["t"]) or x["n"].title(), "w": round(x["wert"] / summe, 5),
                      "v": round(x["wert"]), "a": art, "d": round(d, 4) if d is not None else None})
        L.sort(key=lambda x: -x["w"])
        zeigen = L[:POS_MAX] + [x for x in L[POS_MAX:] if x["a"] == "neu"]
        raus = []
        if V is not None:
            vsum = sum(x["wert"] for x in V.values()) or 1.0
            raus = sorted(({"t": x["t"], "n": namen.get(x["t"]) or x["n"].title(), "w_alt": round(x["wert"] / vsum, 5)}
                           for k, x in V.items() if k not in A), key=lambda x: -x["w_alt"])[:25]
        fonds.append({"id": fid, "name": name, "wer": wer, "quartal": jetzt["quartal"], "eingereicht": jetzt["eingereicht"],
                      "vorquartal": f["meldungen"][1]["quartal"] if vorher is not None else None,
                      "wert": round(summe), "n": len(A), "pos": zeigen, "raus": raus})
    return {"stand": st.get("stand"), "fonds": fonds}


def _seed_einmischen(st):
    try:
        with gzip.open(SEED, "rt", encoding="utf-8") as f:
            sd = json.load(f)
    except Exception:
        return
    F = st.setdefault("fonds", {})
    for fid, v in (sd.get("fonds") or {}).items():
        M = v.get("meldungen") or []
        alt = (F.get(fid) or {}).get("meldungen") or []
        if M and (not alt or M[0]["quartal"] > alt[0]["quartal"]):
            F[fid] = {"meldungen": M}
            st["stand"] = max(st.get("stand") or "", sd.get("stand") or "")
    if sd.get("titel") and not (st.get("titel") or {}).get("L"):
        st["titel"] = {"stand": sd.get("stand"), "L": sd["titel"]}


def run(cfg=None):
    import requests
    st = _load(STATE, {})
    _seed_einmischen(st)
    try:
        with open(os.path.join(ROOT, "web", "data.json"), encoding="utf-8") as f:
            daten = json.load(f)
        namen = {s["t"]: s.get("n") or s["t"] for s in daten.get("stocks") or [] if s.get("t")}
    except Exception:
        namen = {}
    def frisch(fid):   # je Fonds höchstens alle 20 Std. prüfen (50 Fonds passen nicht in einen Lauf)
        g = ((st.get("fonds") or {}).get(fid) or {}).get("geprueft")
        return bool(g) and NOW - datetime.fromisoformat(g) < timedelta(hours=20)
    faellig = any(not frisch(f[0]) for f in FONDS)
    if faellig:
        sec = Sec(requests)
        F = st.setdefault("fonds", {})
        neu = fehler = 0
        t0 = time.time()
        abgebrochen = False
        info = False   # True, sobald die SEC sperrt -> restliche Fonds über 13f.info
        cmap0 = st.setdefault("cusip", {})
        for fid, cik, name, wer, pruef in FONDS:
            if frisch(fid):
                continue
            if time.time() - t0 > 90:     # Rest im nächsten Lauf
                abgebrochen = True
                break
            try:
                if not info:
                    try:
                        L, sec_name = _meldungen(sec, cik)
                    except Exception as e:
                        if "403" not in str(e):
                            raise
                        info = True
                        log("SEC sperrt diesen Server – Meldungen kommen von 13f.info")
                if info:
                    L, sec_name = _info_meldungen(requests, cik)
                    time.sleep(1.5)
                if pruef not in sec_name.upper():
                    log(f"{name}: SEC-Name passt nicht ({sec_name}) – übersprungen")
                    F.setdefault(fid, {})["geprueft"] = NOW.isoformat()
                    continue
                alt = {m["acc"]: m for m in (F.get(fid) or {}).get("meldungen") or []}
                M = []
                for acc, quartal, eingereicht in L:
                    if acc in alt:
                        M.append(alt[acc])
                        continue
                    if info:
                        pos = _info_tabelle(requests, acc, cmap0)
                        time.sleep(1.5)
                    else:
                        txt = sec.get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{acc}.txt", json_=False)
                        pos = _tabelle(txt)
                    M.append({"acc": acc, "quartal": quartal, "eingereicht": eingereicht, "pos": pos})
                    neu += 1
                if M:
                    F[fid] = {"meldungen": M}
                F.setdefault(fid, {})["geprueft"] = NOW.isoformat()
            except Exception as e:
                fehler += 1
                log(f"{name}: {e}")
                if "429" in str(e):
                    log("13f.info drosselt – Rest im nächsten Lauf")
                    abgebrochen = True
                    break
        if not abgebrochen:
            st["geprueft"] = NOW.isoformat()
        if neu or not st.get("stand"):
            st["stand"] = NOW.isoformat()
        log(f"{len(F)} Fonds, {neu} neue Meldungen geladen, {fehler} Fehler")
    # Ticker zuordnen: bei neuen Meldungen sofort, OpenFIGI-Wiederholungen nur einmal am Tag
    cmap = st.get("cusip") or {}
    offen = any(cu not in cmap for f in (st.get("fonds") or {}).values() for m in f.get("meldungen") or [] for cu in m["pos"])
    if faellig or offen:
        try:
            _zuordnen(st, Sec(requests), requests, set(namen), figi_erlaubt=faellig)
        except Exception as e:
            log("Zuordnung fehlgeschlagen:", e)
        _save(STATE, st)
    if st.get("fonds"):
        _save(OUT, _ausgabe(st, namen))
