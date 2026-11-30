"""Probe: how do column types survive a round trip DuckDB -> SQLite cache -> DuckDB?"""
import sqlite3
import tempfile
from pathlib import Path

import duckdb

root = Path(tempfile.mkdtemp(prefix="typeprobe_"))
db = (root / "c.sqlite").as_posix()
sqlite3.connect(db).close()

con = duckdb.connect(":memory:")
con.execute("LOAD sqlite")
con.execute(f"ATTACH '{db}' AS c (TYPE sqlite)")
con.execute("""CREATE TABLE c.t AS SELECT 1::INTEGER AS i, 9999999999::BIGINT AS b, DATE '2026-01-31' AS d,
    12.50::DECIMAL(18,2) AS amt, 1.5::DOUBLE AS f, TIMESTAMP '2026-01-31 10:20:30' AS ts, true AS flag, 'x' AS s,
    TIMESTAMPTZ '2026-01-31 10:20:30+05:30' AS tz, TIME '10:20:30' AS tm""")
TYPES = "typeof(i), typeof(b), typeof(d), typeof(amt), typeof(f), typeof(ts), typeof(flag), typeof(s), typeof(tz), typeof(tm)"
s = sqlite3.connect(db)
print("DDL written by duckdb  :", s.execute("select sql from sqlite_master where name='t'").fetchone()[0])
print("raw sqlite values      :", s.execute("select * from t").fetchone())
s.close()
print("same connection reads  :", con.execute(f"SELECT {TYPES} FROM c.t").fetchone())
con.execute("CREATE TABLE c.v (i INTEGER, d DATE, amt DECIMAL(18,2), ts TIMESTAMP, flag BOOLEAN)")
con.execute("INSERT INTO c.v VALUES (1, DATE '2026-01-31', 12.50, TIMESTAMP '2026-01-31 10:20:30', true)")
print("typed DDL via duckdb   :", con.execute("SELECT typeof(i), typeof(d), typeof(amt), typeof(ts), typeof(flag) FROM c.v").fetchone())
con.close()
s = sqlite3.connect(db)
print("  ... its sqlite DDL   :", s.execute("select sql from sqlite_master where name='v'").fetchone()[0])
print("  ... raw values       :", s.execute("select * from v").fetchone())
s.close()

s = sqlite3.connect(db)
s.execute("CREATE TABLE u (i INTEGER, d DATE, amt DECIMAL(18,2), f DOUBLE, ts TIMESTAMP, flag BOOLEAN, s VARCHAR, big BIGINT)")
s.execute("INSERT INTO u VALUES (1,'2026-01-31',12.5,1.5,'2026-01-31 10:20:30',1,'x',9999999999)")
s.commit()
s.close()

con2 = duckdb.connect(":memory:")
con2.execute("LOAD sqlite")
con2.execute(f"ATTACH '{db}' AS c (TYPE sqlite)")
print("fresh connection reads :", con2.execute(f"SELECT {TYPES} FROM c.t").fetchone())
print("explicit DDL types     :", con2.execute("SELECT typeof(i), typeof(d), typeof(amt), typeof(f), typeof(ts), typeof(flag), typeof(s), typeof(big) FROM c.u").fetchone())
print("explicit DDL values    :", con2.execute("SELECT * FROM c.u").fetchone())
print("cast back from t       :", con2.execute("SELECT CAST(d AS DATE), CAST(amt AS DECIMAL(18,2)), CAST(ts AS TIMESTAMP), CAST(flag AS BOOLEAN), CAST(tz AS TIMESTAMPTZ), CAST(tm AS TIME) FROM c.t").fetchone())

con3 = duckdb.connect(":memory:")
con3.execute(f"SET allowed_directories=['{root.as_posix()}']")
con3.execute("SET enable_external_access=false")
q = "SELECT value FROM duckdb_settings() WHERE name='{}'"
print("allowed_directories    :", con3.execute(q.format("allowed_directories")).fetchone()[0])
print("temp_directory         :", con3.execute(q.format("temp_directory")).fetchone()[0])
con4 = duckdb.connect(":memory:")
con4.execute(f"SET temp_directory='{(root / 'tmp').as_posix()}'")
con4.execute(f"SET allowed_directories=['{root.as_posix()}/ws']")
con4.execute("SET enable_external_access=false")
print("with explicit temp dir :", con4.execute(q.format("allowed_directories")).fetchone()[0])
