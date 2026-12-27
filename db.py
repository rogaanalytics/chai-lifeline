"""
Database helpers shared by every notebook.

Usage (top of a notebook):

    from db import run_admire, run_staging, write_staging, results

    run_admire("account_dupes", \"\"\" SELECT ... \"\"\")      # read from Admire (source, read-only)
    run_staging("stg_accounts", \"\"\" SELECT ... \"\"\")      # read from SalesforceStaging
    write_staging(clean_df, "Account_Clean")                  # load a DataFrame into SalesforceStaging

Both databases are on the same server with the same login, taken from .env
(SERVER, SQL_USER, SQL_PASSWORD).
"""

import os
import re

import pandas as pd
from dotenv import load_dotenv, find_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

load_dotenv(find_dotenv(usecwd=True))  # looks for .env in the notebook's folder and parent folders

DRIVER = "SQL Server"
ADMIRE_DB = "Admire"
STAGING_DB = "SalesforceStaging"


def _make_engine(database):
    odbc = (
        f"DRIVER={{{DRIVER}}};SERVER={os.environ['SERVER']};DATABASE={database};"
        f"UID={os.environ['SQL_USER']};PWD={os.environ['SQL_PASSWORD']};"
        "TrustServerCertificate=yes;"
    )
    return create_engine(
        URL.create("mssql+pyodbc", query={"odbc_connect": odbc}),
        fast_executemany=True,  # much faster DataFrame.to_sql inserts
    )


admire_engine = _make_engine(ADMIRE_DB)
staging_engine = _make_engine(STAGING_DB)

results = {}  # keeps every query result by name, from both databases


# --- Admire (source): read-only --------------------------------------------

_WRITE_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|TRUNCATE|CREATE|EXEC|EXECUTE|GRANT|REVOKE|DENY)\b",
    re.IGNORECASE,
)


def _strip_comments_and_strings(sql):
    sql = re.sub(r"--[^\n]*", " ", sql)               # line comments
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)  # block comments
    sql = re.sub(r"'(?:[^']|'')*'", "''", sql)        # string literals
    return sql


def run_admire(name, sql):
    """Run a SELECT against Admire and store the result in results[name]."""
    match = _WRITE_KEYWORDS.search(_strip_comments_and_strings(sql))
    if match:
        raise ValueError(
            f"Admire is read-only: query '{name}' contains '{match.group(1).upper()}'. "
            "Only SELECT queries are allowed against the source database."
        )
    with admire_engine.connect() as conn:
        df = pd.read_sql(text(sql), conn)
    results[name] = df
    print(f"[Admire] {name}: {len(df)} rows")
    return df


run = run_admire  # old notebooks call run(...); keep that working


# --- SalesforceStaging: read and write -------------------------------------

def run_staging(name, sql):
    """Run a SELECT against SalesforceStaging and store the result in results[name]."""
    with staging_engine.connect() as conn:
        df = pd.read_sql(text(sql), conn)
    results[name] = df
    print(f"[Staging] {name}: {len(df)} rows")
    return df


def write_staging(df, table, if_exists="fail", schema="dbo", index=False, **kwargs):
    """
    Load a DataFrame into a SalesforceStaging table.

    if_exists: "fail" (default, never overwrites by accident), "replace" (drop and
    recreate the table) or "append" (add rows to an existing table).
    """
    with staging_engine.begin() as conn:  # begin() commits on success, rolls back on error
        df.to_sql(table, conn, schema=schema, if_exists=if_exists, index=index,
                  chunksize=1000, **kwargs)
    print(f"[Staging] wrote {len(df)} rows to {schema}.{table} (if_exists='{if_exists}')")


def exec_staging(sql, params=None):
    """Run a non-SELECT statement (CREATE/UPDATE/DELETE/...) on SalesforceStaging. Commits on success."""
    with staging_engine.begin() as conn:
        result = conn.execute(text(sql), params or {})
    print(f"[Staging] statement done ({result.rowcount} rows affected)")
    return result.rowcount
