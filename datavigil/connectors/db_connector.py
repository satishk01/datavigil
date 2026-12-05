"""Database connector via SQLAlchemy.

Works with any SQLAlchemy-supported engine. Convenience builders are
provided for the v1 target databases; others work by passing a full
SQLAlchemy URL.

    postgres  -> postgresql+psycopg2://user:pass@host:port/db
    mysql     -> mysql+pymysql://user:pass@host:port/db
    sqlserver -> mssql+pyodbc://user:pass@host:port/db?driver=ODBC+Driver+17+for+SQL+Server
    oracle    -> oracle+oracledb://user:pass@host:port/?service_name=svc
    snowflake -> snowflake://user:pass@account/db/schema?warehouse=wh
    sqlite    -> sqlite:///path/to.db
"""
from __future__ import annotations

from typing import Optional
from urllib.parse import quote_plus

import pandas as pd
from sqlalchemy import create_engine, inspect, text

from .base import Connector


def _truthy(v) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes", "y", "on")


def _rds_iam_token(host: str, port: int, user: str, region: Optional[str]) -> str:
    """Generate an RDS IAM auth token (valid ~15 min) via boto3."""
    try:
        import boto3  # type: ignore
    except ImportError as e:
        raise RuntimeError(
            "boto3 is required for Aurora IAM authentication — pip install boto3") from e
    rds = boto3.client("rds", region_name=region or None)
    return rds.generate_db_auth_token(DBHostname=host, Port=port, DBUsername=user)

_DRIVERS = {
    "postgres": "postgresql+psycopg2",
    "postgresql": "postgresql+psycopg2",
    "aurora": "postgresql+psycopg2",            # Aurora PostgreSQL (RDS)
    "aurora-postgres": "postgresql+psycopg2",
    "aurora_postgres": "postgresql+psycopg2",
    "rds": "postgresql+psycopg2",
    "mysql": "mysql+pymysql",
    "mariadb": "mysql+pymysql",
    "sqlserver": "mssql+pyodbc",
    "mssql": "mssql+pyodbc",
    "oracle": "oracle+oracledb",
    "snowflake": "snowflake",
    "sqlite": "sqlite",
}

_AURORA = {"aurora", "aurora-postgres", "aurora_postgres", "rds"}


def build_url(
    dialect: str,
    *,
    host: str = "localhost",
    port: Optional[int] = None,
    user: str = "",
    password: str = "",
    database: str = "",
    extra: str = "",
) -> str:
    driver = _DRIVERS.get(dialect.lower(), dialect)
    if dialect.lower() == "sqlite":
        return f"sqlite:///{database}"
    auth = ""
    if user:
        auth = quote_plus(user)
        if password:
            auth += f":{quote_plus(password)}"
        auth += "@"
    netloc = host
    if port:
        netloc += f":{port}"
    url = f"{driver}://{auth}{netloc}/{database}"
    if extra:
        url += f"?{extra}"
    return url


class DBConnector(Connector):
    kind = "database"

    def __init__(self, url: str, schema: Optional[str] = None):
        self.url = url
        self.schema = schema
        self.engine = create_engine(url, pool_pre_ping=True)

    @classmethod
    def from_params(cls, dialect: str, **kwargs) -> "DBConnector":
        schema = kwargs.pop("schema", None)
        iam_auth = _truthy(kwargs.pop("iam_auth", False))
        region = kwargs.pop("region", None)

        if dialect.lower() in _AURORA:
            # Aurora PostgreSQL: default to SSL; optionally use IAM auth tokens.
            extra = kwargs.get("extra", "")
            if "sslmode" not in extra:
                kwargs["extra"] = (extra + "&" if extra else "") + "sslmode=require"
            if iam_auth:
                if kwargs.get("password"):
                    raise ValueError(
                        "IAM auth is enabled — leave the password empty; "
                        "a short-lived token is generated automatically.")
                kwargs["password"] = _rds_iam_token(
                    host=kwargs.get("host", "localhost"),
                    port=int(kwargs.get("port") or 5432),
                    user=kwargs.get("user", ""),
                    region=region,
                )
        return cls(build_url(dialect, **kwargs), schema=schema)

    def list_datasets(self) -> list[str]:
        insp = inspect(self.engine)
        tables = insp.get_table_names(schema=self.schema)
        try:
            tables += insp.get_view_names(schema=self.schema)
        except Exception:
            pass
        return sorted(set(tables))

    def _qualified(self, dataset: str) -> str:
        if self.schema and "." not in dataset:
            return f"{self.schema}.{dataset}"
        return dataset

    def load(self, dataset: str, limit: Optional[int] = None) -> pd.DataFrame:
        qualified = self._qualified(dataset)
        sql = f"SELECT * FROM {qualified}"
        if limit:
            # LIMIT syntax varies; SQLAlchemy can't rewrite a raw string, so
            # use pandas' chunk read as a portable cap.
            return next(pd.read_sql(text(sql), self.engine, chunksize=limit))
        return pd.read_sql(text(sql), self.engine)

    def row_count(self, dataset: str) -> Optional[int]:
        qualified = self._qualified(dataset)
        try:
            with self.engine.connect() as conn:
                r = conn.execute(text(f"SELECT COUNT(*) FROM {qualified}"))
                return int(r.scalar_one())
        except Exception:
            return None

    def query(self, sql: str) -> pd.DataFrame:
        """Run an arbitrary read query (used for custom-SQL rules)."""
        return pd.read_sql(text(sql), self.engine)

    def save(self, dataset: str, df: pd.DataFrame,
             mode: str = "append", keys: Optional[list] = None):
        """Write rows into a table — the ETL 'table' target mode.

        mode = append (insert) | replace (truncate+load) | fail | upsert.
        Upsert updates rows matching `keys` and inserts the rest, inside
        one transaction (delete-then-insert — portable across dialects)."""
        if mode == "upsert":
            return self._upsert(dataset, df, keys)
        if_exists = {"append": "append", "replace": "replace",
                     "fail": "fail"}.get(mode)
        if if_exists is None:
            raise ValueError(f"mode must be append|replace|fail, got {mode!r}")
        schema, _, table = dataset.rpartition(".")
        df.to_sql(table, self.engine, schema=schema or self.schema,
                  if_exists=if_exists, index=False)
        return len(df)

    def _upsert(self, dataset: str, df: pd.DataFrame,
                keys: Optional[list]) -> dict:
        if not keys:
            raise ValueError("upsert needs key columns (config keys=[...])")
        missing = [k for k in keys if k not in df.columns]
        if missing:
            raise ValueError(f"upsert key column(s) not in flow: {missing}")
        schema, _, table = dataset.rpartition(".")
        schema = schema or self.schema
        qualified = f'"{schema}"."{table}"' if schema else f'"{table}"'
        key_cols = ", ".join(f'"{k}"' for k in keys)
        n_in = len(df)

        with self.engine.begin() as cx:
            existing = pd.read_sql(
                text(f"SELECT {key_cols} FROM {qualified}"), cx)
            new_keys = {tuple(str(v) for v in row)
                        for row in df[keys].itertuples(index=False, name=None)}
            old_keys = {tuple(str(v) for v in row)
                        for row in existing[keys].itertuples(index=False, name=None)}
            # count input ROWS whose key already exists (not distinct keys):
            # accurate even when the flow itself carries duplicate keys
            flow_keys = [tuple(str(v) for v in row)
                         for row in df[keys].itertuples(index=False, name=None)]
            updated = sum(1 for k in flow_keys if k in old_keys)
            inserted = n_in - updated

            # delete the rows being updated, then insert the full flow
            if updated:
                rows = [row for row in df[keys].itertuples(index=False, name=None)
                        if tuple(str(v) for v in row) in old_keys]
                # dedupe key tuples — one delete per distinct key
                seen, uniq = set(), []
                for row in rows:
                    t = tuple(str(v) for v in row)
                    if t not in seen:
                        seen.add(t)
                        uniq.append(row)
                for chunk_start in range(0, len(uniq), 500):
                    chunk = uniq[chunk_start:chunk_start + 500]
                    clauses, params = [], {}
                    for i, row in enumerate(chunk):
                        parts = []
                        for j, k in enumerate(keys):
                            pname = f"p{i}_{j}"
                            v = row[j]
                            if pd.isna(v):
                                parts.append(f'"{k}" IS NULL')
                            else:
                                parts.append(f'"{k}" = :{pname}')
                                params[pname] = v.item() if hasattr(v, "item") else v
                        clauses.append("(" + " AND ".join(parts) + ")")
                    cx.execute(
                        text(f"DELETE FROM {qualified} WHERE "
                             + " OR ".join(clauses)), params)
        df.to_sql(table, self.engine, schema=schema,
                  if_exists="append", index=False)
        return {"rows": n_in, "inserted": inserted, "updated": updated}

    def close(self) -> None:
        self.engine.dispose()
