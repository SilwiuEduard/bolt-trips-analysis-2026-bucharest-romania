# Bolt Executive Analytics 2026 - Power BI Build Log & Architecture Guide

Acest document consemnează toți pașii de arhitectură, transformare a datelor (Power Query / M), modelare dimensională (Star Schema), măsuri DAX și design UX/UI realizați în construirea raportului executiv pentru activitatea Bolt București 2026.

---

## 1. Inițializarea Proiectului & Configurare Format
- **Format ales:** `Power BI Project (*.pbip)`
- **Nume fișier:** `Bolt_Executive_Analytics_2026.pbip`
- **Cale locală:** `D:\01. Career\5. Data Analyst\3. Proiect Bolt\bolt-trips-analysis-2026-bucharest-romania\powerbi\`
- **De ce `.pbip` și nu `.pbix` standard?**
  - Sprijină controlul versiunilor (Git) prin salvarea definițiilor de tabele, măsuri DAX (`definition.tmdl` / `model.bim`) și componente vizuale (`.json`) în format text uman lizibil.
  - Permite audit direct de cod, colaborare și automatizare CI/CD.

---

## 2. Ingestie & Conectare la Sursa de Date (Cloud Lakehouse)
- **Arhitectură Medallion:** Datele provin din containerul `silver` din Azure Blob Storage (`bolttrips.blob.core.windows.net`), reprezentând comenzile curățate și standardizate din BigQuery.

### 2.1. Conectare la Azure Blob Storage
1. În Power BI Desktop: `Home` -> `Get Data` -> `More...` -> `Azure Blob Storage`.
2. **Account name or URL:** `bolttrips` (sau `https://bolttrips.blob.core.windows.net`).
3. **Autentificare:** `Account Key` (extrasă din Azure Portal / connection string securizat).
4. **Navigator:** Selectare container `silver`.
5. **Decizie cheie:** Clic pe **`Transform Data`** (evităm `Load` direct pentru a preveni încărcarea metadatelor brute de fișiere).

### 2.2. Pregătire tabel de fapte: `FactTrips`
1. În **Power Query Editor**, redenumire query curent din `silver` în **`FactTrips`**.
2. **Filtrare fișier sursă:**
   - Pe coloana `Name`, aplicat filtru: selectat doar `silver_orders_000000000000.csv` (exclus `silver_state_logs...`).
3. **Despachetare conținut CSV:**
   - Clic pe `Combine Files` pe coloana `Content`.
   - Setări confirmate în dialogul *Combine Files*: Encoding `65001: Unicode (UTF-8)`, Delimiter: `Comma`.
   - Parsare finalizată cu succes.
4. **Column Pruning (Choose Columns):**
   - Reducere de la 68 de coloane la coloanele esențiale pentru analiză (optimizare VertiPaq & memorie).
   - > **Notă flexibilitate & mentenanță:** Oricând se dorește adăugarea sau eliminarea unor coloane în viitor, se dă clic pe rotița dințată (⚙️) din dreptul pasului `Removed Other Columns` (sau dublu-clic pe pas) din panoul *Applied Steps*, iar fereastra de selecție se redeschide fără a afecta pașii următori.
   - **Coloane reținute:**
     - *Identificare & Clasificare:* `order_reference`, `payment_method`, `order_status`, `driver_cancelled_reason`, `is_optional`, `price_review_reason`, `category_info_name`.
     - *Distanțe:* `pickup_distance_km`, `ride_distance_km`, `total_trip_distance_km`, `predicted_ride_distance_km`, `dif_distance_vs_predicted`.
     - *Durate:* `pickup_duration_seconds`, `ride_duration_seconds`, `total_trip_duration_seconds` (standardizat pe secunde/întregi).
     - *Financiar:* `lei_per_km_ride`, `lei_per_km_total`, `lei_per_min_ride`, `lei_per_min_total`, `order_price_ride_price`, `order_price_net_earnings`, `order_price_commission`, `order_price_booking_fee`, `order_price_cancellation_fee`, `order_price_cash_discount`, `order_price_in_app_discount`, `order_price_tip`, `order_price_toll_fee`.
     - *Geografic:* `pickup_address`, `destination_address`.
     - *Timestamps:* `order_created_datetime`, `order_accepted_datetime`, `order_pickup_datetime`, `order_drop_off_datetime`, `order_finished_datetime`, `order_cancelled_datetime`, `order_no_show_datetime`, `payment_confirmed_datetime`, `ingestion_datetime`.

5. **Optimizare & Corectare Tipuri de Date (Data Types):**
   - Corectat `order_price_tip`, `order_price_booking_fee`, `order_price_cancellation_fee` din Whole Number (`123`) în **Decimal Number (`1.2`)** pentru a preveni erorile de refresh sau trunchierea zecimalelor financiare.
   - Corectat `order_no_show_datetime` din Any (`ABC 123`) în **Date/Time (`📅🕒`)** pentru consistență temporală și funcții de durată DATEDIFF.

6. **Creare Chei Dimensionale în Tabelul de Fapte:**
   - **`TripDate` (Date):**
     `DateTime.Date( if [order_finished_datetime] <> null then [order_finished_datetime] else [order_created_datetime] )`
     *Rol:* Cheie curată de dată (fără oră) pentru relația activă (1:*) cu `DimDate`.
   - **`TripHour` (Whole Number):**
     `Time.Hour( DateTime.Time( if [order_finished_datetime] <> null then [order_finished_datetime] else [order_created_datetime] ) )`
     *Rol:* Cheie numerică de la 0 la 23 pentru relația cu `DimTime` (analize orare, rush hours).

---

## 3. Construirea Modelului Dimensional (Star Schema)

### 3.1. Dimensiunea de Timp: `DimTime`
- Creată ca **Blank Query** generat pur în cod M (fără dependență de fișiere externe).
- **Granularitate:** 24 de rânduri (orele 0 - 23).
- **Coloane generate:**
  - `Hour` (Int64.Type) - Cheie primară (0..23) legată la `FactTrips[TripHour]`.
  - `HourLabel` (Text) - Format afișare vizuală ("00:00", "01:00", ..., "23:00").
  - `TimeOfDay` (Text) - Segmente operaționale specifice București:
    - `Noaptea (00-06)`
    - `Vârf Dimineață (06-10)`
    - `Prânz & Zi (10-15)`
    - `Vârf Zi (15-19)`
    - `Seara (19-24)`
  - `TimeOfDayOrder` (Int64, ascunsă) - Ordinea cronologică a intervalelor (1..5), folosită doar pentru *Sort by Column* pe `TimeOfDay` (altfel intervalele s-ar sorta alfabetic).
  - `IsPeakHour` (Logical) - Marcaj binar ore de vârf (`TRUE` pentru 06-10 și 15-19).

### 3.2. Dimensiunea Calendaristică Oficială: `DimDate`
- Creată ca **Blank Query** pur în cod M pe anul de analiză 2026 (`#date(2026, 1, 1)` - `#date(2026, 12, 31)`).
- **Standarde Time Intelligence respectate:**
  - Fără discontinuități / goluri de zile (365 zile consecutive).
  - Fără valori duplicate, tip strict `Date`.
  - Săptămâna începe Luni (`Day.Monday`), aliniat cu ciclurile de decontare Bolt și standardul ISO.
- **Coloane generate:**
  - `Date` (Date) - Cheie primară (1:*) către `FactTrips[TripDate]`.
  - `Year`, `MonthNumber`, `MonthName` (română: Ianuarie..Decembrie), `MonthShort`.
  - `YearMonth` ("Mar 2026") asociat cheii `YearMonthKey` (202603).
  - `WeekNumber`, `WeekLabel` ("Săpt 09").
  - `DayOfWeekNumber` (1=Luni .. 7=Duminică), `DayOfWeekName` (Luni..Duminică), `DayOfWeekShort`.
  - `IsWeekend` (Logical: TRUE pentru Sâmbătă și Duminică).

---

## 4. Foaia de Parcurs (Next Steps / Roadmap)

### Pasul 1 ✅ (finalizat 30.11.2026): Configurare Model View (Relații & Setări)
1. **Dezactivare Auto Date/Time:** `File` -> `Options and settings` -> `Options` -> *CURRENT FILE* -> `Data Load` -> debifat *Auto date/time*.
   - Rezultat: au dispărut cele 11 tabele ascunse `LocalDateTable_*` + `DateTableTemplate_*` (câte una pe fiecare coloană de dată) și relațiile lor automate. În `model.tmdl`: `__PBI_TimeIntelligenceEnabled = 0`.
2. **Relații Star Schema** (Model view, drag & drop din tabelul de fapte peste dimensiune):
   - `FactTrips[TripDate]` `*` ---> `1` `DimDate[Date]` (Many to one, Single, Active).
   - `FactTrips[TripHour]` `*` ---> `1` `DimTime[Hour]` (Many to one, Single, Active).
   - În `relationships.tmdl` apar doar `fromColumn` / `toColumn`: *:1 și Single sunt valorile implicite, TMDL nu le mai scrie.
3. **Marcare Date Table:** panoul *Data* -> clic dreapta pe `DimDate` -> `Mark as date table` -> coloana `Date` (validare: unică, fără goluri, tip Date). În TMDL: `dataCategory: Time` pe tabel și `isKey` pe `Date`.
4. **Sort by Column** (`Column tools` -> `Sort by column`):
   - `DimDate[MonthName]`, `DimDate[MonthShort]` -> `MonthNumber`.
   - `DimDate[YearMonth]` -> `YearMonthKey`.
   - `DimDate[DayOfWeekName]`, `DimDate[DayOfWeekShort]` -> `DayOfWeekNumber`.
   - `DimTime[HourLabel]` -> `Hour`.
   - `DimTime[TimeOfDay]` -> `TimeOfDayOrder` (coloană nouă adăugată în Power Query; eticheta 10-15 corectată în `Prânz & Zi (10-15)`).
5. **Summarization = Don't summarize** pe coloanele numerice din dimensiuni (`Year`, `MonthNumber`, `WeekNumber`, `DayOfWeekNumber`, `YearMonthKey`, `Hour`, `TimeOfDayOrder`): sunt etichete, nu cantități de adunat.
6. **Ascunse în report view:** `FactTrips[TripDate]`, `FactTrips[TripHour]` (filtrarea se face din dimensiuni) și `DimTime[TimeOfDayOrder]` (coloană ajutătoare).

**De făcut mai târziu:** `DimDate` acoperă doar 01.01.2026 - 31.12.2026; data de final trebuie făcută dinamică înainte de ianuarie 2027.

### Pasul 2 (în lucru): Măsuri DAX în tabelul `_Measures`

#### 2A ✅ Tabelul de măsuri și volumul (30.11.2026)
- `Home` -> `Enter data` -> tabel `_Measures`; după prima măsură, coloana `Column1` a fost ștearsă, iar Power BI îl tratează ca tabel de măsuri (iconiță de calculator, primul în panoul *Data*).
- **Decizie de business:** `FactTrips` conține **toate comenzile primite** (inclusiv refuzate / fără răspuns), nu doar cursele. De aceea măsura de bază se numește `[Total Orders]`, nu `[Total Trips]`.
- `[Total Orders]` = `COUNTROWS ( FactTrips )` · `[Finished Trips]` = `CALCULATE ( [Total Orders], FactTrips[order_status] = "finished" )`.

#### 2B ✅ Acceptare și anulări (30.11.2026)
- **Decizie de business:** rata de anulare se raportează la **comenzile acceptate**, nu la total (o comandă refuzată nu poate fi anulată).
- `[Accepted Orders]` = toate comenzile, mai puțin `driver_rejected` și `driver_did_not_respond`.
- `[Acceptance Rate %]` = `DIVIDE ( [Accepted Orders], [Total Orders] )`.
- `[Driver Cancellations]` = `driver_cancelled_after_accept` · `[Client Cancellations]` = `client_cancelled` + `client_did_not_show`.
- `[Cancellation Rate %]` = `DIVIDE ( [Driver Cancellations] + [Client Cancellations] + 0, [Accepted Orders] )`. `+ 0` doar la numărător: o lună fără anulări (ex. februarie) arată 0,0% în loc de BLANK; o lună fără activitate (ex. ianuarie) rămâne BLANK.
- Formate: numărători `#,0`, procente `0.0%`. `DIVIDE` în loc de `/` (fără erori la împărțirea la zero).
- Valori la 30.11.2026: 7.554 comenzi · 3.906 acceptate (51,7%) · 3.242 finalizate · 362 anulări șofer · 302 anulări client · 17,0% rată de anulare.
- **Limitare cunoscută:** 70 din cele 264 `client_cancelled` au fost anulate de client înainte de acceptare; statusul nu face diferența, deci intră în `[Accepted Orders]` (aproximare de ~2%).

#### 2C ✅ Bani (30.11.2026)
- **Semnificația coloanelor:** `order_price_ride_price` = prețul plătit de client; `order_price_commission` = comisionul Bolt; `order_price_net_earnings` = ce primește șoferul (≈ preț − comision + bacșiș; bacșișul e inclus); `order_price_tip` = bacșișul, separat.
- **Decizie de business:** `[Gross Revenue]` și `[Bolt Commission]` doar pe cursele `finished` (pe anulări `ride_price` conține ajustări negative, ex. −12,75 la compensațiile cerute prin tichet). `[Net Earnings]` pe **toate** comenzile, pentru că include și taxele de anulare / no-show primite (~738 lei).
- `[Gross Revenue]`, `[Bolt Commission]` = `CALCULATE ( SUM ( ... ), FactTrips[order_status] = "finished" )` · `[Commission Rate %]` = `DIVIDE ( [Bolt Commission], [Gross Revenue] )`.
- `[Net Earnings]` = `SUM ( order_price_net_earnings )` · `[Tips]` = `SUM ( order_price_tip )`.
- `[Avg Net per Finished Trip]` = `DIVIDE ( CALCULATE ( [Net Earnings], finished ), [Finished Trips] )`. Nu `AVERAGE` pe coloană: aceea ar amesteca și cele 56 de rânduri cu taxe de anulare (22,57 lei în loc de 22,71).
- Formate: `Currency` cu simbolul *lei (ro-RO)*; totaluri fără zecimale, comisionul și media pe cursă cu 2 zecimale; procent `0.0%`.
- Valori la 30.11.2026: Gross Revenue 97.288 lei · Bolt Commission 24.013,24 lei (24,7%) · Net Earnings 74.361 lei · Tips 1.317 lei · Avg Net per Finished Trip 22,71 lei.
- **Insight pentru Pasul 3:** taxe de anulare posibil nerecuperate. ~14-16 `client_cancelled` la peste 2 min de la acceptare și 4 `client_did_not_show` cu peste 5 min de așteptare la preluare, fără compensația de 12,75 lei.

#### 2D ✅ Timp și distanță (30.11.2026)
- Pe cursele finalizate: `total_trip = pickup (drum gol până la client) + ride (drum cu clientul)`, atât în km cât și în secunde (verificat pe date).
- **Decizie de business:** toate măsurile doar pe `finished`. Pe celelalte statusuri valorile nu reprezintă drum real (ex. `driver_rejected` are 8.803 km de pickup din oferte refuzate și ~661 ore de `ride_duration`; 2 `driver_cancelled_after_accept` au durate negative).
- `[Ride KM]`, `[Pickup KM]` = `CALCULATE ( SUM ( ... ), finished )` · `[Total KM]` = `[Pickup KM] + [Ride KM]` (moștenește filtrul din cele două măsuri).
- `[Ride Hours]`, `[Total Trip Hours]` = secunde adunate / 3600 · `[Avg Pickup Minutes]` = secunde de pickup / 60 / `[Finished Trips]`.
- Valori la 30.11.2026: Ride 18.754,5 km · Pickup 3.769,9 km · Total 22.524,4 km · Ride 767,6 h · Total Trip 933,2 h · pickup mediu 3,1 min.
- **Limitare cunoscută:** km și timpul până la clienții care au anulat / nu au venit nu sunt incluse (date nesigure pe acele statusuri).

#### 2E-1 ✅ Eficiență pe timpul în cursă (30.11.2026)
- **Decizie:** raportul are metrici atât pe ora *în cursă* (2E-1, din FactTrips), cât și pe ora *online* (2E-2, din `silver_state_logs`).
- `[Trip Net Earnings]` = `CALCULATE ( [Net Earnings], finished )`: câștigul doar din curse, ca numărătorul să se refere la aceleași curse ca km / orele (fără cei ~738 lei din taxe de anulare). `[Avg Net per Finished Trip]` a fost simplificată să o refolosească.
- **Convenție de nume:** *Total* = preluare + cursă (inclusiv drumul gol până la client), *Ride* = doar cu clientul în mașină.

| | Total (preluare + cursă) | Ride (doar cu clientul) |
|---|---|---|
| lei/km | `[Net per Total KM]` 3,27 | `[Net per Ride KM]` 3,93 |
| lei/oră | `[Net per Total Hour]` 78,89 | `[Net per Ride Hour]` 95,91 |
| lei/min | `[Net per Total Minute]` 1,31 | `[Net per Ride Minute]` 1,60 |

- `[Pickup KM Share %]` = `DIVIDE ( [Pickup KM], [Total KM] )` → 16,7% din km sunt goi.
- **Regulă:** un raport se calculează ca *sumă / sumă*, nu ca `AVERAGE` pe coloanele per cursă `lei_per_min_total` / `lei_per_km_total` din Silver (media rapoartelor dă 1,42 lei/min și 3,64 lei/km, umflate de cursele scurte cu tarif minim).
- **Insight pentru Pasul 3:** pe tip de cursă (minute cu clientul), incluzând pickup-ul și așteptarea medie între comenzi (~3,4 min, din state logs 25.02-04.10), cursele sub 10 min aduc ~71 lei/oră, față de ~63 lei/oră peste 30 min, și 3,88 lei/km față de ~3,1.

#### Următoarele sub-pași
- **2E-2 Eficiență pe ora online:** încărcare `silver_state_logs` ca `FactStateLogs` (chei `StateDate`, `StateHour`, relații către `DimDate` / `DimTime`); `[Online Hours]`, `[Waiting Hours]`, `[Net per Online Hour]`, `[Utilization %]`.
- **2F Time Intelligence:** `[Net Earnings WoW %]`, `[Net Earnings MoM %]`, `[Rolling 7-Day Average]`.
- **2G Organizare:** display folders, descrieri pe măsuri.

### Pasul 3: Raport & UX/UI (Storytelling Vizual)
- **Pagina 1: Executive Overview** (KPI Cards mari, evoluție săptămânală a câștigurilor, distribuție Cash vs Card).
- **Pagina 2: Eficiență & Rentabilitate Orare** (Heatmap / grafic pe ore de vârf vs intervale liniștite, randament lei/oră).
- **Pagina 3: Mobilitate & Comportament Comenzi** (curse anulate de șofer vs client, distanțe medii, pickup time).
