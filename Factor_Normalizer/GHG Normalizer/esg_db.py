"""
esgdb access for the factor normalizer (same approach as SECR_Python/secr/db.py):
PyMySQL, autocommit, parameterised SQL, chunked executemany inserts, stored
procedures called with callproc and their OUT values read from @_<proc>_<n>,
and MySQL named locks so two loads of the same staging table never overlap.
"""
import contextlib
import re

from ghg_logging import get_logger

logger = get_logger(__name__)

DB_CONNECTION_KEYS = ("host", "user", "password")
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def _quote_ident(name: str) -> str:
    if not _IDENTIFIER.match(name):
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return f"`{name}`"


def missing_connection_keys(db_connection) -> list:
    if not isinstance(db_connection, dict):
        return list(DB_CONNECTION_KEYS)
    return [k for k in DB_CONNECTION_KEYS if not db_connection.get(k)]


def connect(db_connection: dict):
    """
    Open a connection. db_connection: host, user, password (required); port
    (default 3306), database (default "esgdb"), connect_timeout (default 30 s).
    """
    import pymysql
    from pymysql.cursors import DictCursor

    # host / database / user only: never log the password
    logger.debug("Connecting to %s:%s/%s as %s", db_connection["host"], db_connection.get("port", 3306),
                 db_connection.get("database", "esgdb"), db_connection["user"])
    return pymysql.connect(
        host=db_connection["host"],
        port=int(db_connection.get("port", 3306)),
        user=db_connection["user"],
        password=db_connection["password"],
        database=db_connection.get("database", "esgdb"),
        charset="utf8mb4",
        autocommit=True,
        connect_timeout=int(db_connection.get("connect_timeout", 30)),
        cursorclass=DictCursor,
    )


def query(conn, sql: str, params=None) -> list:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def delete_staging_rows(conn, table: str, session_id: str) -> int:
    """Remove rows an earlier run left in the staging table for this SessionId."""
    with conn.cursor() as cur:
        deleted = cur.execute(f"DELETE FROM {_quote_ident(table)} WHERE `SessionId` = %s", (session_id,))
    logger.debug("%s: deleted %d earlier row(s) for SessionId %s", table, deleted, session_id)
    return deleted


def bulk_insert(conn, table: str, columns, rows, chunk_size: int = 1000) -> int:
    cols = ", ".join(_quote_ident(c) for c in columns)
    marks = ", ".join(["%s"] * len(columns))
    sql = f"INSERT INTO {_quote_ident(table)} ({cols}) VALUES ({marks})"
    total = 0
    with conn.cursor() as cur:
        for start in range(0, len(rows), chunk_size):
            chunk = rows[start:start + chunk_size]
            cur.executemany(sql, chunk)
            total += len(chunk)
            logger.debug("%s: inserted %d / %d row(s)", table, total, len(rows))
    return total


def call_proc(conn, name: str, in_args, n_out: int = 1) -> list:
    """Call a stored procedure with IN args followed by n_out OUT args; return the OUT values."""
    _quote_ident(name)
    logger.info("Calling procedure %s%s", name, tuple(in_args))
    with conn.cursor() as cur:
        cur.callproc(name, list(in_args) + [None] * n_out)
        while cur.nextset():
            pass
        if not n_out:
            return []
        first = len(in_args)
        cur.execute("SELECT " + ", ".join(f"@_{name}_{i} AS o{i}" for i in range(first, first + n_out)))
        row = cur.fetchone() or {}
        return [row.get(f"o{i}") for i in range(first, first + n_out)]


@contextlib.contextmanager
def named_lock(conn, name: str, timeout_seconds: int):
    """MySQL GET_LOCK: one holder at a time across processes and machines."""
    logger.debug("Waiting for DB lock '%s' (timeout %ss)", name, timeout_seconds)
    got = query(conn, "SELECT GET_LOCK(%s, %s) AS got", (name, int(timeout_seconds)))
    if not got or got[0].get("got") != 1:
        logger.error("Could not get DB lock '%s' within %ss", name, timeout_seconds)
        raise TimeoutError(f"Could not get DB lock '{name}' within {timeout_seconds}s")
    logger.debug("Acquired DB lock '%s'", name)
    try:
        yield
    finally:
        try:
            query(conn, "SELECT RELEASE_LOCK(%s) AS released", (name,))
            logger.debug("Released DB lock '%s'", name)
        except Exception as exc:
            logger.warning("Could not release DB lock '%s': %s", name, exc)


PREVIOUS_FACTORS_SQL = (
    "SELECT s.`Name` AS `Scope`, f.`CategoryGroup` AS `Category Group`, f.`CategoryName` AS `Category Name`, "
    "f.`SubCategory` AS `Sub-Category`, f.`Units`, f.`UniqueReference` AS `Unique Reference` "
    "FROM `GHGEmissionFactor` f LEFT JOIN `RefEmissionScope` s ON s.`ScopeId` = f.`ScopeId` "
    "WHERE f.`FactorYear` = %s AND f.`IsDeleted` = 0"
)
PREVIOUS_FACTOR_COLUMNS = ["Scope", "Category Group", "Category Name", "Sub-Category", "Units", "Unique Reference"]


def read_previous_year_factors(db_connection: dict, factor_year: int, previous_factor_year=None) -> tuple:
    """
    The factors already in GHGEmissionFactor for the year before factor_year:
    previous_factor_year if given, else the latest FactorYear below factor_year.
    Returns (previous year or None, DataFrame with the transformed-CSV column names).
    """
    import pandas as pd

    conn = connect(db_connection)
    try:
        year = previous_factor_year
        if not year:
            rows = query(conn, "SELECT MAX(`FactorYear`) AS y FROM `GHGEmissionFactor` "
                               "WHERE `FactorYear` < %s AND `IsDeleted` = 0", (int(factor_year),))
            year = rows[0]["y"] if rows else None
        if not year:
            logger.info("No GHGEmissionFactor rows before FactorYear %s", factor_year)
            return None, pd.DataFrame(columns=PREVIOUS_FACTOR_COLUMNS)
        rows = query(conn, PREVIOUS_FACTORS_SQL, (int(year),))
        logger.info("Read %d factor row(s) for FactorYear %s from GHGEmissionFactor", len(rows), year)
        return int(year), pd.DataFrame(rows, columns=PREVIOUS_FACTOR_COLUMNS)
    finally:
        conn.close()
