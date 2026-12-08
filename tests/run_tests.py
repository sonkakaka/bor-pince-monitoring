"""
Automatizált verifikáció (TC-01 ... TC-08)

A futó docker-compose rendszeren méri:
  - a mintavételi periódust (TC-01),
  - a küszöbérték- és kiugróérték-riasztást hibainjektálással (TC-02, 03, 05),
  - a szenzor-timeout riasztást és annak reakcióidejét (TC-04),
  - a publish -> subscriber (DB írás) késleltetést (TC-06),
  - az adatvesztést 100 QoS 1 üzenetnél (TC-07),
  - a broker-újraindítás utáni helyreállást (TC-08).

Futtatás (a projekt gyökeréből, futó rendszer mellett):
    docker compose up -d --build
    python tests/run_tests.py

Az eredmények: tests/eredmenyek/teszt_eredmenyek.json és .md
A teszt a hibainjektáláshoz ideiglenesen leállítja a bor-publisher
konténert, a végén újraindítja.
"""

import json
import os
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime

import paho.mqtt.client as mqtt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "database", "data", "pince.db")
OUT_DIR = os.path.join(ROOT, "tests", "eredmenyek")
BROKER = os.getenv("MQTT_BROKER", "localhost")
PORT = int(os.getenv("MQTT_PORT", 1883))
TOPIC = "pince/szenzor1"
SENSOR_TIMEOUT = 10.0  # docker-compose.yml SENSOR_TIMEOUT

eredmenyek = []


# --------------------------------------------------------------- segédek
def docker(*args):
    r = subprocess.run(["docker", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()


def db_query(sql, params=()):
    conn = sqlite3.connect(DB_PATH, timeout=5)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def utolso_id():
    return db_query("SELECT COALESCE(MAX(id), 0) FROM meresek")[0][0]


def pct(adat, p):
    s = sorted(adat)
    k = (len(s) - 1) * p / 100
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def rogzit(tc, nev, elvart, mert, siker, reszletek=None):
    eredmenyek.append({
        "id": tc, "nev": nev, "elvart": elvart, "mert": mert,
        "eredmeny": "MEGFELELT" if siker else "NEM FELELT MEG",
        "reszletek": reszletek or {},
    })
    print(f"  -> {tc}: {'MEGFELELT' if siker else 'NEM FELELT MEG'} | {mert}")


class Figyelo:
    """MQTT kliens, amely gyűjti a subscriber által publikált riasztásokat."""

    def __init__(self):
        self.riasztasok = []
        self.lock = threading.Lock()
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="teszt-figyelo")
        self.c.on_connect = lambda c, u, f, rc, p: c.subscribe(f"{TOPIC}/riasztas", qos=1)
        self.c.on_message = self._msg
        self.c.connect(BROKER, PORT, 60)
        self.c.loop_start()
        time.sleep(1)

    def _msg(self, c, u, msg):
        with self.lock:
            self.riasztasok.append((time.time(), json.loads(msg.payload.decode())))

    def var(self, tipus, ota, max_var):
        """Vár egy adott típusú riasztásra 'ota' időpont után; (ido, payload) vagy None."""
        hatar = time.time() + max_var
        while time.time() < hatar:
            with self.lock:
                for t, r in self.riasztasok:
                    if t >= ota and r.get("tipus") == tipus:
                        return t, r
            time.sleep(0.05)
        return None

    def stop(self):
        self.c.loop_stop()
        self.c.disconnect()


class TesztPublisher:
    """Hibainjektáló publisher (a valódi publisher helyett, azonos topicokra)."""

    def __init__(self):
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="teszt-publisher")
        self.c.connect(BROKER, PORT, 60)
        self.c.loop_start()
        time.sleep(0.5)

    def kuld(self, seq, h, rh):
        ts = datetime.now().isoformat()
        infos = []
        for alt, ertek, egys in (("homerseklet", h, "C"), ("paratartalom", rh, "%RH")):
            infos.append(self.c.publish(f"{TOPIC}/{alt}", json.dumps({
                "value": ertek, "unit": egys, "timestamp": ts,
                "seq": seq, "sent_epoch": time.time(),
            }), qos=1))
        for i in infos:
            i.wait_for_publish(5)
        return time.time()

    def stop(self):
        self.c.loop_stop()
        self.c.disconnect()


# --------------------------------------------------------------- tesztek
def tc01_tc06_normal(ido_s=60):
    print(f"\nTC-01 / TC-06: normál működés, {ido_s} s megfigyelés")
    start_id = utolso_id()
    time.sleep(ido_s)
    sorok = db_query(
        "SELECT seq, fogadas_ts, kesleltetes_ms, homerseklet, paratartalom FROM meresek "
        "WHERE id > ? AND seq < 100000 ORDER BY id", (start_id,))
    idok = [datetime.fromisoformat(s[1]).timestamp() for s in sorok]
    periodusok = [b - a for a, b in zip(idok, idok[1:])]
    seqs = [s[0] for s in sorok]
    hiany = (max(seqs) - min(seqs) + 1 - len(set(seqs))) if seqs else None
    siker = len(sorok) >= ido_s / 5 - 1 and periodusok and abs(statistics.mean(periodusok) - 5) < 0.5
    rogzit("TC-01", "Normál működés (mintavétel)", "5 s-enként új mérés",
           f"{len(sorok)} mérés {ido_s} s alatt, periódus átlag "
           f"{statistics.mean(periodusok):.3f} s (szórás {statistics.pstdev(periodusok)*1000:.1f} ms), "
           f"kihagyott sorszám: {hiany}",
           siker, {"meresek": len(sorok), "periodus_atlag_s": statistics.mean(periodusok),
                   "periodus_szoras_s": statistics.pstdev(periodusok),
                   "periodus_min_s": min(periodusok), "periodus_max_s": max(periodusok),
                   "kihagyott_seq": hiany})

    lat = [s[2] for s in sorok if s[2] is not None]
    return lat


def tc06(lat_normal, lat_burst):
    print("\nTC-06: késleltetés (publish -> subscriber DB írás)")
    lat = lat_normal + lat_burst
    d = {
        "minta": len(lat), "min_ms": min(lat), "atlag_ms": statistics.mean(lat),
        "median_ms": statistics.median(lat), "p95_ms": pct(lat, 95),
        "p99_ms": pct(lat, 99), "max_ms": max(lat),
        "normal_uzem_atlag_ms": statistics.mean(lat_normal) if lat_normal else None,
        "terheleses_atlag_ms": statistics.mean(lat_burst) if lat_burst else None,
    }
    rogzit("TC-06", "Késleltetés mérés", "< 2000 ms (NFR-02)",
           f"n={d['minta']}, átlag {d['atlag_ms']:.1f} ms, medián {d['median_ms']:.1f} ms, "
           f"p95 {d['p95_ms']:.1f} ms, max {d['max_ms']:.1f} ms",
           d["max_ms"] < 2000, d)


def tc07_adatvesztes(pub, n=100):
    print(f"\nTC-07: adatvesztés, {n} mérés (= {2*n} MQTT üzenet) QoS 1-gyel")
    base = 100000 + int(time.time()) % 100000 * 1000
    start = time.time()
    for i in range(n):
        pub.kuld(base + i, 15.0, 75.0)
        time.sleep(0.05)
    time.sleep(3)
    sorok = db_query("SELECT seq, kesleltetes_ms FROM meresek WHERE seq >= ? AND seq < ?",
                     (base, base + n))
    megj = len({s[0] for s in sorok})
    rogzit("TC-07", "Adatvesztés (QoS 1)", f"{n}/{n} mérés megérkezik",
           f"{megj}/{n} megérkezett ({(n-megj)/n*100:.1f}% veszteség), "
           f"küldési idő {time.time()-start-3:.1f} s, 20 mérés/s",
           megj == n, {"kuldott": n, "megerkezett": megj})
    return [s[1] for s in sorok if s[1] is not None]


def riasztas_teszt(pub, fig, tc, nev, h, rh, tipus, elvart):
    print(f"\n{tc}: {nev} (injektált T={h} °C, RH={rh} %)")
    t0 = pub.kuld(900000 + int(time.time()) % 10000, h, rh)
    talalat = fig.var(tipus, t0 - 0.01, 5)
    db = db_query("SELECT tipus, uzenet FROM riasztasok WHERE tipus = ? ORDER BY id DESC LIMIT 1",
                  (tipus,))
    if talalat:
        reakcio = (talalat[0] - t0) * 1000
        rogzit(tc, nev, elvart,
               f"'{tipus}' riasztás {reakcio:.1f} ms alatt (MQTT + DB): {talalat[1]['uzenet']}",
               bool(db), {"reakcioido_ms": reakcio, "uzenet": talalat[1]["uzenet"]})
    else:
        rogzit(tc, nev, elvart, "nem érkezett riasztás 5 s alatt", False)


def tc04_timeout(pub, fig):
    print(f"\nTC-04: szenzor elhallgatás (timeout = {SENSOR_TIMEOUT:.0f} s)")
    t_utolso = pub.kuld(800000, 15.0, 75.0)
    talalat = fig.var("timeout", t_utolso, SENSOR_TIMEOUT + 10)
    if not talalat:
        rogzit("TC-04", "Szenzor elhallgatás", f"timeout riasztás ~{SENSOR_TIMEOUT:.0f} s után",
               "nem érkezett timeout riasztás", False)
        return
    eltelt = talalat[0] - t_utolso
    # helyreállás
    t_ujra = pub.kuld(800001, 15.0, 75.0)
    vege = fig.var("timeout_vege", t_ujra - 0.01, 5)
    rogzit("TC-04", "Szenzor elhallgatás (timeout)",
           f"timeout riasztás {SENSOR_TIMEOUT:.0f} s után, helyreállás jelzése",
           f"timeout riasztás {eltelt:.2f} s csend után; helyreállás jelzés "
           f"{((vege[0]-t_ujra)*1000 if vege else float('nan')):.1f} ms alatt",
           SENSOR_TIMEOUT <= eltelt <= SENSOR_TIMEOUT + 1.5 and vege is not None,
           {"timeout_utan_s": eltelt, "uzenet": talalat[1]["uzenet"],
            "helyreallas_ms": (vege[0] - t_ujra) * 1000 if vege else None})


def tc08_broker_restart():
    print("\nTC-08: broker újraindítás (valódi publisherrel)")
    time.sleep(12)  # legyen előtte néhány normál mérés
    start_id = utolso_id()
    max_seq_elotte = db_query("SELECT MAX(seq) FROM meresek WHERE seq < 100000")[0][0]
    t0 = time.time()
    docker("restart", "bor-mosquitto")
    t_broker = time.time()
    # első új mérés a DB-ben
    elso = None
    while time.time() - t0 < 60:
        r = db_query("SELECT seq, fogadas_ts FROM meresek WHERE id > ? AND seq < 100000 "
                     "AND fogadas_ts >= ? ORDER BY id LIMIT 1",
                     (start_id, datetime.fromtimestamp(t_broker).isoformat()))
        if r:
            elso = r[0]
            break
        time.sleep(0.2)
    time.sleep(15)
    seqs = [s[0] for s in db_query(
        "SELECT seq FROM meresek WHERE id > ? AND seq < 100000", (start_id,))]
    if elso:
        helyre = datetime.fromisoformat(elso[1]).timestamp() - t0
        hianyzo = sorted(set(range(max_seq_elotte + 1, max(seqs) + 1)) - set(seqs))
        rogzit("TC-08", "Broker újraindítás", "automatikus újracsatlakozás, folytatás",
               f"broker restart {t_broker-t0:.1f} s, első új mérés a DB-ben {helyre:.1f} s után; "
               f"kiesett mérések: {len(hianyzo)} (seq {hianyzo})",
               True, {"restart_s": t_broker - t0, "helyreallas_s": helyre,
                      "kiesett_meresek": hianyzo})
    else:
        rogzit("TC-08", "Broker újraindítás", "automatikus újracsatlakozás",
               "60 s alatt nem érkezett új mérés", False)


def adat_statisztika():
    """A teljes eddigi mérési adatbázis statisztikája (mért jelek leírásához)."""
    sorok = db_query("SELECT homerseklet, paratartalom, homerseklet_riasztas, paratartalom_riasztas, "
                     "timestamp FROM meresek WHERE seq IS NULL OR seq < 100000")
    h = [s[0] for s in sorok if s[0] is not None and -10 <= s[0] <= 40]
    rh = [s[1] for s in sorok if s[1] is not None and 0 <= s[1] <= 100]
    riaszt = db_query("SELECT tipus, COUNT(*) FROM riasztasok GROUP BY tipus")
    return {
        "meresek_szama": len(sorok),
        "elso": min(s[4] for s in sorok), "utolso": max(s[4] for s in sorok),
        "homerseklet": {"atlag": statistics.mean(h), "szoras": statistics.pstdev(h),
                        "min": min(h), "max": max(h)},
        "paratartalom": {"atlag": statistics.mean(rh), "szoras": statistics.pstdev(rh),
                         "min": min(rh), "max": max(rh)},
        "homerseklet_kivul_arany": sum(s[2] or 0 for s in sorok) / len(sorok),
        "paratartalom_kivul_arany": sum(s[3] or 0 for s in sorok) / len(sorok),
        "riasztasok_tipusonkent": dict(riaszt),
    }


def iras(stat, kezdes):
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "teszt_eredmenyek.json"), "w", encoding="utf-8") as f:
        json.dump({"futtatas": kezdes, "tesztek": eredmenyek, "adat_statisztika": stat},
                  f, ensure_ascii=False, indent=2)
    sor = [f"# Teszteredmények\n", f"Futtatás: {kezdes}  \n"
           f"Környezet: docker compose (Mosquitto 2.0, Python 3.11 publisher/subscriber, Node-RED), "
           f"teszt kliens: paho-mqtt, QoS 1\n",
           "| ID | Teszt | Elvárt | Mért eredmény | Értékelés |",
           "|----|-------|--------|---------------|-----------|"]
    for e in sorted(eredmenyek, key=lambda x: x["id"]):
        sor.append(f"| {e['id']} | {e['nev']} | {e['elvart']} | {e['mert']} | {e['eredmeny']} |")
    h, rh = stat["homerseklet"], stat["paratartalom"]
    sor += ["", "## A tárolt mérési adatok statisztikája", "",
            f"Időszak: {stat['elso'][:19]} – {stat['utolso'][:19]}, {stat['meresek_szama']} mérés",
            "", "| Jel | Átlag | Szórás | Min | Max | Tűréshatáron kívül |",
            "|-----|-------|--------|-----|-----|--------------------|",
            f"| Hőmérséklet [°C] | {h['atlag']:.2f} | {h['szoras']:.2f} | {h['min']:.2f} | {h['max']:.2f} | "
            f"{stat['homerseklet_kivul_arany']*100:.2f} % |",
            f"| Rel. páratartalom [%] | {rh['atlag']:.2f} | {rh['szoras']:.2f} | {rh['min']:.2f} | {rh['max']:.2f} | "
            f"{stat['paratartalom_kivul_arany']*100:.2f} % |",
            "", "Riasztások típusonként: " +
            ", ".join(f"{k}: {v}" for k, v in stat["riasztasok_tipusonkent"].items())]
    with open(os.path.join(OUT_DIR, "teszt_eredmenyek.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(sor) + "\n")


def main():
    if not os.path.exists(DB_PATH):
        sys.exit(f"Nincs adatbázis: {DB_PATH} (fut a rendszer?)")
    kezdes = datetime.now().isoformat(timespec="seconds")
    fig = Figyelo()

    lat_normal = tc01_tc06_normal(60)
    tc08_broker_restart()

    print("\n[publisher leállítása a hibainjektáláshoz]")
    docker("stop", "bor-publisher")
    pub = TesztPublisher()
    try:
        riasztas_teszt(pub, fig, "TC-02", "Hőmérséklet küszöbérték-riasztás", 17.2, 75.0,
                       "homerseklet", "riasztás, ha T > 16 °C")
        riasztas_teszt(pub, fig, "TC-03", "Páratartalom küszöbérték-riasztás", 15.0, 65.0,
                       "paratartalom", "riasztás, ha RH < 70 %")
        riasztas_teszt(pub, fig, "TC-05", "Kiugró érték (szenzorhiba)", 99.0, 75.0,
                       "kiugro_ertek", "anomália detektálva 99 °C-nál")
        tc04_timeout(pub, fig)
        lat_burst = tc07_adatvesztes(pub, 100)
    finally:
        pub.stop()
        print("\n[publisher újraindítása]")
        docker("start", "bor-publisher")

    tc06(lat_normal, lat_burst)
    fig.stop()
    stat = adat_statisztika()
    iras(stat, kezdes)
    print(f"\nKész. Eredmények: {OUT_DIR}")


if __name__ == "__main__":
    main()
