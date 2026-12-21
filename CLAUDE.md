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
| `pre_mirgration_queries.ipynb` | Main notebook of pre-migration data-check queries. (The filename typo is intentional; keep it.) |
| `table_scope_v2.ipynb` | Works out which tables/columns are in scope for the migration. |
| `occasions.ipynb` | Checks on the occasions ("occ") table. |
| `requirements.txt` | `pandas`, `sqlalchemy`, `pyodbc`, `python-dotenv`, `nbstripout` |
| `.env` | DB connection settings (`SERVER`, `SQL_USER`, `SQL_PASSWORD`). **Off limits.** |

Notebooks that have outputs can't be read by Claude, so their contents may not be fully reflected here.

## Connection and query pattern

Every notebook starts with the same setup. Reuse it; don't invent a new one:

```python
import os
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv(usecwd=True))

DATABASE = "Admire"
DRIVER = "SQL Server"

odbc = (
    f"DRIVER={{{DRIVER}}};SERVER={os.environ['SERVER']};DATABASE={DATABASE};"
    f"UID={os.environ['SQL_USER']};PWD={os.environ['SQL_PASSWORD']};"
    "TrustServerCertificate=yes;"
)
engine = create_engine(URL.create("mssql+pyodbc", query={"odbc_connect": odbc}))

results = {}  # keeps every result by name

def run(name, sql):
    with engine.connect() as conn:
        df = pd.read_sql(text(sql), conn)
    results[name] = df
    print(f"{name}: {len(df)} rows")
    return df
```

New checks should be written as `run("descriptive_name", """ ...SQL... """)` so that every result
ends up in `results` under a clear name.

## Writing SQL

- The dialect is **T-SQL (Microsoft SQL Server)**. Use `TOP`, `ISNULL`/`COALESCE`, `TRY_CONVERT`,
  `LEN`, `LTRIM(RTRIM())`, `STRING_AGG`, CTEs, window functions, `[bracketed]` identifiers.
- Queries are **read-only**: only `SELECT`. Never write `INSERT`/`UPDATE`/`DELETE`/`DROP`/`ALTER`/
  `TRUNCATE` against the source database. Cleaning happens in pandas or in the migration tooling,
  not in the source DB.
- Common checks:
  - row counts, null/blank counts per column (`SUM(CASE WHEN col IS NULL OR LTRIM(RTRIM(col)) = '' THEN 1 ELSE 0 END)`)
  - duplicate checks (`GROUP BY ... HAVING COUNT(*) > 1`)
  - orphan checks (child rows whose foreign key has no parent, via `LEFT JOIN ... WHERE parent.id IS NULL`)
  - format checks (emails, phones, postal codes, dates out of range) using `LIKE` / `TRY_CONVERT`
  - distinct-value counts to find inconsistent picklist values
- Use `INFORMATION_SCHEMA.COLUMNS` / `INFORMATION_SCHEMA.TABLES` / `sys.*` for schema discovery.
  The metadata is fine for the user to share; the data is not.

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
