"""getquin-Abgleich: verschlüsselt neue Käufe/Verkäufe und Kontostände für die App.

Ein geplanter Claude-Lauf (claude.ai, mit getquin-Verbindung) liest einmal am Tag getquin und speichert die Rohdaten
in einer Datei AUSSERHALB des Repos. Dieses Skript macht daraus `depot/eingang.enc`:
  - nur Käufe/Verkäufe der letzten 21 Tage + Kontostände der Bargeld-Konten
  - verschlüsselt mit dem öffentlichen Schlüssel `depot/eingang_pub.json` (RSA-OAEP-256 + AES-256-GCM)
  - auf feste Größe aufgefüllt (man sieht von außen nicht, wie viele Buchungen es waren)
Den privaten Schlüssel gibt es nur im verschlüsselten Depot (`pf.eingang.priv`), also nur auf Jannis' Geräten.
Übernommen wird in der App (plus.js, „getquin-Abgleich“) – nach Bestätigung oder, wenn eingeschaltet, automatisch.
Die Eingabedatei wird danach gelöscht. Ausgabe nur Zahlen, nie Inhalte.

Aufruf:  python3 eingang.py /pfad/ausserhalb/getquin.json
Eingabe: {"transactions": [Zeilen aus list_transactions], "accounts": [Konten aus get_net_worth_overview]}
"""
import base64
import json
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
PUB = os.path.join(ROOT, "depot", "eingang_pub.json")
AUS = os.path.join(ROOT, "depot", "eingang.enc")
TAGE = 21
BLOCK = 16384


def b64(b):
    return base64.b64encode(b).decode()


def b64url_int(s):
    s = s + "=" * (-len(s) % 4)
    return int.from_bytes(base64.urlsafe_b64decode(s), "big")


def zahl(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def aufbereiten(roh):
    ab = (datetime.now(timezone.utc) - timedelta(days=TAGE)).strftime("%Y-%m-%d")
    tx, gesehen = [], set()
    for t in roh.get("transactions") or []:
        art = {"buying": "kauf", "buy": "kauf", "selling": "verkauf", "sell": "verkauf"}.get(str(t.get("type", "")).lower())
        d = str(t.get("local_date") or t.get("date") or "")[:10]
        tid = str(t.get("transaction_id") or "")
        stk, kurs = zahl(t.get("quantity")), zahl(t.get("price"))
        if not art or not tid or tid in gesehen or d < ab or not stk or stk <= 0 or kurs is None:
            continue
        gesehen.add(tid)
        isin = str(t.get("isin") or "").strip().upper() or None
        tx.append({"id": tid, "d": d, "art": art, "isin": isin, "ticker": t.get("ticker"), "name": t.get("name"),
                   "typ": t.get("instrument_type"), "stk": stk, "kurs": kurs, "cur": t.get("price_currency") or "EUR",
                   "geb": zahl(t.get("costs")) or 0.0, "steuer": zahl(t.get("taxes")) or 0.0, "konto": t.get("account_name")})
    konten = []
    for k in roh.get("accounts") or []:
        if k.get("account_type") != "cash" or k.get("included_in_total") is False:
            continue
        betrag = zahl(k.get("balance"))
        if betrag is None:
            continue
        konten.append({"id": str(k.get("account_id")), "name": k.get("account_name"), "inst": k.get("institution"),
                       "betrag": round(betrag, 2), "cur": k.get("balance_currency") or "EUR"})
    return {"v": 1, "quelle": "getquin", "stand": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "tx": sorted(tx, key=lambda x: (x["d"], x["id"])), "konten": konten}


def verschluesseln(obj, pub):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    roh = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    roh = roh[:-1] + ',"pad":"' + "x" * (-(len(roh.encode()) + 9) % BLOCK) + '"}'   # feste Blockgröße
    schluessel = rsa.RSAPublicNumbers(b64url_int(pub["e"]), b64url_int(pub["n"])).public_key()
    aes, iv = AESGCM.generate_key(256), os.urandom(12)
    k = schluessel.encrypt(aes, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    ct = AESGCM(aes).encrypt(iv, roh.encode(), None)
    return {"v": 1, "alg": "RSA-OAEP-256+A256GCM", "k": b64(k), "iv": b64(iv), "ct": b64(ct)}


def main():
    if len(sys.argv) != 2:
        sys.exit("Aufruf: python3 eingang.py /pfad/ausserhalb/getquin.json")
    quelle = os.path.abspath(sys.argv[1])
    if quelle.startswith(ROOT + os.sep):
        sys.exit("Die Eingabedatei darf nicht im Repository liegen (Klartext!).")
    if not os.path.exists(PUB):
        os.remove(quelle)
        print("Noch nicht eingerichtet: in der App Depot → 🔄 getquin → Einrichten. Nichts geschrieben.")
        return
    with open(quelle, encoding="utf-8") as f:
        roh = json.load(f)
    os.remove(quelle)
    obj = aufbereiten(roh)
    with open(PUB, encoding="utf-8") as f:
        pub = json.load(f)
    tmp = AUS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(verschluesseln(obj, pub), f, separators=(",", ":"))
    os.replace(tmp, AUS)
    print(f"ok: {len(obj['tx'])} Buchungen, {len(obj['konten'])} Konten verschlüsselt")


if __name__ == "__main__":
    main()
