# Geo Health Locator — demo accounts

Local testing only. Create or refresh everything with:

```powershell
$env:DJANGO_DEBUG = '1'; .venv\Scripts\python.exe manage.py seed_demo
```

Add `--reset` to wipe and rebuild the demo rows. Re-running without `--reset` keeps the
reports but **restarts the live ambulances**, so there is always one on the way to watch.
The command refuses to run when `DJANGO_DEBUG` is off (set `GEOHEALTH_ALLOW_DEMO=1` to override).

**Password for every demo account:** `GeoHealthDemo#2026`
(override with the `GEOHEALTH_DEMO_PASSWORD` environment variable before seeding)

| Role | Email | Sign in at | KMDB | What to try |
|---|---|---|---|---|
| Administrator | `demo.admin@demo.geohealth.test` | `/admin/` | — | Approve the pending medic, browse all records |
| Medic, Voi (approved) | `demo.medic.voi@demo.geohealth.test` | Medical login | `DEMO-KMDB-001` | Dashboard, **Insights**, symptom report statuses, **dispatch the waiting ambulance**, mark arrivals |
| Medic, Wundanyi (approved) | `demo.medic.wundanyi@demo.geohealth.test` | Medical login | `DEMO-KMDB-002` | Same as above for a second hospital (data is hospital-scoped) |
| Medic, pending approval | `demo.medic.pending@demo.geohealth.test` | Medical login | `DEMO-KMDB-003` | Shows the "awaiting approval" path |
| Community member | `demo.member@demo.geohealth.test` | Community login | — | **My reports**, an ambulance **waiting for dispatch** and one **arriving in about a minute** |
| Community member | `demo.member2@demo.geohealth.test` | Community login | — | An ambulance **on the way (about 10 min)**, an arrived one, a cancelled one |

## Demo data

- Two demo hospitals with real Taita Taveta coordinates: *Voi Referral Hospital (Demo)* and
  *Wundanyi Health Centre (Demo)*. Your real hospital rows are never changed.
- 32 symptom reports over the last 14 days, clustered around villages, in every review status.
- 16 registered patients with vitals, lab requests, results and prescriptions.
- 5 ambulance requests, one per tracker state: waiting, on the way, nearly there, arrived, cancelled.

## Try the live ambulance flow end to end

1. Sign in as `demo.member`, open **My reports**, then **View request tracker** on the
   "Pregnant, contractions" request: it shows *Waiting for the hospital* with a radar pulse.
2. In a private window, sign in as `demo.medic.voi`, open **Ambulance requests**, set an ETA and press **Dispatch**.
3. Within 10 seconds the member's tracker goes live: the ambulance starts moving and the ETA counts down.
4. Press **Mark arrived** as the medic to see the arrival state.

## Live GPS (crew phone) and road routing

- Ambulances follow the **real road route** (OSRM). The map uses Esri's clean Light Gray / Dark Gray Canvas (CARTO's free tiles now need an API key).
- **Real crew GPS:** as the hospital medic, open **Ambulance requests → Driver mode** on the phone in the
  ambulance and press **Start sharing live location**. The requester's tracker switches from *Estimated* to
  **Live GPS** within 5 seconds. Phones need the site on **HTTPS** for location sharing (localhost works on a PC).
- **Simulate a drive without a phone:**

  ```powershell
  $env:DJANGO_DEBUG = '1'; .venv\Scripts\python.exe manage.py simulate_ambulance --demo --speed-kmh 50
  ```

  It drives the newest dispatched demo ambulance along the road, posting a GPS fix every 4 seconds.
  Add `--arrive` to mark it arrived at the end.
