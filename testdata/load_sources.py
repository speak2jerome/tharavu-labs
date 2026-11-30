"""Load the Meridian Bank test data into the six Docker databases and into workspace/data.

    .venv\\Scripts\\python.exe testdata\\load_sources.py                 # everything
    .venv\\Scripts\\python.exe testdata\\load_sources.py --only postgres files

Idempotent: each loader drops and recreates its own objects. The credentials here are throwaway values for local
test containers (see docker/testdbs/docker-compose.yml). Each database also gets a read-only account, `da_reader`,
which is what the application connects with. Writes testdata/sources.json and testdata/truth.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import decimal
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import meridian  # noqa: E402
import sources_truth  # noqa: E402

ADMIN_PW = "LocalDA-root-1"
ORA_ADMIN_PW = "LocalDA_root_1"
READER, READER_PW, ORA_READER_PW = "da_reader", "Reader-pass-1", "Reader_pass_1"
WORKSPACE_DATA = ROOT / "workspace" / "data"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def wait_for(fn, label: str, timeout: int = 300):
    t0, last = time.time(), None
    while time.time() - t0 < timeout:
        try:
            return fn()
        except Exception as e:  # the databases take from seconds to minutes to accept connections
            last = e
            time.sleep(3)
    raise RuntimeError(f"{label} did not become ready in {timeout}s: {last}")


def rows_of(df: pd.DataFrame, dates: tuple = (), decimals: tuple = ()) -> list[tuple]:
    """DataFrame -> list of tuples of plain Python values (None for missing)."""
    cols = []
    for name in df.columns:
        s = df[name]
        if pd.api.types.is_datetime64_any_dtype(s):
            vals = [None if pd.isna(x) else (x.to_pydatetime().date() if name in dates else x.to_pydatetime())
                    for x in s]
        elif pd.api.types.is_bool_dtype(s):
            vals = [None if pd.isna(x) else bool(x) for x in s]
        elif pd.api.types.is_integer_dtype(s):
            vals = [None if pd.isna(x) else int(x) for x in s]
        elif pd.api.types.is_float_dtype(s):
            if name in decimals:
                vals = [None if pd.isna(x) else decimal.Decimal(f"{x:.2f}") for x in s]
            else:
                vals = [None if pd.isna(x) else float(x) for x in s]
        else:
            vals = [None if x is None or (isinstance(x, float) and np.isnan(x)) or x is pd.NA else
                    (x.item() if isinstance(x, np.generic) else x) for x in s.astype(object)]
        cols.append(vals)
    return list(zip(*cols))


# ------------------------------------------------------------------------------------------ SQL Server
def load_sqlserver(d: dict) -> dict:
    import pymssql

    def connect(db="master"):
        return pymssql.connect(server="127.0.0.1", port="14331", user="sa", password=ADMIN_PW, database=db,
                               login_timeout=10, timeout=600, autocommit=True)

    con = wait_for(connect, "SQL Server")
    cur = con.cursor()
    cur.execute("IF DB_ID('meridian') IS NULL CREATE DATABASE meridian")
    cur.execute(f"IF SUSER_ID('{READER}') IS NULL CREATE LOGIN {READER} WITH PASSWORD = '{READER_PW}', "
                "CHECK_POLICY = OFF")
    con.close()
    con = connect("meridian")
    cur = con.cursor()
    cur.execute("IF SCHEMA_ID('core') IS NULL EXEC('CREATE SCHEMA core')")
    cur.execute("DROP TABLE IF EXISTS core.transactions; DROP TABLE IF EXISTS core.accounts")
    cur.execute("""CREATE TABLE core.accounts (
        account_id varchar(12) NOT NULL PRIMARY KEY, customer_id varchar(10) NOT NULL, branch_code varchar(8) NOT NULL,
        product varchar(20) NOT NULL, opened_on date NOT NULL, status varchar(10) NOT NULL, balance decimal(18,2) NOT NULL)""")
    cur.execute("""CREATE TABLE core.transactions (
        txn_id bigint NOT NULL PRIMARY KEY, account_id varchar(12) NOT NULL, branch_code varchar(8) NOT NULL,
        txn_ts datetime2(0) NOT NULL, txn_type varchar(20) NOT NULL, amount decimal(18,2) NOT NULL,
        channel varchar(12) NOT NULL, status varchar(10) NOT NULL)""")
    acc = rows_of(d["accounts"], decimals=("balance",))   # bulk copy wants datetime, also for a DATE column
    con.bulk_copy("core.accounts", acc, batch_size=5000, tablock=True)
    txn = rows_of(d["transactions"], decimals=("amount",))
    for i in range(0, len(txn), 50_000):
        con.bulk_copy("core.transactions", txn[i:i + 50_000], batch_size=10_000, tablock=True)
    cur.execute("CREATE INDEX ix_txn_ts ON core.transactions (txn_ts) INCLUDE (branch_code, txn_type, amount, status)")
    cur.execute("CREATE INDEX ix_txn_account ON core.transactions (account_id)")
    cur.execute(f"IF USER_ID('{READER}') IS NULL CREATE USER {READER} FOR LOGIN {READER}")
    cur.execute(f"ALTER ROLE db_datareader ADD MEMBER {READER}")
    cur.execute("SELECT COUNT(*) FROM core.transactions")
    n_txn = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM core.accounts")
    n_acc = cur.fetchone()[0]
    con.close()
    return {"type": "sqlserver", "params": {"host": "127.0.0.1", "port": 14331, "database": "meridian", "user": READER},
            "secrets": {"password": READER_PW}, "admin": {"user": "sa", "password": ADMIN_PW},
            "objects": {"core.transactions": n_txn, "core.accounts": n_acc}}


# ------------------------------------------------------------------------------------------ PostgreSQL
def load_postgres(d: dict) -> dict:
    import psycopg

    def connect():
        return psycopg.connect(host="127.0.0.1", port=54321, dbname="crm", user="postgres", password=ADMIN_PW,
                               connect_timeout=10, autocommit=True)

    con = wait_for(connect, "PostgreSQL")
    cur = con.cursor()
    cur.execute("DROP SCHEMA IF EXISTS crm CASCADE")
    cur.execute("CREATE SCHEMA crm")
    cur.execute("""CREATE TABLE crm.customers (
        customer_id varchar(10) PRIMARY KEY, full_name text NOT NULL, segment varchar(12) NOT NULL,
        kyc_status varchar(10) NOT NULL, risk_rating varchar(8) NOT NULL, home_branch varchar(8) NOT NULL,
        city text NOT NULL, age int NOT NULL, joined_on date NOT NULL, email_opt_in boolean NOT NULL)""")
    cur.execute("""CREATE TABLE crm.complaints (
        complaint_id varchar(10) PRIMARY KEY, customer_id varchar(10) NOT NULL REFERENCES crm.customers,
        branch_code varchar(8) NOT NULL, created_at timestamp NOT NULL, channel varchar(10) NOT NULL,
        category varchar(12) NOT NULL, text text NOT NULL, resolved_at timestamp, csat smallint)""")
    with cur.copy("COPY crm.customers FROM STDIN") as cp:
        for r in rows_of(d["customers"], dates=("joined_on",)):
            cp.write_row(r)
    comp = d["complaints"].copy()
    comp["csat"] = comp["csat"].astype("Int64")
    with cur.copy("COPY crm.complaints FROM STDIN") as cp:
        for r in rows_of(comp):
            cp.write_row(r)
    cur.execute("CREATE INDEX ix_complaints_customer ON crm.complaints (customer_id)")
    cur.execute(f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{READER}') THEN "
                f"CREATE ROLE {READER} LOGIN PASSWORD '{READER_PW}'; END IF; END $$")
    cur.execute(f"GRANT CONNECT ON DATABASE crm TO {READER}")
    cur.execute(f"GRANT USAGE ON SCHEMA crm TO {READER}")
    cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA crm TO {READER}")
    cur.execute("ANALYZE")
    counts = {}
    for t in ("customers", "complaints"):
        cur.execute(f"SELECT COUNT(*) FROM crm.{t}")
        counts[f"crm.{t}"] = cur.fetchone()[0]
    con.close()
    return {"type": "postgres", "params": {"host": "127.0.0.1", "port": 54321, "database": "crm", "user": READER,
                                           "schema": "crm", "sslmode": "prefer"},
            "secrets": {"password": READER_PW}, "admin": {"user": "postgres", "password": ADMIN_PW}, "objects": counts}


# ------------------------------------------------------------------------------------------ MySQL
def load_mysql(d: dict) -> dict:
    import pymysql

    def connect():
        return pymysql.connect(host="127.0.0.1", port=33061, user="root", password=ADMIN_PW, database="lending",
                               connect_timeout=10, autocommit=True, charset="utf8mb4")

    con = wait_for(connect, "MySQL")
    cur = con.cursor()
    cur.execute("DROP TABLE IF EXISTS loans")
    cur.execute("""CREATE TABLE loans (
        loan_id varchar(10) PRIMARY KEY, customer_id varchar(10) NOT NULL, branch_code varchar(8) NOT NULL,
        loan_product varchar(12) NOT NULL, principal decimal(18,2) NOT NULL, interest_rate decimal(5,2) NOT NULL,
        tenure_months smallint NOT NULL, disbursed_on date NOT NULL, credit_score smallint NOT NULL,
        debt_to_income decimal(5,3) NOT NULL, employment_type varchar(16) NOT NULL, emis_missed smallint NOT NULL,
        defaulted tinyint(1) NOT NULL, KEY ix_loans_customer (customer_id), KEY ix_loans_branch (branch_code))""")
    rows = rows_of(d["loans"], dates=("disbursed_on",))
    for i in range(0, len(rows), 2000):
        cur.executemany("INSERT INTO loans VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", rows[i:i + 2000])
    cur.execute(f"CREATE USER IF NOT EXISTS '{READER}'@'%' IDENTIFIED BY '{READER_PW}'")
    cur.execute(f"GRANT SELECT ON lending.* TO '{READER}'@'%'")
    cur.execute("ANALYZE TABLE loans")
    cur.fetchall()
    cur.execute("SELECT COUNT(*) FROM loans")
    n = cur.fetchone()[0]
    con.close()
    return {"type": "mysql", "params": {"host": "127.0.0.1", "port": 33061, "database": "lending", "user": READER},
            "secrets": {"password": READER_PW}, "admin": {"user": "root", "password": ADMIN_PW},
            "objects": {"lending.loans": n}}


# ------------------------------------------------------------------------------------------ Oracle
def load_oracle(d: dict) -> dict:
    import oracledb

    def connect():
        return oracledb.connect(user="system", password=ORA_ADMIN_PW, dsn="127.0.0.1:15211/FREEPDB1",
                                tcp_connect_timeout=10)

    con = wait_for(connect, "Oracle", timeout=600)
    cur = con.cursor()

    def run(sql, ignore=()):
        try:
            cur.execute(sql)
        except oracledb.DatabaseError as e:
            if not any(code in str(e) for code in ignore):
                raise

    run("DROP USER fin CASCADE", ignore=("ORA-01918",))
    run(f'CREATE USER fin IDENTIFIED BY "{ORA_ADMIN_PW}" QUOTA UNLIMITED ON users')
    run("GRANT CREATE SESSION, CREATE TABLE TO fin")
    run("""CREATE TABLE fin.fee_targets (region VARCHAR2(20) NOT NULL, month VARCHAR2(7) NOT NULL,
           target_fee_income NUMBER(18,2) NOT NULL, CONSTRAINT pk_fee_targets PRIMARY KEY (region, month))""")
    run("""CREATE TABLE fin.products (product VARCHAR2(30) PRIMARY KEY, category VARCHAR2(20) NOT NULL,
           interest_rate_pct NUMBER(6,2) NOT NULL, monthly_fee NUMBER(10,2) NOT NULL, min_balance NUMBER(12,2) NOT NULL)""")
    run("""CREATE TABLE fin.fee_schedule (channel VARCHAR2(20) PRIMARY KEY, fee_per_txn NUMBER(8,2) NOT NULL,
           free_txns_per_month NUMBER(6))""")
    run("""CREATE TABLE fin.branch_costs (branch_code VARCHAR2(8) NOT NULL, month VARCHAR2(7) NOT NULL,
           staff_cost NUMBER(18,2) NOT NULL, rent NUMBER(18,2) NOT NULL, other_cost NUMBER(18,2) NOT NULL,
           CONSTRAINT pk_branch_costs PRIMARY KEY (branch_code, month))""")
    cur.executemany("INSERT INTO fin.fee_targets VALUES (:1, :2, :3)", rows_of(d["targets"]))
    cur.executemany("INSERT INTO fin.products VALUES (:1, :2, :3, :4, :5)", rows_of(d["products"]))
    fs = d["fee_schedule"].copy()
    cur.executemany("INSERT INTO fin.fee_schedule VALUES (:1, :2, :3)",
                    [(c, float(f), None if pd.isna(n) else int(n)) for c, f, n in fs.itertuples(index=False, name=None)])
    cur.executemany("INSERT INTO fin.branch_costs VALUES (:1, :2, :3, :4, :5)", rows_of(sources_truth.branch_costs(d)))
    con.commit()
    run(f"DROP USER {READER} CASCADE", ignore=("ORA-01918",))
    run(f'CREATE USER {READER} IDENTIFIED BY "{ORA_READER_PW}"')
    run(f"GRANT CREATE SESSION TO {READER}")
    counts = {}
    for t in ("FEE_TARGETS", "PRODUCTS", "FEE_SCHEDULE", "BRANCH_COSTS"):
        run(f"GRANT SELECT ON fin.{t} TO {READER}")
        cur.execute(f"SELECT COUNT(*) FROM fin.{t}")
        counts[f"FIN.{t}"] = cur.fetchone()[0]
    cur.callproc("DBMS_STATS.GATHER_SCHEMA_STATS", ["FIN"])
    con.close()
    return {"type": "oracle", "params": {"host": "127.0.0.1", "port": 15211, "service_name": "FREEPDB1", "user": READER,
                                         "schema": "FIN"},
            "secrets": {"password": ORA_READER_PW}, "admin": {"user": "system", "password": ORA_ADMIN_PW},
            "objects": counts}


# ------------------------------------------------------------------------------------------ Cassandra
def load_cassandra(d: dict) -> dict:
    from cassandra.cluster import Cluster
    from cassandra.concurrent import execute_concurrent_with_args
    from cassandra.policies import RoundRobinPolicy

    def connect():
        cluster = Cluster(["127.0.0.1"], port=9042, connect_timeout=10, load_balancing_policy=RoundRobinPolicy(),
                          protocol_version=4)
        return cluster, cluster.connect()

    cluster, session = wait_for(connect, "Cassandra", timeout=600)
    session.default_timeout = 120
    session.execute("CREATE KEYSPACE IF NOT EXISTS telemetry WITH replication = "
                    "{'class': 'SimpleStrategy', 'replication_factor': 1}")
    session.execute("DROP TABLE IF EXISTS telemetry.branch_footfall")
    session.execute("""CREATE TABLE telemetry.branch_footfall (branch_code text, day date, hour int, visitors int,
                       avg_wait_min double, PRIMARY KEY ((branch_code), day, hour))""")
    stmt = session.prepare("INSERT INTO telemetry.branch_footfall (branch_code, day, hour, visitors, avg_wait_min) "
                           "VALUES (?, ?, ?, ?, ?)")
    rows = rows_of(d["footfall"], dates=("day",))
    failed = 0
    for i in range(0, len(rows), 20_000):
        res = execute_concurrent_with_args(session, stmt, rows[i:i + 20_000], concurrency=64, raise_on_first_error=False)
        failed += sum(1 for ok, _ in res if not ok)
    if failed:
        raise RuntimeError(f"{failed} Cassandra inserts failed")
    n = 0
    for b in sorted(set(d["footfall"]["branch_code"])):   # count per partition: a full-table COUNT can time out
        n += session.execute("SELECT COUNT(*) FROM telemetry.branch_footfall WHERE branch_code = %s", (b,)).one()[0]
    cluster.shutdown()
    return {"type": "cassandra", "params": {"hosts": "127.0.0.1", "port": 9042, "keyspace": "telemetry"},
            "secrets": {}, "admin": {}, "objects": {"telemetry.branch_footfall": n},
            "note": "the test container runs without authentication (the image's default)"}


# ------------------------------------------------------------------------------------------ MongoDB
def load_mongodb(d: dict) -> dict:
    from pymongo import ASCENDING, MongoClient

    def connect():
        c = MongoClient("127.0.0.1", 27017, username="root", password=ADMIN_PW, serverSelectionTimeoutMS=5000)
        c.admin.command("ping")
        return c

    client = wait_for(connect, "MongoDB")
    db = client["digital"]
    db.drop_collection("app_events")
    ev = d["app_events"]
    docs = [{"event_id": r.event_id, "customer_id": r.customer_id, "ts": r.ts.to_pydatetime(), "event": r.event,
             "success": bool(r.success), "device": {"os": r.device_os, "app_version": r.app_version},
             "session": {"seconds": int(r.session_seconds)}, "geo": {"city": r.city}}
            for r in ev.itertuples(index=False)]
    for i in range(0, len(docs), 5000):
        db["app_events"].insert_many(docs[i:i + 5000], ordered=False)
    db["app_events"].create_index([("customer_id", ASCENDING)])
    db["app_events"].create_index([("ts", ASCENDING)])
    try:
        client.admin.command("dropUser", READER)
    except Exception:
        pass
    client.admin.command("createUser", READER, pwd=READER_PW, roles=[{"role": "read", "db": "digital"}])
    n = db["app_events"].count_documents({})
    client.close()
    return {"type": "mongodb", "params": {"host": "127.0.0.1", "port": 27017, "database": "digital", "user": READER,
                                          "auth_source": "admin"},
            "secrets": {"password": READER_PW}, "admin": {"user": "root", "password": ADMIN_PW},
            "objects": {"digital.app_events": n}}


# ------------------------------------------------------------------------------------------ files
def write_files(d: dict) -> dict:
    WORKSPACE_DATA.mkdir(parents=True, exist_ok=True)
    out = {}
    bm = meridian.messy_branch_master(d)
    bm.to_csv(WORKSPACE_DATA / "branch_master.csv", index=False)
    out["branch_master.csv"] = len(bm)

    plan = sources_truth.regional_plan()
    plan.to_csv(WORKSPACE_DATA / "regional_plan.csv", index=False)
    out["regional_plan.csv"] = len(plan)

    nested = meridian.nested_customers(d)
    (WORKSPACE_DATA / "customers_nested.json").write_text(json.dumps(nested), encoding="utf-8")
    out["customers_nested.json"] = len(nested)

    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Products"
    ws["A1"] = "Meridian Bank - Product Master"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "Extract date: 2026-06-30 (Finance systems)"
    ws.append([])
    ws.append(["Product", "Category", "Interest Rate %", "Monthly Fee", "Min Balance"])
    for r in d["products"].itertuples(index=False, name=None):
        ws.append([x.item() if isinstance(x, np.generic) else x for x in r])
    ws2 = wb.create_sheet("FeeSchedule")
    ws2.append(["Channel", "Fee Per Txn", "Free Txns Per Month"])
    for c, f, n in d["fee_schedule"].itertuples(index=False, name=None):
        ws2.append([c, float(f), None if pd.isna(n) else int(n)])
    wb.save(WORKSPACE_DATA / "product_master.xlsx")
    out["product_master.xlsx"] = {"Products": len(d["products"]), "FeeSchedule": len(d["fee_schedule"])}

    from docx import Document
    doc = Document()
    doc.add_heading("Meridian Bank - Fee Waiver Policy", level=1)
    doc.add_paragraph("Policy reference RB-POL-017. Effective 1 April 2026. Owner: Retail Banking Products.")
    doc.add_heading("1. Purpose", level=2)
    doc.add_paragraph("This policy sets out which customers are exempt from account maintenance and transaction "
                      "fees, and the minimum balances below which non-maintenance fees apply.")
    doc.add_heading("2. Segments", level=2)
    doc.add_paragraph("HNI and Corporate customers receive a full waiver of account maintenance and ATM fees. "
                      "Retail and SME customers pay standard fees, except that Retail customers aged 60 or over "
                      "(senior citizens) are exempt from the ATM fee.")
    doc.add_heading("3. Minimum balances and fees", level=2)
    table = doc.add_table(rows=1, cols=3)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, ("Product", "Minimum balance", "Monthly fee if below")):
        cell.text = text
    for prod, minbal, fee in (("Savings", "5,000", "150"), ("Current", "25,000", "350"), ("Fixed Deposit", "10,000", "none")):
        row = table.add_row().cells
        row[0].text, row[1].text, row[2].text = prod, minbal, fee
    doc.add_paragraph("ATM withdrawals: the first 5 transactions in a calendar month are free; each further "
                      "transaction is charged 21. Digital channels (NetBanking, MobileApp, UPI) carry no "
                      "per-transaction fee.")
    doc.add_heading("4. Exceptions", level=2)
    doc.add_paragraph("Branch managers may waive up to two fees per customer per quarter. Waivers above that "
                      "need the regional head's approval and must be recorded in the CRM complaint record.")
    doc.save(WORKSPACE_DATA / "fee_waiver_policy.docx")
    out["fee_waiver_policy.docx"] = "document"

    import matplotlib
    matplotlib.use("Agg")
    matplotlib.rcParams["pdf.fonttype"] = 42
    import matplotlib.pyplot as plt
    spikes = sorted((a["branch_code"], a["date"]) for a in d["anomalies"])
    lines = [
        ("Meridian Bank - Branch Operations Memo", 15, True),
        ("To: Regional heads    From: Head of Branch Operations    Date: 3 July 2026", 9.5, False),
        ("", 6, False),
        ("1. East region", 11.5, True),
        ("Activity in the East region has been declining since March 2026. Transaction volumes and fee income", 9.5, False),
        ("fell month after month through the second quarter, while the other four regions kept growing.", 9.5, False),
        ("Regional management should report on causes and a recovery plan by 31 July 2026.", 9.5, False),
        ("", 6, False),
        ("2. Withdrawal spikes", 11.5, True),
        (f"Operations identified {len(spikes)} branch-days with an abnormal number of cash withdrawals. A branch-day is", 9.5, False),
        ("reviewed when its withdrawal count reaches 10 times the branch's median daily withdrawal count.", 9.5, False),
        ("", 4, False),
        ("    Branch      Date", 9.5, True),
        *[(f"    {b}       {day}", 9.5, False) for b, day in spikes],
        ("", 6, False),
        ("3. Branch master", 11.5, True),
        (f"Three branches are missing from the branch master file: {', '.join(d['orphan_codes'])}. Their transactions", 9.5, False),
        ("cannot be attributed to a region until the master is corrected. The network team owns the fix.", 9.5, False),
        ("", 6, False),
        ("4. Digital adoption", 11.5, True),
        ("Digital channels now carry about two thirds of all transactions. Version 6.0.0 of the mobile app shows", 9.5, False),
        ("a markedly lower UPI payment success rate than earlier versions and is under investigation.", 9.5, False),
    ]
    fig = plt.figure(figsize=(8.27, 11.69))
    y = 0.95
    for text, size, bold in lines:
        fig.text(0.08, y, text, fontsize=size, fontweight="bold" if bold else "normal", family="DejaVu Sans")
        y -= 0.012 + size * 0.0019
    fig.savefig(WORKSPACE_DATA / "branch_operations_memo.pdf")
    plt.close(fig)
    out["branch_operations_memo.pdf"] = "document"
    return {"type": "workspace-files", "folder": "workspace/data", "objects": out}


LOADERS = {"sqlserver": load_sqlserver, "postgres": load_postgres, "mysql": load_mysql, "oracle": load_oracle,
           "cassandra": load_cassandra, "mongodb": load_mongodb, "files": write_files}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", choices=list(LOADERS), help="load only these sources")
    ap.add_argument("--txns", type=int, default=300_000)
    args = ap.parse_args()
    log(f"generating Meridian Bank data ({args.txns} transactions)")
    d = meridian.generate(n_txn=args.txns)
    sources_path = HERE / "sources.json"
    sources = json.loads(sources_path.read_text(encoding="utf-8")) if sources_path.exists() else {}
    failed = []
    for name in (args.only or list(LOADERS)):
        t0 = time.time()
        try:
            sources[name] = LOADERS[name](d)
            log(f"{name:<10} loaded in {time.time() - t0:5.1f}s  {sources[name]['objects']}")
        except Exception as e:
            failed.append(name)
            log(f"{name:<10} FAILED after {time.time() - t0:.1f}s: {type(e).__name__}: {str(e)[:400]}")
    sources_path.write_text(json.dumps(sources, indent=2, default=str), encoding="utf-8")
    truth = {**meridian.truth(d), **sources_truth.compute(d),
             "generated": {"txns": args.txns, "seed": d["seed"], "at": dt.datetime.now().isoformat(timespec="seconds")}}
    (HERE / "truth.json").write_text(json.dumps(truth, indent=1, default=str), encoding="utf-8")
    log(f"wrote {sources_path.name} and truth.json" + (f"; FAILED: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
