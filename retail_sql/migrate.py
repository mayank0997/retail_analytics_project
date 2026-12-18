"""Create a local reporting database and atomically load the Gold reports."""
import argparse
from pathlib import Path

from .commerce import BASKETS, COLUMNS as COMMERCE, read_commerce
from .data import COLUMNS as CUSTOMER, FEATURES, PROFILES, SEGMENTS, read_gold
from .db import DATABASE, READER, connect, password


def bootstrap(*, reset_reader_password=False):
    with connect(admin=True, master=True) as db:
        edition = db.execute("SELECT CAST(SERVERPROPERTY('Edition') AS nvarchar(128))").fetchval()
        if "Developer" not in edition:
            raise RuntimeError(f"Expected SQL Server Developer, received {edition}")
        reader_password = password("reader")
        database_exists = db.execute("SELECT DB_ID(?)", DATABASE).fetchval() is not None
        matches = db.execute(
            "SELECT PWDCOMPARE(?, password_hash) FROM sys.sql_logins WHERE name = ?",
            reader_password, READER,
        ).fetchval()
        # Login DDL requires a literal. password() restricts the generated alphabet.
        if reset_reader_password:
            if not database_exists or matches is None:
                raise RuntimeError(f"Password reset requires an existing {DATABASE} database and {READER} login")
            if matches == 0:
                db.execute(f"ALTER LOGIN [{READER}] WITH PASSWORD = '{reader_password}'")
            return
        if matches == 0:
            raise RuntimeError(
                f"reader.env does not match {READER}. Restore the original file or run "
                "python -m retail_sql.migrate --reset-reader-password."
            )
        if not database_exists:
            db.execute(f"CREATE DATABASE [{DATABASE}]")
        if matches is None:
            db.execute(f"CREATE LOGIN [{READER}] WITH PASSWORD = '{reader_password}'")
        print(edition, DATABASE, flush=True)


def upload(cursor, frames, tables, replace):
    for name in reversed(tables):
        if replace:
            cursor.execute(f"DELETE FROM analytics.{name}")
        elif cursor.execute(f"SELECT TOP 1 1 FROM analytics.{name}").fetchone():
            raise RuntimeError(f"{name} already populated. Use --replace only for a deliberate refresh.")
    cursor.fast_executemany = True
    for name, columns in tables.items():
        frame = frames[name][columns].sort_values(columns[0])
        fields = ",".join(columns)
        placeholders = ",".join("?" for _ in columns)
        insert = f"INSERT INTO analytics.{name} ({fields}) VALUES ({placeholders})"
        for start in range(0, len(frame), 5000):
            rows = frame.iloc[start:start + 5000].itertuples(index=False, name=None)
            cursor.executemany(insert, list(rows))
        count = cursor.execute(f"SELECT COUNT(*) FROM analytics.{name}").fetchval()
        if count != len(frame):
            raise RuntimeError(f"{name} count mismatch")
        print(f"{name}: {count:,} rows", flush=True)


def configure_customers(cursor, frames):
    cursor.execute(f"""CREATE OR ALTER VIEW analytics.customer_summary AS
        SELECT f.total_orders, f.avg_basket_size, f.reorder_ratio, s.cluster, s.segment
        FROM analytics.{FEATURES} AS f
        JOIN analytics.{SEGMENTS} AS s ON s.user_id = f.user_id""")
    if cursor.execute("SELECT USER_ID(?)", READER).fetchval() is None:
        cursor.execute(f"CREATE USER [{READER}] FOR LOGIN [{READER}]")
    cursor.execute(f"GRANT SELECT ON OBJECT::analytics.customer_summary TO [{READER}]")
    cursor.execute(f"GRANT SELECT ON OBJECT::analytics.{PROFILES} TO [{READER}]")
    qualifying = cursor.execute("""SELECT COUNT(*) FROM analytics.customer_summary
        WHERE total_orders >= 30 AND reorder_ratio >= 0.6""").fetchval()
    source = frames[FEATURES]
    expected = ((source.total_orders >= 30) & (source.reorder_ratio >= 0.6)).sum()
    if qualifying != expected:
        raise RuntimeError("SQL benchmark differs from source data")
    print(f"Verified qualifying customers: {qualifying:,}", flush=True)


def load(db, frames, replace=False, commerce_only=False):
    cursor = db.cursor()
    cursor.execute("SET XACT_ABORT ON; SET NOCOUNT ON")
    if cursor.execute("SELECT SCHEMA_ID('analytics')").fetchval() is None:
        cursor.execute("CREATE SCHEMA analytics AUTHORIZATION dbo")
    cursor.execute(Path(__file__).with_name("schema.sql").read_text())
    if not commerce_only:
        upload(cursor, frames, CUSTOMER, replace)
        configure_customers(cursor, frames)
    # Refuse to mix customer and order reports from different populations.
    expected = tuple(cursor.execute(f"""
        SELECT SUM(CAST(total_orders AS bigint)), SUM(CAST(total_products AS bigint))
        FROM analytics.{FEATURES}""").fetchone())
    baskets = frames[BASKETS]
    actual = (int(baskets.total_orders.sum()), int(baskets.basket_size @ baskets.total_orders))
    if actual != expected:
        raise RuntimeError(f"Silver order and line counts {actual} differ from customer Gold {expected}")
    upload(cursor, frames, COMMERCE, replace)
    for name in COMMERCE:
        cursor.execute(f"GRANT SELECT ON OBJECT::analytics.{name} TO [{READER}]")
    db.commit()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replace", action="store_true", help="Refresh previously loaded Gold tables")
    parser.add_argument("--commerce-only", action="store_true",
                        help="Load only product, department and basket reports into an existing database")
    parser.add_argument("--reset-reader-password", action="store_true",
                        help="Sync the existing reader login with reader.env and exit without loading data")
    args = parser.parse_args(argv)
    if args.reset_reader_password:
        if args.replace or args.commerce_only:
            parser.error("--reset-reader-password cannot be combined with --replace or --commerce-only")
        bootstrap(reset_reader_password=True)
        with connect() as db:
            if db.execute("SELECT SUSER_SNAME()").fetchval() != READER:
                raise RuntimeError(f"Expected a connection as {READER}")
        print(f"Verified {READER} access to {DATABASE}.")
        return
    print("Aggregating prior orders from Silver...", flush=True)
    frames = read_commerce()
    if not args.commerce_only:
        frames.update(read_gold())
        bootstrap()
    with connect(admin=True) as db:
        load(db, frames, args.replace, args.commerce_only)


if __name__ == "__main__":
    main()
