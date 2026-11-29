# Demo data: synthetic medspa patients

Realistic but **fake** patients for demos, tuned to published US and Canadian medspa benchmarks. The sources and every
number used are in `reports/Medspa patient data benchmarks.md`. No real patient data was used.

- Names are random combinations.
- Phones use the reserved fictional 555-0100 to 555-0199 range.
- Emails use example.com.

| Folder | Clinic |
|---|---|
| `us/` | Scottsdale, AZ, prices in USD |
| `ca/` | Toronto, ON, prices in CAD |

Each folder has:

| File | Contents |
|---|---|
| `clients.csv`, `appointments.csv`, `sales.csv` | Zenoti export format. Import in this order (Connections → CSV) |
| `patients_overview.csv` | One row per patient with totals, for spreadsheets |

Rebuild (any seed or size):

```bash
python3 demo-data/generate_medspa_csv.py --country US --patients 1500 --seed 2026
```

Local demo clinic: **Lumen Aesthetics & Wellness**, sign in at http://localhost:3000/login as `owner@lumen.test`.
It holds the US files plus eight weeks of demo outreach history. To refresh that history:

```bash
docker compose run --rm -e APP_MODE=job -e JOB=demo -e DEMO_OWNER_EMAIL=owner@lumen.test api python -m app.entrypoint
```

Start the demo completely fresh: wipe every card, message and outcome of the clinic, then rebuild. Patients and their visit history stay.

```bash
docker compose run --rm -e APP_MODE=job -e JOB=demo -e DEMO_OWNER_EMAIL=owner@lumen.test -e DEMO_RESET=1 api python -m app.entrypoint
```
