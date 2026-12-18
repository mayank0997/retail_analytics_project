"""Local SQL Server Developer connections. Only the loader uses the admin login."""
import os
import re
import secrets
from contextlib import closing

import pyodbc

from .data import ROOT

STATE = ROOT / ".retail-sql"
DATABASE = "RetailAnalytics"
READER = "retail_agent"


def init_passwords():
    STATE.mkdir(mode=0o700, exist_ok=True)
    for name in ("admin", "reader"):
        path = STATE / (name + ".env")
        if not path.exists():
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                key = "MSSQL_SA_PASSWORD" if name == "admin" else "RETAIL_READER_PASSWORD"
                f.write(f"{key}=Ra7!{secrets.token_hex(24)}\n")


def password(name):
    value = (STATE / (name + ".env")).read_text().strip().partition("=")[2]
    if not re.fullmatch(r"[a-zA-Z0-9!]{32,80}", value):
        raise ValueError(f"Invalid local {name} password file")
    return value


def connect(*, admin=False, master=False):
    user = "sa" if admin else READER
    pwd = password("admin" if admin else "reader")
    db = "master" if master else DATABASE
    connection = pyodbc.connect(
        "DRIVER={ODBC Driver 18 for SQL Server};SERVER=tcp:127.0.0.1,1433;"
        f"DATABASE={db};UID={user};PWD={pwd};Encrypt=yes;TrustServerCertificate=yes;",
        timeout=5, autocommit=master or not admin,
    )
    connection.timeout = 120 if admin else 15
    return closing(connection)


if __name__ == "__main__":
    init_passwords()
