# Mért jelek és verifikáció

Ez a fájl a dokumentáció „Verifikáció” és „Mért jelek” fejezetének alapja. A számokat a `tests/run_tests.py` automatizált tesztsor mérte a futó docker-compose rendszeren (2026-12-08). A nyers eredmények a `tests/eredmenyek/teszt_eredmenyek.json` és a `tests/eredmenyek/teszt_eredmenyek.md` fájlban vannak.

## 1. A mért jelek leírása

| Jel | MQTT topic | Mértékegység | Mintavétel | Forrás | Bizonytalanság |
|-----|------------|--------------|------------|--------|----------------|
| Hőmérséklet | `pince/szenzor1/homerseklet` | °C | 5 s (0,2 Hz) | szimulált szenzor (`simulator/szimulator.py`) | Gauss-zaj, σ = 0,1 °C (a DHT22 adatlapja szerint ±0,5 °C) |
| Relatív páratartalom | `pince/szenzor1/paratartalom` | % RH | 5 s (0,2 Hz) | szimulált szenzor | Gauss-zaj, σ = 0,5 % RH (a DHT22 adatlapja szerint ±2 % RH) |
| Anomália jelzés | `pince/szenzor1/anomalia` | logikai | eseményvezérelt | szimulátor (1 % esély mérésenként) | – |
| Riasztás | `pince/szenzor1/riasztas` | JSON (típus, üzenet) | eseményvezérelt | subscriber | – |

A szimulált jel összetevői: alapérték (15 °C, 75 % RH), napi szinuszos ciklus (±0,3 °C, ±1,5 % RH), lassú véletlen drift (±1 °C, ±3 % RH korláttal), mérési zaj, valamint ritka anomália. Az anomália ajtónyitást vagy hűtéshibát modellez: 3–10 mérésen át +1…3 °C és −2…−5 % RH eltérést okoz.

Minden üzenet tartalmazza a mérés időbélyegét, a publisher sorszámát (`seq`) és a küldés idejét (`sent_epoch`). A subscriber ezekből számítja a késleltetést, és ezekből derül ki az esetleges adatvesztés.

### A tárolt mérések statisztikája

Időszak: 2026-10-12 – 2026-12-08, 11 471 mérés (SQLite, `meresek` tábla).

| Jel | Átlag | Szórás | Min | Max | Tűréshatáron kívül |
|-----|-------|--------|-----|-----|--------------------|
| Hőmérséklet [°C] | 15,27 | 0,46 | 14,50 | 18,40 | 4,55 % |
| Rel. páratartalom [%] | 75,58 | 1,13 | 68,94 | 77,90 | 0,23 % |

A tűréshatárt (14–16 °C, 70–80 % RH) szinte kizárólag a szimulált anomáliák lépik át. Ezt mutatja a riasztások száma is: 523 hőmérséklet-, 27 páratartalom- és 268 anomália-riasztás keletkezett.

## 2. Tesztesetek és mért eredmények

| ID | Teszt | Elvárt | Mért eredmény | Értékelés |
|----|-------|--------|---------------|-----------|
| TC-01 | Normál működés | 5 s-enként új mérés | 60 s alatt 12 mérés; periódus átlaga 5,000 s, szórása 2,2 ms; nincs kihagyott sorszám | Megfelelt |
| TC-02 | Hőmérséklet-riasztás | riasztás, ha T > 16 °C | 17,2 °C injektálva → riasztás 87 ms alatt (MQTT + DB) | Megfelelt |
| TC-03 | Páratartalom-riasztás | riasztás, ha RH < 70 % | 65 % injektálva → riasztás 86 ms alatt | Megfelelt |
| TC-04 | Szenzor elhallgatás | timeout-riasztás 10 s után | riasztás 10,41 s csend után; a helyreállás jelzése az első új üzenet után 36 ms-mal | Megfelelt |
| TC-05 | Kiugró érték | 99 °C detektálása | `kiugro_ertek` riasztás 88 ms alatt; a mérés `kiugro=1` jelöléssel tárolódik | Megfelelt |
| TC-06 | Késleltetés | < 2000 ms (NFR-02) | n = 112; átlag 5,3 ms, medián 5,5 ms, p95 10,8 ms, max 28,4 ms | Megfelelt |
| TC-07 | Adatvesztés (QoS 1) | 100/100 | 100/100 mérés (200 MQTT üzenet, 20 mérés/s), 0 % veszteség | Megfelelt |
| TC-08 | Broker újraindítás | újracsatlakozás, folytatás | a broker újraindítása 1,0 s; az első új mérés 10,8 s múlva került a DB-be; 0 kiesett mérés | Megfelelt |

### Hibainjektálás módszere

A TC-02, -03, -04, -05 és -07 tesztek idejére a teszt leállítja a valódi publishert (`docker stop bor-publisher`). Helyette egy teszt-publisher küld szándékosan hibás vagy speciális adatot ugyanazokra a topicokra, majd a végén a valódi publisher újraindul. A riasztásokat a teszt egy külön MQTT kliensen figyeli (`pince/szenzor1/riasztas`), és az adatbázisban is ellenőrzi őket. A TC-08 a valódi publisherrel fut, a teszt a `docker restart bor-mosquitto` paranccsal indítja újra a brokert.

## 3. Az eredmények értelmezése

- **Időzítés:** a publish → feldolgozás → DB írás késleltetése ezredmásodperces nagyságrendű, két-három nagyságrenddel az NFR-02 követelmény (2 s) alatt marad. A pince termikus időállandója órás nagyságrendű, így a rendszer reakcióidejét gyakorlatilag a mintavételi periódus (5 s) határozza meg, nem a hálózat.
- **Timeout:** a 10,41 s-os riasztási idő a 10 s-os határ és a figyelő szál 1 s-os ellenőrzési periódusa közé esik, ami megfelel a tervezettnek. Rosszabb esetben a hiba a beállított határ után legfeljebb ~1 s-mal derül ki.
- **Megbízhatóság:** QoS 1 mellett nem volt adatvesztés. A broker újraindításakor a paho kliens a kapcsolat nélküli időszakban sorba állította az üzeneteket, és újracsatlakozás után elküldte őket, ezért nem esett ki mérés. A ~10,8 s-os helyreállás nagyobb, mint a 10 s-os timeout, így broker-kiesésnél a subscriber jogosan timeout-riasztást is adhat.
- **Korlát:** a mérések szimulált szenzorral, egy gépen futó konténerekkel készültek. Valódi hálózaton és fizikai szenzorral a késleltetés és a zaj nagyobb lehet.

## 4. Reprodukálás

```bash
docker compose up -d --build
pip install paho-mqtt==2.1.0
python tests/run_tests.py
```
