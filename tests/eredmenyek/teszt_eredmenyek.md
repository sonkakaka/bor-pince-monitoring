# Teszteredmények

Futtatás: 2026-12-08T09:36:54  
Környezet: docker compose (Mosquitto 2.0, Python 3.11 publisher/subscriber, Node-RED), teszt kliens: paho-mqtt, QoS 1

| ID | Teszt | Elvárt | Mért eredmény | Értékelés |
|----|-------|--------|---------------|-----------|
| TC-01 | Normál működés (mintavétel) | 5 s-enként új mérés | 12 mérés 60 s alatt, periódus átlag 5.000 s (szórás 2.2 ms), kihagyott sorszám: 0 | MEGFELELT |
| TC-02 | Hőmérséklet küszöbérték-riasztás | riasztás, ha T > 16 °C | 'homerseklet' riasztás 87.0 ms alatt (MQTT + DB): Hőmérséklet riasztás: 17.2°C (határ: 14.0-16.0) | MEGFELELT |
| TC-03 | Páratartalom küszöbérték-riasztás | riasztás, ha RH < 70 % | 'paratartalom' riasztás 86.0 ms alatt (MQTT + DB): Páratartalom riasztás: 65.0% (határ: 70.0-80.0) | MEGFELELT |
| TC-04 | Szenzor elhallgatás (timeout) | timeout riasztás 10 s után, helyreállás jelzése | timeout riasztás 10.41 s csend után; helyreállás jelzés 36.0 ms alatt | MEGFELELT |
| TC-05 | Kiugró érték (szenzorhiba) | anomália detektálva 99 °C-nál | 'kiugro_ertek' riasztás 87.8 ms alatt (MQTT + DB): Valószerűtlen mérés (szenzorhiba?): T=99.0°C, RH=75.0% | MEGFELELT |
| TC-06 | Késleltetés mérés | < 2000 ms (NFR-02) | n=112, átlag 5.3 ms, medián 5.5 ms, p95 10.8 ms, max 28.4 ms | MEGFELELT |
| TC-07 | Adatvesztés (QoS 1) | 100/100 mérés megérkezik | 100/100 megérkezett (0.0% veszteség), küldési idő 5.3 s, 20 mérés/s | MEGFELELT |
| TC-08 | Broker újraindítás | automatikus újracsatlakozás, folytatás | broker restart 1.0 s, első új mérés a DB-ben 10.8 s után; kiesett mérések: 0 (seq []) | MEGFELELT |

## A tárolt mérési adatok statisztikája

Időszak: 2026-10-12T10:22:48 – 2026-12-08T09:38:58, 11471 mérés

| Jel | Átlag | Szórás | Min | Max | Tűréshatáron kívül |
|-----|-------|--------|-----|-----|--------------------|
| Hőmérséklet [°C] | 15.27 | 0.46 | 14.50 | 18.40 | 4.55 % |
| Rel. páratartalom [%] | 75.58 | 1.13 | 68.94 | 77.90 | 0.23 % |

Riasztások típusonként: anomalia: 268, homerseklet: 523, kiugro_ertek: 1, paratartalom: 27, timeout: 1, timeout_vege: 1
