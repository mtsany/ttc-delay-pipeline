# Data notes: TTC subway delay data

Source: City of Toronto Open Data, package `ttc-subway-delay-data`
(https://open.toronto.ca/dataset/ttc-subway-delay-data/), refreshed monthly.

## Files on the portal

| Files | Format | Notes |
|---|---|---|
| Jan 2014–Apr 2017, May–Dec 2017 | XLSX | two partial-year files |
| 2018 … 2024 | XLSX | one file per year, frozen |
| since 2025 | CSV (also JSON/XML) | **replaced in full every month**, not appended |
| readme, code descriptions | XLSX/CSV | documentation and lookup table |

Because the since-2025 file is replaced each month, the pipeline keeps every
downloaded version and finds new rows itself (incremental loading).

## Shape (checked Nov 2026)

| File | Sheets | Rows | Columns |
|---|---|---|---|
| 2023 | 1 (named "2023") | 22,949 | 10 |
| 2024 | 1 (named "Subway") | 26,467 | 10 |
| since 2025 | n/a | 50,682 | 11 (adds `_id`) |

- Sheet names are not consistent, so the loader reads sheets by position, never by name.
- Rows grew about 15% from 2023 to 2024. Is that more incidents or a change in how delays are recorded? Question for the analysis layer.

## Columns

| Column | 2023/2024 (XLSX) | since 2025 (CSV) | Action |
|---|---|---|---|
| Date | datetime | text, `YYYY-MM-DD` | cast to date |
| Time | text `HH:MM` | text `HH:MM` | combine with Date into a timestamp |
| Day | text | text | redundant with Date, keep for checks only |
| Station | text | text | standardize names (see below) |
| Code | text | text | join to code descriptions |
| Min Delay | int | int | 0 is common; see below |
| Min Gap | int | int | |
| Bound | text | text | blank in 28% of rows (75,837 of 273,049) |
| Line | text | text | messy: `YU`, `BD`, `SHP`, plus combos like `YU/BD`, `YUS/BD` |
| Vehicle | int | int | 0 appears to mean "no vehicle / unknown" |
| _id | n/a | int | added by the portal's datastore, not stable between refreshes. **Never use as a key.** |

## To check

- [x] All files 2014–2024 have the same 10 columns and types. 2017–2021 are split into **monthly sheets** (60 sheets in total, names like `Jan18`, `March '20`), so the loader reads every sheet.
- [x] since 2025: `Min Delay == 0` in 66% of rows and `Vehicle == 0` in 40%. Treat 0-minute rows as incidents with no delay (keep them, but flag them).
- [ ] Same counts for 2014–2024.
- [x] Station: 2,245 raw spellings mapped to the 75 stations by `ttc-build-station-lookup` (rules + aliases, see `reference/stations.py`). Incidents: 93.1% at a station, 4.5% whole line, 1.4% yard/facility, 0.7% between stations, 0.3% unmatched. Merging platform spellings moves Bloor-Yonge to #2 and St George to #3 by delay minutes.
- [x] The City's code-descriptions file is double-encoded: 36 dashes appear as `â€“`. Repaired in the `delay_codes` seed (re-decoded as UTF-8).
- [x] Codes: 10,411 rows (3.8%) use 99 codes not in the TTC list (e.g. `SUL`, `MRO`, `MRTO`). Kept and flagged. One 2017 row has no code at all (labelled `NO CODE`).
- [x] since 2025: 66 exact duplicate rows (ignoring `_id`). Dedupe in staging.
- [x] Full history: 269 exact duplicate rows, removed in staging.
- [x] Line: ~120 spellings, including bus routes typed by mistake. Mapped by the `line_code` macro: 1, 2, 3, 4, MULTI, OTHER, UNKNOWN.
- [x] Key: after removing exact duplicates, rows are unique on all 10 columns, so `delay_id` = md5 of all 10.
- [x] `Day` disagrees with the actual weekday in 63 rows (data entry errors; warning-level test).
- [x] `Bound` has invalid values (`B`, `Y`, `0`, ...) in ~386 rows; set to NULL.

## Weather (Open-Meteo archive)

- One point: downtown Toronto (43.6532, -79.3832), local time zone, daily values.
- Variables: max/min temperature (°C), precipitation and rain (mm), snowfall (cm), max wind (km/h).
  Mean temperature = (max + min) / 2, computed in dbt.
- The archive runs about 5 days behind, so the latest few delay days have no weather yet (expected; the coverage test allows for it).
- Missing values come back as JSON `null` and are stored as NULL (never 0).
