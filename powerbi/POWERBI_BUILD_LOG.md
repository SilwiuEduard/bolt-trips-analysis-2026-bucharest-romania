# Bolt Executive Analytics 2026 - Power BI Build Log & Architecture Guide

Acest document consemnează toți pașii de arhitectură, transformare a datelor (Power Query / M), modelare dimensională (Star Schema), măsuri DAX și design UX/UI realizați în construirea raportului executiv pentru activitatea Bolt București 2026.

---

## 1. Inițializarea Proiectului & Configurare Format

- **Format ales:** `Power BI Project (*.pbip)`
- **Nume fișier:** `Bolt_Executive_Analytics_2026.pbip`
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
   - Setări confirmate în dialogul _Combine Files_: Encoding `65001: Unicode (UTF-8)`, Delimiter: `Comma`.
   - Parsare finalizată cu succes.
4. **Column Pruning (Choose Columns):**
   - Reducere de la 68 de coloane la coloanele esențiale pentru analiză (optimizare VertiPaq & memorie).
   - > **Notă flexibilitate & mentenanță:** Oricând se dorește adăugarea sau eliminarea unor coloane în viitor, se dă clic pe rotița dințată (⚙️) din dreptul pasului `Removed Other Columns` (sau dublu-clic pe pas) din panoul _Applied Steps_, iar fereastra de selecție se redeschide fără a afecta pașii următori.
   - **Coloane reținute:**
     - _Identificare & Clasificare:_ `order_reference`, `payment_method`, `order_status`, `driver_cancelled_reason`, `is_optional`, `price_review_reason`, `category_info_name`.
     - _Distanțe:_ `pickup_distance_km`, `ride_distance_km`, `total_trip_distance_km`, `predicted_ride_distance_km`, `dif_distance_vs_predicted`.
     - _Durate:_ `pickup_duration_seconds`, `ride_duration_seconds`, `total_trip_duration_seconds` (standardizat pe secunde/întregi).
     - _Financiar:_ `lei_per_km_ride`, `lei_per_km_total`, `lei_per_min_ride`, `lei_per_min_total`, `order_price_ride_price`, `order_price_net_earnings`, `order_price_commission`, `order_price_booking_fee`, `order_price_cancellation_fee`, `order_price_cash_discount`, `order_price_in_app_discount`, `order_price_tip`, `order_price_toll_fee`.
     - _Geografic:_ `pickup_address`, `destination_address`.
     - _Timestamps:_ `order_created_datetime`, `order_accepted_datetime`, `order_pickup_datetime`, `order_drop_off_datetime`, `order_finished_datetime`, `order_cancelled_datetime`, `order_no_show_datetime`, `payment_confirmed_datetime`, `ingestion_datetime`.

5. **Optimizare & Corectare Tipuri de Date (Data Types):**
   - Corectat `order_price_tip`, `order_price_booking_fee`, `order_price_cancellation_fee` din Whole Number (`123`) în **Decimal Number (`1.2`)** pentru a preveni erorile de refresh sau trunchierea zecimalelor financiare.
   - Corectat `order_no_show_datetime` din Any (`ABC 123`) în **Date/Time (`📅🕒`)** pentru consistență temporală și funcții de durată DATEDIFF.

6. **Creare Chei Dimensionale în Tabelul de Fapte:**
   - **`TripDate` (Date):**
     `DateTime.Date( if [order_finished_datetime] <> null then [order_finished_datetime] else [order_created_datetime] )`
     _Rol:_ Cheie curată de dată (fără oră) pentru relația activă (1:\*) cu `DimDate`.
   - **`TripHour` (Whole Number):**
     `Time.Hour( DateTime.Time( if [order_finished_datetime] <> null then [order_finished_datetime] else [order_created_datetime] ) )`
     _Rol:_ Cheie numerică de la 0 la 23 pentru relația cu `DimTime` (analize orare, rush hours).

### 2.3. Tabel de fapte introdus manual: `FactCampaigns` (bonusuri din campanii)

Bonusurile din campaniile Bolt (ex. X curse într-un interval → o sumă fixă) nu vin prin API-ul de comenzi (vezi L9), așa că le notez manual.

**Fișierul sursă:** `data/data_manual/bolt_campaigns.csv` (sursa de adevăr, versionată în git).

| Coloană        | Tip     | Exemplu      | Regulă                                                                 |
| -------------- | ------- | ------------ | ---------------------------------------------------------------------- |
| `CampaignDate` | Date    | `2026-11-28` | Ziua în care am câștigat bonusul; format `yyyy-MM-dd`.                 |
| `CampaignName` | Text    | (opțional)   | Numele campaniei, dacă îl știu.                                        |
| `BonusAmount`  | Decimal | `96.00`      | Suma primită în acea zi; mai multe campanii în aceeași zi = suma lor.  |
| `Notes`        | Text    | (opțional)   | Detalii.                                                               |

- **Grain:** 1 rând = 1 zi cu bonus. Zilele fără bonus nu au rând (nu 0).
- **Editare:** în Notepad / VS Code. Excel (Windows `en-US`) păstrează virgula, dar la salvare rescrie datele în formatul regional (`28-Nov-26`), pe care Power Query nu îl mai citește corect.
- **Actualizare:** adaug rândurile noi în fișier → Azure Portal → Storage account `bolttrips` → Containers → `silver` → **Upload** (bifat _Overwrite if files already exist_) → Refresh în Power BI.

**Conectare în Power BI (pașii din interfață):**

1. `Home` -> `Get Data` -> `More...` -> `Azure Blob Storage` -> `bolttrips` (cheia e deja salvată de la `FactTrips`).
2. **Navigator:** bifat containerul `silver` -> **`Transform Data`**.
3. Query-ul redenumit în **`FactCampaigns`**.
4. Pe coloana `Name`: filtru doar pe `bolt_campaigns.csv`.
5. Clic pe **`Binary`** din coloana `Content` (un singur fișier, deci fără _Combine Files_): Power Query creează pașii de import CSV și promovare header. La ⚙️ pe pasul de import: Delimiter `Comma`, Encoding `65001: Unicode (UTF-8)`.
6. Tipuri: clic dreapta pe header -> `Change Type` -> `Using Locale...` -> `CampaignDate` = **Date**, `BonusAmount` = **Decimal Number**, ambele cu locale **English (United States)** (citește `yyyy-MM-dd` și punctul zecimal); `CampaignName`, `Notes` = Text.
7. Pe coloana `CampaignDate`: filtru -> **Remove Empty** (scot rândurile goale rămase la finalul fișierului).
8. `Close & Apply`. În Model view: relația `FactCampaigns[CampaignDate]` \*:1 `DimDate[Date]`, **Single**.

**Codul M final** (echivalentul pașilor de mai sus, scris compact):

```m
let
    Source = AzureStorage.Blobs("bolttrips"),
    silver = Source{[Name = "silver"]}[Data],
    CampaignsFile = silver{[Name = "bolt_campaigns.csv"]}[Content],
    Imported = Table.PromoteHeaders(Csv.Document(CampaignsFile, [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]), [PromoteAllScalars = true]),
    #"Changed Type" = Table.TransformColumnTypes(Imported, {{"CampaignDate", type date}, {"CampaignName", type text}, {"BonusAmount", type number}, {"Notes", type text}}, "en-US"),
    #"Removed Blank Rows" = Table.SelectRows(#"Changed Type", each [CampaignDate] <> null)
in
    #"Removed Blank Rows"
```

- **Validare la încărcare:** o dată invalidă (ex. `2026-11-31`) devine _Error_ la `Changed Type`, iar filtrul de la ultimul pas oprește refresh-ul cu eroare. Greșeala se vede imediat, nu dispare în tăcere.
- Prima încărcare (03.12.2026): 45 de zile cu bonus, 05.03 - 01.12, total **6.229 lei** (+8,4% peste Net Earnings).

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
  - `TimeOfDayOrder` (Int64, ascunsă) - Ordinea cronologică a intervalelor (1..5), folosită doar pentru _Sort by Column_ pe `TimeOfDay` (altfel intervalele s-ar sorta alfabetic).
  - `IsPeakHour` (Logical) - Marcaj binar ore de vârf (`TRUE` pentru 06-10 și 15-19).

### 3.2. Dimensiunea Calendaristică Oficială: `DimDate`

- Creată ca **Blank Query** pur în cod M pe anul de analiză 2026 (`#date(2026, 1, 1)` - `#date(2026, 12, 31)`).
- **Standarde Time Intelligence respectate:**
  - Fără discontinuități / goluri de zile (365 zile consecutive).
  - Fără valori duplicate, tip strict `Date`.
  - Săptămâna începe Luni (`Day.Monday`), aliniat cu ciclurile de decontare Bolt și standardul ISO.
- **Coloane generate:**
  - `Date` (Date) - Cheie primară (1:\*) către `FactTrips[TripDate]`.
  - `Year`, `MonthNumber`, `MonthName` (română: Ianuarie..Decembrie), `MonthShort`.
  - `YearMonth` ("Mar 2026") asociat cheii `YearMonthKey` (202603).
  - `WeekNumber`, `WeekLabel` ("Săpt 09").
  - `DayOfWeekNumber` (1=Luni .. 7=Duminică), `DayOfWeekName` (Luni..Duminică), `DayOfWeekShort`.
  - `IsWeekend` (Logical: TRUE pentru Sâmbătă și Duminică).

---

## 4. Foaia de Parcurs (Next Steps / Roadmap)

### Pasul 1 ✅: Configurare Model View (Relații & Setări)

1. **Dezactivare Auto Date/Time:** `File` -> `Options and settings` -> `Options` -> _CURRENT FILE_ -> `Data Load` -> debifat _Auto date/time_.
   - Rezultat: au dispărut cele 11 tabele ascunse `LocalDateTable_*` + `DateTableTemplate_*` (câte una pe fiecare coloană de dată) și relațiile lor automate. În `model.tmdl`: `__PBI_TimeIntelligenceEnabled = 0`.
2. **Relații Star Schema** (Model view, drag & drop din tabelul de fapte peste dimensiune):
   - `FactTrips[TripDate]` `*` ---> `1` `DimDate[Date]` (Many to one, Single, Active).
   - `FactTrips[TripHour]` `*` ---> `1` `DimTime[Hour]` (Many to one, Single, Active).
   - În `relationships.tmdl` apar doar `fromColumn` / `toColumn`: \*:1 și Single sunt valorile implicite, TMDL nu le mai scrie.
3. **Marcare Date Table:** panoul _Data_ -> clic dreapta pe `DimDate` -> `Mark as date table` -> coloana `Date` (validare: unică, fără goluri, tip Date). În TMDL: `dataCategory: Time` pe tabel și `isKey` pe `Date`.
4. **Sort by Column** (`Column tools` -> `Sort by column`):
   - `DimDate[MonthName]`, `DimDate[MonthShort]` -> `MonthNumber`.
   - `DimDate[YearMonth]` -> `YearMonthKey`.
   - `DimDate[DayOfWeekName]`, `DimDate[DayOfWeekShort]` -> `DayOfWeekNumber`.
   - `DimTime[HourLabel]` -> `Hour`.
   - `DimTime[TimeOfDay]` -> `TimeOfDayOrder` (coloană nouă adăugată în Power Query; eticheta 10-15 corectată în `Prânz & Zi (10-15)`).
5. **Summarization = Don't summarize** pe coloanele numerice din dimensiuni (`Year`, `MonthNumber`, `WeekNumber`, `DayOfWeekNumber`, `YearMonthKey`, `Hour`, `TimeOfDayOrder`): sunt etichete, nu cantități de adunat.
6. **Ascunse în report view:** `FactTrips[TripDate]`, `FactTrips[TripHour]` (filtrarea se face din dimensiuni) și `DimTime[TimeOfDayOrder]` (coloană ajutătoare).

**De făcut mai târziu:** `DimDate` acoperă doar 01.01.2026 - 31.12.2026; data de final trebuie făcută dinamică înainte de ianuarie 2027.

### Pasul 2 ✅: Măsuri DAX în tabelul `_Measures`

#### 2A ✅ Tabelul de măsuri și volumul

- `Home` -> `Enter data` -> tabel `_Measures`; după prima măsură, coloana `Column1` a fost ștearsă, iar Power BI îl tratează ca tabel de măsuri (iconiță de calculator, primul în panoul _Data_).
- **Decizie de business:** `FactTrips` conține **toate comenzile primite** (inclusiv refuzate / fără răspuns), nu doar cursele. De aceea măsura de bază se numește `[Total Orders]`, nu `[Total Trips]`.
- `[Total Orders]` = `COUNTROWS ( FactTrips )` · `[Finished Trips]` = `CALCULATE ( [Total Orders], FactTrips[order_status] = "finished" )`.

#### 2B ✅ Acceptare și anulări

- **Decizie de business:** rata de anulare se raportează la **comenzile acceptate**, nu la total (o comandă refuzată nu poate fi anulată).
- `[Accepted Orders]` = toate comenzile, mai puțin `driver_rejected` și `driver_did_not_respond`.
- `[Acceptance Rate %]` = `DIVIDE ( [Accepted Orders], [Total Orders] )`.
- `[Driver Cancellations]` = `driver_cancelled_after_accept` · `[Client Cancellations]` = `client_cancelled` + `client_did_not_show`.
- `[Cancellation Rate %]` = `DIVIDE ( [Driver Cancellations] + [Client Cancellations] + 0, [Accepted Orders] )`. `+ 0` doar la numărător: o lună fără anulări (ex. februarie) arată 0,0% în loc de BLANK; o lună fără activitate (ex. ianuarie) rămâne BLANK.
- Formate: numărători `#,0`, procente `0.0%`. `DIVIDE` în loc de `/` (fără erori la împărțirea la zero).
- Valori la 30.11.2026: 7.554 comenzi · 3.906 acceptate (51,7%) · 3.242 finalizate · 362 anulări șofer · 302 anulări client · 17,0% rată de anulare.
- **Limitare cunoscută:** 70 din cele 264 `client_cancelled` au fost anulate de client înainte de acceptare; statusul nu face diferența, deci intră în `[Accepted Orders]` (aproximare de ~2%).

#### 2C ✅ Bani

- **Semnificația coloanelor:** `order_price_ride_price` = prețul plătit de client; `order_price_commission` = comisionul Bolt; `order_price_net_earnings` = ce primește șoferul (≈ preț − comision + bacșiș; bacșișul e inclus); `order_price_tip` = bacșișul, separat.
- **Decizie de business:** `[Gross Revenue]` și `[Bolt Commission]` doar pe cursele `finished` (pe anulări `ride_price` conține ajustări negative, ex. −12,75 la compensațiile cerute prin tichet). `[Net Earnings]` pe **toate** comenzile, pentru că include și taxele de anulare / no-show primite (~738 lei).
- `[Gross Revenue]`, `[Bolt Commission]` = `CALCULATE ( SUM ( ... ), FactTrips[order_status] = "finished" )` · `[Commission Rate %]` = `DIVIDE ( [Bolt Commission], [Gross Revenue] )`.
- `[Net Earnings]` = `SUM ( order_price_net_earnings )` · `[Tips]` = `SUM ( order_price_tip )`.
- `[Avg Net per Finished Trip]` = `DIVIDE ( CALCULATE ( [Net Earnings], finished ), [Finished Trips] )`. Nu `AVERAGE` pe coloană: aceea ar amesteca și cele 56 de rânduri cu taxe de anulare (22,57 lei în loc de 22,71).
- Formate: `Currency` cu simbolul _lei (ro-RO)_; totaluri fără zecimale, comisionul și media pe cursă cu 2 zecimale; procent `0.0%`.
- Valori la 30.11.2026: Gross Revenue 97.288 lei · Bolt Commission 24.013,24 lei (24,7%) · Net Earnings 74.361 lei · Tips 1.317 lei · Avg Net per Finished Trip 22,71 lei.
- **Insight pentru Pasul 3:** taxe de anulare posibil nerecuperate. ~14-16 `client_cancelled` la peste 2 min de la acceptare și 4 `client_did_not_show` cu peste 5 min de așteptare la preluare, fără compensația de 12,75 lei.

#### 2D ✅ Timp și distanță

- Pe cursele finalizate: `total_trip = pickup (drum gol până la client) + ride (drum cu clientul)`, atât în km cât și în secunde (verificat pe date).
- **Decizie de business:** toate măsurile doar pe `finished`. Pe celelalte statusuri valorile nu reprezintă drum real (ex. `driver_rejected` are 8.803 km de pickup din oferte refuzate și ~661 ore de `ride_duration`; 2 `driver_cancelled_after_accept` au durate negative).
- `[Ride KM]`, `[Pickup KM]` = `CALCULATE ( SUM ( ... ), finished )` · `[Total KM]` = `[Pickup KM] + [Ride KM]` (moștenește filtrul din cele două măsuri).
- `[Ride Hours]`, `[Total Trip Hours]` = secunde adunate / 3600 · `[Avg Pickup Minutes]` = secunde de pickup / 60 / `[Finished Trips]`.
- Valori la 30.11.2026: Ride 18.754,5 km · Pickup 3.769,9 km · Total 22.524,4 km · Ride 767,6 h · Total Trip 933,2 h · pickup mediu 3,1 min.
- **Limitare cunoscută:** km și timpul până la clienții care au anulat / nu au venit nu sunt incluse (date nesigure pe acele statusuri).

#### 2E-1 ✅ Eficiență pe timpul în cursă

- **Decizie:** raportul are metrici atât pe ora _în cursă_ (2E-1, din FactTrips), cât și pe ora _online_ (2E-2, din `silver_state_logs`).
- `[Trip Net Earnings]` = `CALCULATE ( [Net Earnings], finished )`: câștigul doar din curse, ca numărătorul să se refere la aceleași curse ca km / orele (fără cei ~738 lei din taxe de anulare). `[Avg Net per Finished Trip]` a fost simplificată să o refolosească.
- **Convenție de nume:** _Total_ = preluare + cursă (inclusiv drumul gol până la client), _Ride_ = doar cu clientul în mașină.

|         | Total (preluare + cursă)      | Ride (doar cu clientul)      |
| ------- | ----------------------------- | ---------------------------- |
| lei/km  | `[Net per Total KM]` 3,27     | `[Net per Ride KM]` 3,93     |
| lei/oră | `[Net per Total Hour]` 78,89  | `[Net per Ride Hour]` 95,91  |
| lei/min | `[Net per Total Minute]` 1,31 | `[Net per Ride Minute]` 1,60 |

- `[Pickup KM Share %]` = `DIVIDE ( [Pickup KM], [Total KM] )` → 16,7% din km sunt goi.
- **Regulă:** un raport se calculează ca _sumă / sumă_, nu ca `AVERAGE` pe coloanele per cursă `lei_per_min_total` / `lei_per_km_total` din Silver (media rapoartelor dă 1,42 lei/min și 3,64 lei/km, umflate de cursele scurte cu tarif minim).
- **Insight pentru Pasul 3:** pe tip de cursă (minute cu clientul), incluzând pickup-ul și așteptarea medie între comenzi (~3,4 min, din state logs 25.02-04.10), cursele sub 10 min aduc ~71 lei/oră, față de ~63 lei/oră peste 30 min, și 3,88 lei/km față de ~3,1.

#### 2E-2 ✅ Eficiență pe ora online

- **2E-2a `FactStateLogs`:** citit din containerul `silver` (`AzureStorage.Blobs("bolttrips")`), toate fișierele cu prefixul `silver_state_logs_` combinate (`Table.Combine`), 6 coloane păstrate (`state`, `created_datetime`, `secunde_in_stare`, `active_order_order_reference`, `lat`, `lng`), tipuri setate cu cultura `en-US` (punct zecimal la coordonate). `lat` / `lng` au Data category Latitude / Longitude și Don't summarize.
- **2E-2b chei și relații:** `StateDate = DateTime.Date([created_datetime])`, `StateHour = Time.Hour([created_datetime])` (ascunse) → `FactStateLogs[StateDate]` *:1 `DimDate[Date]`, `FactStateLogs[StateHour]` *:1 `DimTime[Hour]`, Single. Cele două tabele de fapte se filtrează împreună doar prin dimensiunile comune (conformed dimensions).
- **2E-2c măsuri:** `[Waiting Hours]` (`waiting_orders`), `[Order Hours]` (`has_order`), `[Busy Hours]`, `[Online Hours] = [Waiting Hours] + [Order Hours] + [Busy Hours]`, `[Utilization %] = DIVIDE ( [Order Hours], [Online Hours] )`, `[Net per Online Hour]`, `[Net per Online Minute]` (numărător: `[Net Earnings]`, tot câștigul, inclusiv taxele de anulare).
- **Ce e `busy`** (dedus din date, 28.11 și tot istoricul): pauză, șoferul e conectat dar nu primește comenzi noi. 383 din 851 încep la ≤ 2 s după finalul unei curse (pauza cerută din timpul cursei), 234 sunt urmate direct de `inactive` (ultima cursă, apoi offline), în timpul lor mașina stă de obicei pe loc.
- **Decizie:** `busy` rămâne în orele online, dar doar pauzele sub o oră (`VAR MaxPauseSeconds = 3600`). Prag ales la ruptura naturală din date: nicio pauză între 56 min și 7,75 h; singurul caz peste o oră (18.10, 04:37, 465 min) e aplicația uitată pe pauză. Pragul stă doar în `[Busy Hours]`, ca să nu taie cursele lungi din `has_order`.
- Valori la 03.12.2026 (date până la 29.11): Waiting 185,9 h · Order 968,0 h · Busy 22,9 h · Online 1.176,8 h · Utilization 82,3% · 63,19 lei/oră online · 1,05 lei/minut online. Verificate pe luni într-un tabel de control (DimDate filtrează corect ambele tabele de fapte).
- **Insight pentru Pasul 3:** lei/oră online a crescut de la 45,63 (februarie) și 50,46 (martie) la 73,16 (octombrie) și 71,69 (noiembrie), cu Utilization stabil între 80% și 86%. Creșterea nu vine din mai puțin timp mort, ci din câștig mai mare pe ora de lucru.

#### 2F ✅ Time Intelligence

- **2F-1:** coloana `DimDate[WeekStart] = Date.StartOfWeek([Date], Day.Monday)` (tip Date). DAX nu are unitatea `WEEK`; data de luni identifică unic săptămâna și se sortează corect și peste schimbarea de an. Săptămâna începe luni, ca extracția din Bolt.
- **Comparații doar pe măsurile care spun povestea:** `[Net Earnings]` (banii) și `[Net per Online Hour]` (eficiența). Net = Ore online × Lei/oră, deci orice variație se explică prin volum sau prin eficiență (ex. iulie: -34% câștig, dar doar -3,2% eficiență = am lucrat mai puțin, nu mai prost).
- **2F-2 MoM:** `[... PM] = CALCULATE ( [...], DATEADD ( DimDate[Date], -1, MONTH ) )`, `[... MoM %] = DIVIDE ( curent - anterior, anterior )`.
- **2F-3 WoW:** `[... PW]` cu `DATEADD ( DimDate[Date], -7, DAY )`, `[... WoW %]`.
- **Protecție BLANK:** PM / PW și MoM % / WoW % întorc BLANK când perioada curentă nu are date (`IF ( ISBLANK ( ... ), BLANK (), ... )`). Fără ea, decembrie apărea cu -100% și săptămânile fără activitate (17.08) sau de după ultima extracție (30.11) rămâneau în tabele doar prin valoarea anterioară.
- **2F-4 `[Net Earnings 7D Avg]`:** `DATESINPERIOD ( DimDate[Date], ziua, -7, DAY )` împărțit la **7 zile calendaristice** (decizie: zilele libere contează ca 0, ca media să arate cât produc în realitate pe zi). Afișat doar când fereastra e complet în perioada cu curse (`REMOVEFILTERS ()` pe `FactTrips[TripDate]` pentru prima / ultima zi), deci primul rând e 03.03, ultimul 29.11.
- Valori verificate în tabele de control pe luni, săptămâni și zile (ex. martie +695,8% MoM pe Net, umflat de februarie cu doar 5 zile de lucru; 12.10 cea mai bună săptămână, 85,61 lei/oră online; 20.11 cea mai mare medie pe 7 zile, 418,42 lei/zi).
- **Capcane întâlnite:** rândul Total la MoM / WoW compară perioada cu ea însăși (0%) și nu are sens; un click pe un rând dintr-un tabel filtrează celelalte vizuale de pe pagină (cross-filtering).

#### 2E-3 ✅ Bonusuri din campanii (`FactCampaigns`, vezi 2.3)

- Relație `FactCampaigns[CampaignDate]` \*:1 `DimDate[Date]`, **Single** (pe _Both_, orice coloană din FactCampaigns ar fi filtrat cursele doar la zilele cu bonus).
- `[Campaign Bonus]` = `SUM ( FactCampaigns[BonusAmount] )` · `[Total Earnings]` = `[Net Earnings] + [Campaign Bonus]` (câștigul real) · `[Bonus Share %]` (cu `+0`, ca lunile fără bonus să arate 0%) · `[Total per Online Hour]`.
- Bonusul se împarte doar la orele **online**, nu la km / orele în cursă: e plătit pentru activitate, nu pe cursă.
- Comparații în timp și pe câștigul real: `[Total Earnings PM]`, `[Total Earnings MoM %]`, `[Total Earnings PW]`, `[Total Earnings WoW %]`, `[Total Earnings 7D Avg]` (fereastra tot după zilele cu curse, vezi L10).
- Valori la 03.12.2026 (feb - nov): Net 74.361 lei + Bonus 6.229 lei = **Total 80.590 lei**, Bonus Share 7,7%, **68,48 lei/oră online** real (față de 63,19 fără bonus). Reconciliat cu fleet.bolt.eu: diferență +102 lei (0,13%), vezi L11.
- **Insight pentru Pasul 3:** martie are 21,1% din venit din bonusuri (bonusuri de bun venit). Fără bonus, eficiența crește de la 50,46 la 71,69 lei/oră online (martie → noiembrie, +42%); cu bonus, de la 63,96 la 78,95 (+23%). Progresul ca șofer se vede pe Net; venitul real pe Total.

#### 2G ✅ Organizare

- **Display folders** (54 de măsuri, în ordinea poveștii, nu alfabetic): `01 Volume & Acceptance`, `02 Revenue`, `03 Campaigns`, `04 Distance & Time`, `05 Trip Efficiency`, `06 Online Time`, `07 Time Intelligence\Net Earnings`, `\Net per Online Hour`, `\Total Earnings`. O măsură stă în folderul după **ce calculează**, nu după tabelul din care vin datele (ex. `[Total per Online Hour]` e în `06 Online Time`, lângă `[Net per Online Hour]`).
- **Descrieri** în engleză pe toate măsurile (tooltip în Data pane): ce măsoară, pe ce date / cu ce filtru, unitatea. În TMDL o descriere e linia `///` de deasupra măsurii; fișierele TMDL se editează doar cu Power BI închis.
- **Coloane ascunse** în tabelele de fapte: tot ce e acoperit de o măsură (km, secunde, prețuri, `lei_per_*`, `BonusAmount`) sau de o dimensiune (timestamp-urile, cheile de dată / oră), plus coloanele de sortare din `DimDate`. Rămân vizibile doar coloanele după care se filtrează sau se grupează (ex. `order_status`, `payment_method`, `state`, `lat` / `lng`).
- **Discourage implicit measures = On:** o coloană numerică trasă într-un vizual nu mai poate fi sumată automat (apare doar ca listă de valori), deci orice cifră din raport vine dintr-o măsură explicită, cu format și descriere.
- **Calculation Groups:** discutate și amânate. Cele 14 măsuri explicite de comparație rămân (nume clare, folosibile direct în carduri KPI, deja verificate); un calculation group ar cere elementul din grup în fiecare vizual și format dinamic pentru procente.
- **Măsuri noi pentru estimarea Bolt:** `[Predicted KM]` (km estimați la comandă, `finished`) și `[KM vs Predicted %]` (km reali **doar pe cursele care au estimare**, prin `NOT ISBLANK ( FactTrips[predicted_ride_distance_km] )`, față de km estimați). Pe aprilie - noiembrie: **-0,3%**. Fără filtrul de pereche ar fi ieșit +24,3% (km reali din feb - apr fără estimare).
- **Insight pentru Pasul 3:** rutele reale trec de la +1,2% peste estimare (aprilie) la -1,5% sub estimare (noiembrie).

#### Următoarele sub-pași

- **Pasul 2 complet.** Urmează Pasul 3 (paginile raportului).

### Pasul 3: Raport & UX/UI (Storytelling Vizual)

- **Pagina 1: Executive Overview** (KPI Cards mari, evoluție săptămânală a câștigurilor, distribuție Cash vs Card).
- **Pagina 2: Eficiență & Rentabilitate Orare** (Heatmap / grafic pe ore de vârf vs intervale liniștite, randament lei/oră).
- **Pagina 3: Mobilitate & Comportament Comenzi** (curse anulate de șofer vs client, distanțe medii, pickup time).

---

## 5. Limitări cunoscute (date & model)

Aproximări și puncte slabe asumate conștient. Fiecare are impactul estimat și, unde există, soluția posibilă.

| #   | Limitare                                                                                                                                                                                                                      | Unde                                               | Impact                                                                             | Soluție posibilă                                                           |
| --- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------- | ---------------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| L1  | `DimDate` acoperă doar 01.01.2026 - 31.12.2026.                                                                                                                                                                               | `DimDate`                                          | Comenzile din 2027 nu vor avea dată în calendar.                                   | Data de final dinamică în codul M (ex. sfârșitul anului curent).           |
| L2  | 70 din cele 264 `client_cancelled` au fost anulate de client **înainte** de acceptare; statusul nu face diferența.                                                                                                            | `[Accepted Orders]`, `[Cancellation Rate %]`       | ~2% din comenzile acceptate sunt de fapt neacceptate.                              | Definire pe `order_accepted_datetime <> BLANK` în loc de status.           |
| L3  | Distanța și timpul până la clienții care au anulat / nu au venit nu sunt incluse.                                                                                                                                             | `[Pickup KM]`, `[Total KM]`, orele de cursă        | Km goi și timp ușor subestimate.                                                   | Doar dacă Bolt trimite valori sigure pe acele statusuri.                   |
| L4  | Pe statusurile ne-finalizate, coloanele de distanță / durată nu reprezintă drum real (ex. km din oferte refuzate, durate negative la 2 `driver_cancelled_after_accept`).                                                      | `FactTrips`                                        | Motivul pentru care măsurile de timp / distanță sunt filtrate pe `finished`.       | Nicio acțiune; filtrul `finished` rămâne.                                  |
| L5  | O stare din `silver_state_logs` e atribuită **integral** orei și zilei în care a început (ex. o stare de la 22:50 care durează 40 min intră toată la ora 22; una care trece de miezul nopții intră toată în ziua de început). | `FactStateLogs[StateDate]`, `[StateHour]`          | Analizele pe ore / zile ale timpului online sunt aproximative la granițele de oră. | Împărțirea fiecărei stări pe intervale orare în Power Query sau în Silver. |
| L6  | Ultima stare a fiecărui șofer nu are durată (`secunde_in_stare` = `LEAD(created) - created` e gol).                                                                                                                           | `FactStateLogs`                                    | Ultima sesiune din export nu e numărată.                                           | Neglijabil (un singur rând).                                               |
| L7  | Așteptarea medie între comenzi (~3,4 min) e o medie pe toate cursele, nu pe tipul de cursă.                                                                                                                                   | Insight-ul din 2E-1 (lei/oră real pe tip de cursă) | Cursele lungi care te lasă departe pot avea o așteptare mai mare decât media.      | Legarea fiecărei curse de starea `waiting_orders` care urmează după ea.    |
| L8  | Pauzele `busy` de o oră sau mai mult sunt considerate aplicație uitată pe pauză și sunt excluse din orele online (un singur caz: 18.10, 7,75 h).                                                                               | `[Busy Hours]`, `[Online Hours]`                   | Fără prag, octombrie ar avea 7,75 h online în plus și lei/oră online mai mic.      | Ajustarea pragului din `VAR MaxPauseSeconds` dacă apar pauze reale mai lungi. |
| L9  | **Campaniile / bonusurile Bolt** (ex. X curse într-un interval de timp → o sumă fixă) nu apar în API-ul de comenzi; câștigul net conține doar banii pe cursă, taxele de anulare și bacșișul.                              | `[Net Earnings]` și toate măsurile lei/km, lei/oră | Câștigul real și lei/oră sunt **subestimate** în săptămânile cu campanii.          | **Rezolvat parțial:** bonusurile sunt notate manual în `FactCampaigns` (secțiunea 2.3); rămâne riscul de eroare umană la introducere. |
| L10 | Sursele au date până la zile diferite: cursele vin săptămânal (luni, pentru săptămâna trecută), bonusurile sunt notate manual până azi.                                                                                    | `[Total Earnings]`, `[Bonus Share %]`              | Perioada cea mai recentă e incompletă (ex. decembrie: 78 lei bonus, 0 curse, Bonus Share 100%). | Compararea doar a perioadelor încheiate; o dată „date complete până la” afișată în raport. |
| L11 | Reconciliere cu fleet.bolt.eu (venit total pe luni, feb - nov): raportul are **80.512 lei**, Bolt **80.614 lei**, diferență **+102 lei (0,13%)**; pe lună între -6 și +48 lei.                                          | `[Total Earnings]`                                 | Neglijabil. Cauze probabile: ajustări / decontări care nu apar în API-ul de comenzi, atribuirea la lună (ora finalizării vs data plății). | Acceptat. Diferențele lunare se pot reverifica la fiecare lună încheiată. |
| L12 | Estimarea de distanță de la Bolt (`predicted_ride_distance_km`) există doar de pe **08.04.2026, 19:27**; lipsește pe 583 din 3.242 de curse finalizate (toate din feb - mar, 99 din aprilie).                       | `[Predicted KM]`, `[KM vs Predicted %]`            | Comparația real vs estimat acoperă doar aprilie - noiembrie; totalul nu e pe tot anul. | Afișare „din 08.04.2026” lângă cifră în raport.                              |
