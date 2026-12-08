# Bor Pince Monitoring Rendszer

Vörösbor-érlelő pince hőmérséklet- és páratartalom-monitoring rendszere MQTT-alapú publish/subscribe adatút segítségével.

## Követelmények

- Vörösbor érlelés: **14–16 °C**, **70–80% RH**
- Valós idejű monitoring
- Riasztás küszöbérték túllépés, kiugró (valószerűtlen) érték és szenzor-elhallgatás (10 s timeout) esetén
- Adatok tárolása és megjelenítése

## Architektúra
```
[Szenzor szimulátor] → [MQTT Publisher] → [Mosquitto Broker]
                                                    ↓
                                 [Subscriber] → [SQLite]
                                      │  riasztás: pince/szenzor1/riasztas
                                      ↓
                          [Node-RED dashboard] (gauge, grafikon, riasztások)
```

## Technológiák

| Komponens | Eszköz |
|-----------|--------|
| Nyelv | Python 3.11 |
| MQTT kliens | paho-mqtt |
| Broker | Eclipse Mosquitto 2.0 |
| Adatbázis | SQLite |
| Dashboard | Node-RED + node-red-dashboard (flow: `nodered/flows.json`) |
| Konténerizáció | Docker + docker-compose |

## Telepítés és futtatás

### Előfeltételek

- Docker Desktop
- Docker Compose
- Python 3.11+ (fejlesztéshez)

### Indítás

```bash
# Az összes szolgáltatás indítása
docker-compose up -d

# Naplók megtekintése
docker-compose logs -f

# Leállítás
docker-compose down
```

### Elérés

- **Node-RED dashboard:** http://localhost:1880/ui
- **Node-RED szerkesztő (flow):** http://localhost:1880
- **MQTT broker:** localhost:1883
- **MQTT WebSocket:** localhost:9001

### MQTT topicok

| Topic | Tartalom |
|-------|----------|
| `pince/szenzor1/homerseklet` | `{"value", "unit": "C", "timestamp", "seq", "sent_epoch"}` |
| `pince/szenzor1/paratartalom` | `{"value", "unit": "%RH", "timestamp", "seq", "sent_epoch"}` |
| `pince/szenzor1/anomalia` | szimulált anomália jelzés |
| `pince/szenzor1/riasztas` | a subscriber riasztásai: `homerseklet`, `paratartalom`, `kiugro_ertek`, `anomalia`, `timeout`, `timeout_vege` |

## Tesztek (verifikáció)

```bash
docker compose up -d --build
pip install paho-mqtt==2.1.0
python tests/run_tests.py
```

A tesztsor (TC-01 … TC-08) méri a mintavételi periódust, a késleltetést, az adatvesztést,
a küszöbérték-, kiugróérték- és timeout-riasztást (hibainjektálással), valamint a broker
újraindítás utáni helyreállást. Eredmények: `tests/eredmenyek/`, összefoglaló:
`docs/meresek_es_verifikacio.md`.

## Projekt struktúra

```
bor-pince-monitoring/
├── docker-compose.yml
├── mosquitto/
├── simulator/
├── publisher/
├── subscriber/
├── database/
├── nodered/        # Node-RED Dockerfile + flows.json (dashboard)
├── tests/          # run_tests.py + mért eredmények
└── docs/
```

## Szerző

Kiss Patrik (J1OM3G)
Mérnökinformatikus, Széchenyi István Egyetem
Ipar 4.0 tárgy, 2026/27-1