"""
MQTT Subscriber
Fogadja az MQTT üzeneteket, feldolgozza, tárolja SQLite-ban,
és riasztást generál:
  - küszöbérték-túllépés esetén (14-16 °C, 70-80 % RH),
  - fizikailag valószerűtlen (kiugró) érték esetén,
  - ha a szenzor elhallgat (timeout, SENSOR_TIMEOUT másodperc).

A riasztásokat a pince/szenzor1/riasztas topicra vissza is publikálja,
így a Node-RED dashboard meg tudja jeleníteni őket.

Minden mérésnél rögzíti a fogadás idejét és a publish -> feldolgozás
késleltetést (ms), valamint a publisher sorszámát (seq) az adatvesztés
méréséhez.
"""

import json
import os
import sqlite3
import sys
import threading
import time
from datetime import datetime

import paho.mqtt.client as mqtt

# Konfiguráció
MQTT_BROKER = os.getenv("MQTT_BROKER", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", 1883))
DB_PATH = os.getenv("DB_PATH", "/data/pince.db")
TOPIC_BASE = "pince/szenzor1"
RIASZTAS_TOPIC = f"{TOPIC_BASE}/riasztas"

# Szenzor-timeout: ennyi másodperc csend után riasztunk (TC-04)
SENSOR_TIMEOUT = float(os.getenv("SENSOR_TIMEOUT", 10))

# Küszöbértékek (vörösbor)
HOMERSEKLET_MIN = 14.0
HOMERSEKLET_MAX = 16.0
PARATARTALOM_MIN = 70.0
PARATARTALOM_MAX = 80.0

# Fizikai plauzibilitás (ezen kívül szenzorhiba / kiugró érték, TC-05)
HOMERSEKLET_PLAUZIBILIS = (-10.0, 40.0)
PARATARTALOM_PLAUZIBILIS = (0.0, 100.0)

db_lock = threading.Lock()


def db_conn():
    return sqlite3.connect(DB_PATH)


def init_db():
    """Adatbázis inicializálása (és régi séma bővítése)."""
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = db_conn()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS meresek (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            homerseklet REAL,
            paratartalom REAL,
            homerseklet_riasztas INTEGER DEFAULT 0,
            paratartalom_riasztas INTEGER DEFAULT 0
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS riasztasok (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            tipus TEXT NOT NULL,
            uzenet TEXT NOT NULL
        )
    """)
    # Új oszlopok a mérésekhez (meglévő adatbázisnál is)
    meglevo = {row[1] for row in cur.execute("PRAGMA table_info(meresek)")}
    for oszlop, tipus in [
        ("seq", "INTEGER"),
        ("fogadas_ts", "TEXT"),
        ("kesleltetes_ms", "REAL"),
        ("kiugro", "INTEGER DEFAULT 0"),
    ]:
        if oszlop not in meglevo:
            cur.execute(f"ALTER TABLE meresek ADD COLUMN {oszlop} {tipus}")
    conn.commit()
    conn.close()
    print(f"[SUBSCRIBER] Adatbázis inicializálva: {DB_PATH}")


def mentes(rekord):
    with db_lock:
        conn = db_conn()
        conn.execute("""
            INSERT INTO meresek (timestamp, homerseklet, paratartalom,
                                 homerseklet_riasztas, paratartalom_riasztas,
                                 seq, fogadas_ts, kesleltetes_ms, kiugro)
            VALUES (:timestamp, :homerseklet, :paratartalom,
                    :h_riasztas, :p_riasztas,
                    :seq, :fogadas_ts, :kesleltetes_ms, :kiugro)
        """, rekord)
        conn.commit()
        conn.close()


def riasztas(client, tipus, uzenet, timestamp=None):
    """Riasztás naplózása, mentése és visszapublikálása MQTT-re."""
    ts = timestamp or datetime.now().isoformat()
    print(f"[RIASZTÁS] {tipus}: {uzenet}")
    with db_lock:
        conn = db_conn()
        conn.execute(
            "INSERT INTO riasztasok (timestamp, tipus, uzenet) VALUES (?, ?, ?)",
            (ts, tipus, uzenet),
        )
        conn.commit()
        conn.close()
    if client is not None:
        client.publish(
            RIASZTAS_TOPIC,
            json.dumps({"tipus": tipus, "uzenet": uzenet, "timestamp": ts},
                       ensure_ascii=False),
            qos=1,
        )


# Állapot: a legutóbbi (még össze nem párosított) mérés
allapot = {
    "homerseklet": None,
    "paratartalom": None,
    "timestamp": None,
    "seq": None,
    "sent_epoch": None,
}
utolso_uzenet = {"ido": None, "timeout_aktiv": False}
allapot_lock = threading.Lock()


def on_connect(client, userdata, flags, reason_code, properties):
    print(f"[SUBSCRIBER] Csatlakozva (rc={reason_code})")
    client.subscribe(f"{TOPIC_BASE}/homerseklet", qos=1)
    client.subscribe(f"{TOPIC_BASE}/paratartalom", qos=1)
    client.subscribe(f"{TOPIC_BASE}/anomalia", qos=1)


def on_message(client, userdata, msg):
    fogadas_epoch = time.time()
    try:
        payload = json.loads(msg.payload.decode())
    except (json.JSONDecodeError, UnicodeDecodeError):
        print(f"[SUBSCRIBER] Hibás JSON: {msg.payload!r}")
        return

    # Szenzor él: timeout-figyelő frissítése
    with allapot_lock:
        utolso_uzenet["ido"] = fogadas_epoch
        if utolso_uzenet["timeout_aktiv"]:
            utolso_uzenet["timeout_aktiv"] = False
            helyreallt = True
        else:
            helyreallt = False
    if helyreallt:
        riasztas(client, "timeout_vege", "A szenzor ismét küld adatot")

    topic = msg.topic
    if topic.endswith("/anomalia"):
        riasztas(client, "anomalia", "Szimulált anomália (publisher jelzés)",
                 payload.get("timestamp"))
        return

    try:
        ertek = float(payload["value"])
    except (KeyError, TypeError, ValueError):
        print(f"[SUBSCRIBER] Hiányzó/hibás érték: {payload}")
        return

    with allapot_lock:
        if topic.endswith("/homerseklet"):
            allapot["homerseklet"] = ertek
        elif topic.endswith("/paratartalom"):
            allapot["paratartalom"] = ertek
        else:
            return
        allapot["timestamp"] = payload.get("timestamp")
        allapot["seq"] = payload.get("seq")
        allapot["sent_epoch"] = payload.get("sent_epoch")

        # Csak akkor mentünk, ha egy mérés mindkét értéke megérkezett
        if allapot["homerseklet"] is None or allapot["paratartalom"] is None:
            return
        h, p = allapot["homerseklet"], allapot["paratartalom"]
        ts, seq, sent = allapot["timestamp"], allapot["seq"], allapot["sent_epoch"]
        allapot["homerseklet"] = None
        allapot["paratartalom"] = None

    kesleltetes_ms = (fogadas_epoch - sent) * 1000 if sent else None

    kiugro = not (HOMERSEKLET_PLAUZIBILIS[0] <= h <= HOMERSEKLET_PLAUZIBILIS[1]
                  and PARATARTALOM_PLAUZIBILIS[0] <= p <= PARATARTALOM_PLAUZIBILIS[1])
    h_riasztas = int(h < HOMERSEKLET_MIN or h > HOMERSEKLET_MAX)
    p_riasztas = int(p < PARATARTALOM_MIN or p > PARATARTALOM_MAX)

    mentes({
        "timestamp": ts, "homerseklet": h, "paratartalom": p,
        "h_riasztas": h_riasztas, "p_riasztas": p_riasztas,
        "seq": seq, "fogadas_ts": datetime.fromtimestamp(fogadas_epoch).isoformat(),
        "kesleltetes_ms": kesleltetes_ms, "kiugro": int(kiugro),
    })
    lat = f", késl.={kesleltetes_ms:.1f} ms" if kesleltetes_ms is not None else ""
    print(f"[SUBSCRIBER] seq={seq} T={h}°C RH={p}%{lat}")

    if kiugro:
        riasztas(client, "kiugro_ertek",
                 f"Valószerűtlen mérés (szenzorhiba?): T={h}°C, RH={p}%", ts)
        return
    if h_riasztas:
        riasztas(client, "homerseklet",
                 f"Hőmérséklet riasztás: {h}°C (határ: {HOMERSEKLET_MIN}-{HOMERSEKLET_MAX})", ts)
    if p_riasztas:
        riasztas(client, "paratartalom",
                 f"Páratartalom riasztás: {p}% (határ: {PARATARTALOM_MIN}-{PARATARTALOM_MAX})", ts)


def timeout_figyelo(client):
    """Háttérszál: ha SENSOR_TIMEOUT ideig nincs adat, riaszt (egyszer)."""
    while True:
        time.sleep(1)
        with allapot_lock:
            ido = utolso_uzenet["ido"]
            if ido is None or utolso_uzenet["timeout_aktiv"]:
                continue
            csend = time.time() - ido
            if csend < SENSOR_TIMEOUT:
                continue
            utolso_uzenet["timeout_aktiv"] = True
        riasztas(client, "timeout",
                 f"A szenzor {csend:.1f} s óta nem küldött adatot "
                 f"(határ: {SENSOR_TIMEOUT:.0f} s)")


def main():
    init_db()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="bor-subscriber")
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=5)

    print(f"[SUBSCRIBER] Csatlakozás: {MQTT_BROKER}:{MQTT_PORT} "
          f"(timeout: {SENSOR_TIMEOUT:.0f} s)")
    while True:
        try:
            client.connect(MQTT_BROKER, MQTT_PORT, 60)
            break
        except Exception as e:
            print(f"[SUBSCRIBER] Broker nem érhető el ({e}), újrapróbálás 2 s múlva")
            time.sleep(2)

    threading.Thread(target=timeout_figyelo, args=(client,), daemon=True).start()
    client.loop_forever(retry_first_connection=True)


if __name__ == "__main__":
    main()
