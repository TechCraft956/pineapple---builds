# Off-exchange / ATS prints — sensor #16 (`ats.py`)

Wave 6 (2026-11-26).

## Why it exists

Dark-pool / ATS prints are the catalog's off-exchange gauge: how
much equity volume trades away from lit exchanges each week, by
ATS/firm. FINRA publishes it as a weekly summary — but the only
keyless path from here serves stale data (see below).

## What it does

Fetches FINRA's public Query API, keyless, no token:

```
GET https://api.finra.org/data/group/otcMarket/name/weeklySummary
    ?fields=weekStartDate,summaryTypeCode,summaryStartDate,
     totalWeeklyTradeCount,totalWeeklyShareQuantity,totalNotionalSum,
     tierIdentifier,tierDescription,lastUpdateDate
    &limit=1000&offset=0
```

The response is CSV. The collector takes the newest week present
and totals it by summary type (ATS volume stats, ATS symbol/firm,
OTC symbol): total share quantity, total trade count, total
notional.

## Run

```sh
python3 ats.py --out evidence/ats_run_20261126.json
```

## Live evidence (2026-11-26) — STALE DATA, read the warning

- **Newest week served: 2023-11-06.** 1,000 rows fetched; latest
  week totals: ATS_W_VOL_STATS 1 row, ATS_W_SMBL_FIRM 999 rows.
  The figures are real FINRA data of that vintage, never presented
  as current.

## Caveats — the dataset is frozen

- Offset paging to 500,000 rows still returns Oct 2023; a
  `dataVersion: 2` request returns the same week; the `sort`
  parameter is ignored (ASC and DESC both return 2023-11-06
  first). The `api.finra.org` weeklySummary dataset has not been
  updated since Nov 2023, as observed from here.
- POST `compareFilters` return HTTP 400 ("Field name cannot be
  null in Compare Filter") for every field/compareType combination
  tried, including the documented EQUAL example — GET +
  limit/offset is the only working access pattern from here.
- FINRA's live ATS data now sits behind the FINRA Data portal,
  whose files page returns HTTP 403 from here. There is no keyless
  live ATS feed from this host; the sensor is PARTIAL until an
  unblocked host (or a FINRA account) provides one.
