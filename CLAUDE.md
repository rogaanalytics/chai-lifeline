# CLAUDE.md

This repo holds the data-quality checks for a **pre-migration** project. A SQL Server database
(`Admire`) is being migrated into **Salesforce**. The source data is messy, so the work here is to:

1. Write SQL queries that profile the data and find problems (duplicates, nulls, bad formats,
   orphaned records, inconsistent values, and so on).
2. Write pandas code that cleans and reshapes the data so it is ready to load into Salesforce.

Claude's job is to **write** the SQL and pandas code. The user runs it and looks at the results.

---

## ⚠️ DATA PRIVACY RULE: READ THIS FIRST

**The data contains personal information (PII). Claude must never see it.**

- **Never run** any query, notebook, script or command that connects to the database or loads data.
  The user runs all code.
- **Never look at query or cell outputs**: no notebook outputs, DataFrame previews, row samples,
  exported files or printed values.
- **Never ask** the user to paste results, sample rows or screenshots of data. If information about
  the data is needed, ask for **schema-level facts only** (column names, data types, row counts,
  counts of nulls or duplicates), and only if the user chooses to share them.
- **Never get around the safeguards** below, for example by using a different tool, a script,
  `cat`/`type` on a notebook, `nbconvert`, or a subagent. If something is blocked, stop and tell the user.
- This rule limits what Claude **runs and sees**. It does **not** limit what code Claude writes.
  Write whatever the task needs, including code that shows rows (`SELECT *`, `df.head()`,
  exports to files). Just never run it or read what it outputs.
- Do not read `.env` or any credential file. Never hard-code server names, usernames or passwords.

### Safeguards already in place
- [.claude/settings.json](.claude/settings.json): blocks reading `.env`, data files (`*.csv`, `*.xlsx`,
  `*.parquet`, `*.pkl`, ...), database clients (`sqlcmd`, `psql`, ...), Python commands that use
  `sqlalchemy`/`pyodbc`/`read_sql`, Jupyter execution, and any Bash command that touches `*.ipynb`.
  The sandbox also blocks the database server's network address and DB credential env vars.
- [.claude/hooks/block-notebook-outputs.py](.claude/hooks/block-notebook-outputs.py): a PreToolUse hook
  that only lets Claude Read/Edit/Grep a notebook when it has **no cell outputs**. If a notebook is
  blocked, ask the user to clear its outputs (`nbstripout <file>.ipynb`, or *Restart & Clear Output*
  in Jupyter) and then try again.
- [.gitattributes](.gitattributes): `nbstripout` filter, so outputs are stripped before they are committed.
- [.gitignore](.gitignore): keeps data files, `data/` and `.env` out of git.

---

## Repo layout

| File | Purpose |
|---|---|
| `table_scope_v2.ipynb` | Sizing: how many rows of each table are in scope for the migration. |
| `account_cleanup.ipynb` | Decides which accounts are "active" and exports the clean / flagged account lists. |
| `pre_mirgration_queries.ipynb` | Data-quality checks on individuals vs accounts (names) and on phones/emails (`tTEL`). (The filename typo is intentional; keep it.) |
| `Telephone_cleanup.ipynb` | Cleans `tTEL` (phones and emails) for accounts with a non-deleted pledge or payment since 2022-01-01. |
| `Address_cleanup.ipynb` | Cleans `tADR` for the same active accounts as `Telephone_cleanup`. US and non-US addresses are cleaned with different rules. |
| `associations_occasions_cleanup.ipynb` | Full review of associations (tags), association groups, occasions and their links. |
| `occasions.ipynb` | Setup only, no checks yet. Occasion work currently lives in `associations_occasions_cleanup.ipynb`. |
| `db.py` | Shared connection helpers for Admire and SalesforceStaging, imported by every notebook. |
| `requirements.txt` | `pandas`, `sqlalchemy`, `pyodbc`, `python-dotenv`, `nbstripout`, `phonenumbers` |
| `.env` | DB connection settings (`SERVER`, `SQL_USER`, `SQL_PASSWORD`). **Off limits.** |

Notebooks that have outputs can't be read by Claude. See **Progress so far** below for what each one does.

## Connection and query pattern

There are two databases, on the same server, with the same login and driver:

| Database | Role | Access |
|---|---|---|
| `Admire` | Legacy source system | **Read-only** |
| `SalesforceStaging` | Staging area for cleaned data before it goes to Salesforce | Read **and write** |

All the connection code is in [db.py](db.py), which reads `SERVER`, `SQL_USER` and `SQL_PASSWORD` from
`.env`. Every notebook starts with one import cell. Reuse it; don't write a new connection:

```python
import pandas as pd
from db import run, run_admire, run_staging, write_staging, exec_staging, results
```

| Helper | What it does |
|---|---|
| `run_admire(name, sql)` | Runs a SELECT on Admire and stores it in `results[name]`. Refuses any SQL containing write keywords. |
| `run_staging(name, sql)` | Runs a SELECT on SalesforceStaging and stores it in `results[name]`. |
| `write_staging(df, table, if_exists="fail")` | Loads a DataFrame into a SalesforceStaging table (`"fail"`, `"replace"` or `"append"`). |
| `exec_staging(sql)` | Runs a non-SELECT statement (CREATE/UPDATE/DELETE...) on SalesforceStaging. |
| `admire_engine`, `staging_engine` | The raw SQLAlchemy engines, if needed. |
| `run` | Old alias for `run_admire`, kept so older cells still work. Use `run_admire` in new code. |

New checks should be written as `run_admire("descriptive_name", """ ...SQL... """)` (or `run_staging`)
so that every result ends up in `results` under a clear name. Both functions share one `results` dict,
so give staging results distinct names (e.g. a `stg_` prefix).

## Writing SQL

- The dialect is **T-SQL (Microsoft SQL Server)**. Use `TOP`, `ISNULL`/`COALESCE`, `TRY_CONVERT`,
  `LEN`, `LTRIM(RTRIM())`, `STRING_AGG`, CTEs, window functions, `[bracketed]` identifiers.
- Queries against **Admire** are **read-only**: only `SELECT`. Never write `INSERT`/`UPDATE`/`DELETE`/
  `DROP`/`ALTER`/`TRUNCATE` against the source database. Cleaning happens in pandas, and cleaned data
  is written to **SalesforceStaging** (via `write_staging` / `exec_staging`), never back to Admire.
- Common checks:
  - row counts, null/blank counts per column (`SUM(CASE WHEN col IS NULL OR LTRIM(RTRIM(col)) = '' THEN 1 ELSE 0 END)`)
  - duplicate checks (`GROUP BY ... HAVING COUNT(*) > 1`)
  - orphan checks (child rows whose foreign key has no parent, via `LEFT JOIN ... WHERE parent.id IS NULL`)
  - format checks (emails, phones, postal codes, dates out of range) using `LIKE` / `TRY_CONVERT`
  - distinct-value counts to find inconsistent picklist values
- Use `INFORMATION_SCHEMA.COLUMNS` / `INFORMATION_SCHEMA.TABLES` / `sys.*` for schema discovery.
  The metadata is fine for the user to share; the data is not.

## Admire schema cheat sheet

Tables are named `t` + a 3-letter code, and every column starts with that code (`tACT.ACT_ID`,
`tPLG.PLG_ACT_ID`). Most tables have a `XXX_Deleted` bit (NULL = not deleted) and `XXX_DateEntered` /
`XXX_LastUpdate` dates.

| Table | What it holds | Key links |
|---|---|---|
| `tACT` | Accounts (households / companies): `ACT_LastName`, `ACT_HisName`, `ACT_HerName`, `ACT_CompanyName`, ... | `ACT_MergedTo` = merged into another account (likely duplicate) |
| `tIND` | Individuals (people) | `IND_DefaultACT` → `tACT.ACT_ID` |
| `tTEL` | Phones **and** emails in one table; `TEL_Type` says which (inconsistently) | `TEL_ACT_ID` → account |
| `tADR` | Addresses | `ADR_ACT_ID` → account; `tACT.ACT_DefaultADR` = default address |
| `tPLG` | Pledges | `PLG_ACT_ID`, `PLG_OCC_ID` → occasion |
| `tPMT` | Payments | `PMT_ACT_ID` |
| `tAPP` | Applies payments to pledges | `APP_PLG_ID`, `APP_PMT_ID` |
| `tOCC` / `tOCG` | Occasions (events / campaigns) and occasion groups | `OCC_OCG_ID` |
| `tASC` / `tASG` | Associations (tags) and association groups | `ASC_ASG_ID` |
| `tACA` | Association assignments (very large) | `ACA_ACT_ID`, `ACA_ASC_ID`; polymorphic `ACA_RelatedTo` + `ACA_RelatedID` (blank = on the account itself, else `PLG`/`PMT`/`OCC`/...) |
| `tASO` | Links occasions to associations or groups | `ASO_OCC_ID`; `ASO_RelatedTo` (`ASC`/`ASG`, labels are inconsistent) + `ASO_RelatedID` |

---

## Progress so far

_Last updated 2026-12-27. Update this section when you finish a piece of work, so the next person's
Claude can pick up where you left off._

**Overall status:** still profiling and scoping Admire. The connection helpers for SalesforceStaging
are ready (`db.py`), but **nothing has been written to SalesforceStaging yet**. Outputs so far are
CSV/Excel files under `initial_cleaning_outputs/` and `data/exports/` (git-ignored, and Claude must
not read them).

### `table_scope_v2.ipynb`: scope and sizing
- Shared settings: `CUTOFF = "2022-01-01"` (pledges on or after this migrate in full; older ones are
  summarized only) and `ANON_LIKE = "%anonymous%"`.
- `SCOPE_CTE` = in-scope accounts: not deleted and not anonymous (anonymous = any of the name/business
  columns, concatenated, match `ANON_LIKE`). `PLG_IN_CTE` = migrating pledges (in-scope account, not
  deleted, `PLG_Date >= CUTOFF`). Most queries build on these two.
- Done: what "anonymous" names look like, `TEL_Type` values, baseline row counts per table, in-scope
  account totals (and how many have `ACT_MergedTo`), accounts per year, in-scope TEL/ADR counts,
  pledges per year, migrating pledges / APP rows / payments, payments with no APP link, accounts with
  only pre-cutoff pledges, ACA rows per association and per group, ACA size buckets, and number of
  emails / phones / addresses per account (to decide how many Salesforce fields are needed).
- Open: tighten `ANON_LIKE` after review; email vs phone is split by `TEL_Type LIKE '%mail%'`, which
  is rough (see the better classification in `pre_mirgration_queries.ipynb`); deduplication not done.

### `account_cleanup.ipynb`: which accounts migrate
- An account is **active** if any of these is true since `CUTOFF = 2022-01-01`: created, updated,
  pledged (`tPLG`), paid (`tPMT`), or tagged with a recent Team Lifeline / Bike4Chai event association
  (the ASC IDs are hard-coded in the notebook as `TEAM_LIFELINE_ASC` / `BIKE4CHAI_ASC`).
- Deleted accounts are dropped. Active accounts that are **anonymous** (a name column contains
  "anonymous") or **not identifiable** (all name columns and the default address blank) go to a
  separate flagged list instead of the clean list.
- Exports to `initial_cleaning_outputs/`: `active_accounts.csv`, `active_act_id.csv`,
  `flagged_act.csv`, `accounts_plg_or_pmt_recent.csv` (accounts with a recent pledge or payment) and
  `phones_plg_or_pmt_recent.csv` (their `tTEL` rows).
- In progress: the last cells look at associations added in `tACA` since the cutoff, and whether
  counting them would make more accounts active. `tASC` / `ASC_Code` are marked as guesses there.
  The association code column in `recent_aca` is called `ASC_Code` (same as in `tASC`).

### `pre_mirgration_queries.ipynb`: individuals and phones/emails
- **Individuals vs accounts:** individuals with a maiden name; maiden-name conflicts between `tIND`
  and `tACT`; maiden name only on IND; individuals whose first/nick/legal name matches neither
  `ACT_HisName` nor `ACT_HerName`; account names that no individual matches; individuals with no
  `IND_DefaultACT`, or linked to a missing account or one with no last name.
- **`tTEL` phones and emails:** every `TEL_Type` is mapped to email / phone / web, and unclear types
  are decided by whether the value has an `@`. Mismatches (an "email" with no `@`, a "phone" with an
  `@`) are flagged. A full phone string is built from country code, area code, number and extension,
  and live rows (not deleted, active) are pivoted to one row per account with columns like Cell,
  Cell 2, Email, ... Accounts with more than 10 TEL rows are listed for review.
- Open: some `tTEL` column names are marked as guesses; the end of the notebook has one-off spot
  checks on individual accounts.

### `Telephone_cleanup.ipynb`: phones and emails for active accounts
- "Active" here is narrower than in `account_cleanup`: not deleted, with a non-deleted pledge or
  payment since `2022-01-01`. Anonymous and merged accounts are still included.
- Steps: set aside inactive and blank rows; sort into phone / email / website (the value wins over
  `TEL_Type`); validate phones (no country code = US/Canada) and emails; drop websites.
- Results (in memory, optional CSV export): `clean_phones`, `clean_emails` and `needs_review` (with
  `issue` and `suggested`). Duplicates are marked with `is_duplicate`, not removed.
- Open: review `needs_review`, decide on duplicates, then load to SalesforceStaging.

### `Address_cleanup.ipynb`: addresses for active accounts
- Same active accounts as `Telephone_cleanup`. `ADR_Country` is blank on about 85% of rows, so the
  US / non-US / unclear split falls back on state and zip (`region_reason` says why).
- US: street, case and state standardized, lost leading zeros restored, zip checked against state.
  Non-US: only spacing tidied; country names standardized; postal codes checked for Canada, UK, Israel.
- Results (in memory, optional CSV export): `clean_addresses` and `needs_review` (with `issue` and
  `suggested`). `is_main` = `ACT_DefaultADR`; duplicates are marked, not removed.
- Step 4b holds four rules agreed with the user, each recorded in `note`: accept old 5-digit Israel
  postal codes; accept non-US with no postal code; fill a missing US state from the zip; treat an
  unclear address as US if its city + zip appear on 2+ clean US addresses.
- First run (before step 4b): about 96% clean. About 42% of clean addresses are on more than one
  account, which may point to duplicate accounts.
- Open: rerun with step 4b, review `needs_review`, look into shared addresses, then load to
  SalesforceStaging.

### `associations_occasions_cleanup.ipynb`: associations and occasions
Goal: map every kind of association and occasion to the right Salesforce object/field. It has
numbered sections, and the markdown cell at the top explains the rules.
- Uses a **rolling** cutoff (today minus `YEARS_BACK = 5` years), unlike the fixed `2022-01-01` in the
  other notebooks. Each association / occasion gets a status: **recent**, **stale** or **never used**.
- 1. Schema discovery: finds every table with an `XXX_ASC_ID` / `ASG_ID` / `OCC_ID` / `OCG_ID` column
  and every `...RelatedTo` column, and counts usage through a generic `usage_by_fk()` helper.
- 2. Loads `tASC`, `tASG`, `tOCC`, `tOCG`, `tASO`; counts deleted rows; finds duplicate codes/names.
- 3. `tACA` usage per association and per record type (ACT / PLG / PMT / OCC ...), orphan checks per
  type, associations that are used but deleted or missing, and the main `asc_summary` table.
- 4. Accounts with the most associations, tags per account, duplicate tags on the same record.
- 5. Association groups: `ASG_For*` flags vs the `ASG_For` text, groups used on record types their
  flags don't allow, and single- vs multi-select (do records carry 2+ tags from one group? This
  decides picklist vs multi-select picklist).
- 6. Occasions: column fill rates, usage from `tACA` and every `XXX_OCC_ID` table, `OCC_Active` vs
  actual use, and occasion groups.
- 7. `tASO` links: works out the right type for links with inconsistent `ASO_RelatedTo` labels,
  removes duplicate links and direct ASC links already covered by a group link, expands group links to
  occasion ↔ association pairs, and cross-checks against `tACA`.
- 8. In-scope summary, then export of all the main tables to
  `data/exports/associations_occasions_review.xlsx` (needs `openpyxl`). Also writes
  `data/exports/aca_usage_by_asc_and_group.csv` and `initial_cleaning_outputs/asc_dupes*.csv`.
- Next step: use the review workbook to decide the Salesforce mapping for each association group and
  occasion.

### Inconsistencies to settle
- **Cutoff:** fixed `2022-01-01` (`table_scope_v2`, `account_cleanup`) vs rolling 5 years
  (`associations_occasions_cleanup`).
- **Anonymous:** `table_scope_v2` checks name **and business** columns with `LIKE`; `account_cleanup`
  checks only the name columns.
- **Email vs phone:** the `LIKE '%mail%'` split in `table_scope_v2` vs the type map + `@` check in
  `pre_mirgration_queries`.

### Not started
- Deduplication of accounts and individuals (beyond `ACT_MergedTo` counts).
- Pledge / payment cleaning and the pre-cutoff summary fields.
- Writing cleaned tables to SalesforceStaging and mapping them to Salesforce objects.

---

## Writing pandas cleaning code

Write whatever the user needs. These are useful defaults, not restrictions:

- Typical steps: trim whitespace, normalize case, standardize phone/email/postal formats, parse
  dates with `errors="coerce"`, map legacy values to Salesforce picklist values, dedupe.
- Shape the output toward the Salesforce target objects and fields (e.g. Account, Contact, custom
  objects), and keep the legacy primary key as an external ID for upserts and traceability.

## Environment

- Windows, Python + Jupyter (VS Code). Install with `pip install -r requirements.txt`.
- Requires the Microsoft "SQL Server" ODBC driver.
- Run `nbstripout --install` once per clone so the git filter in `.gitattributes` works.
