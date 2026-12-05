"""S3 connector — objects in a bucket/prefix as datasets.

Registration params (all except `bucket` optional):

  bucket            bucket name — or pass ``path``/``url`` as s3://bucket/prefix
  prefix            folder-like prefix inside the bucket (e.g. "landing/")
  region            AWS region (default: SDK chain / us-east-1)
  endpoint_url      custom endpoint for S3-compatible stores
                    (MinIO, LocalStack, moto server)
  aws_access_key_id / aws_secret_access_key / aws_session_token
                    explicit credentials — otherwise the standard AWS
                    chain is used (env vars, ~/.aws, instance/profile role).
                    Values may be "${ENV_VAR}" references, which the
                    service resolves at connect time.
  options           reader options, same vocabulary as the file connector
                    (sep, encoding, header, names, sheet, ...)

Datasets are object keys relative to the prefix. Excel workbooks expose
each sheet as ``key::sheet`` like the file connector. Writes (ETL target)
support CSV/TSV, Parquet and JSON/NDJSON with append|replace|fail.
"""
from __future__ import annotations

import csv
import io
from typing import Optional

import pandas as pd

from .base import Connector
from .file_connector import _OPT_KEYS

_CSV = {".csv"}
_TSV = {".tsv", ".tab"}
_DELIMITED = {".txt", ".dat", ".csv", ".tsv", ".tab"}
_EXCEL = {".xlsx", ".xls", ".xlsm"}
_PARQUET = {".parquet", ".pq"}
_JSON = {".json"}
_NDJSON = {".jsonl", ".ndjson"}
_SUPPORTED = (_CSV | _TSV | {".txt", ".dat"} | _EXCEL | _PARQUET
              | _JSON | _NDJSON)


def _suffix(key: str) -> str:
    return "." + key.rsplit(".", 1)[-1].lower() if "." in key else ""


class S3Connector(Connector):
    kind = "s3"

    def __init__(self, bucket: Optional[str] = None,
                 prefix: str = "",
                 region: Optional[str] = None,
                 endpoint_url: Optional[str] = None,
                 aws_access_key_id: Optional[str] = None,
                 aws_secret_access_key: Optional[str] = None,
                 aws_session_token: Optional[str] = None,
                 path: Optional[str] = None, url: Optional[str] = None,
                 options: Optional[dict] = None, **opts):
        try:
            import boto3  # type: ignore
        except ImportError as e:
            raise RuntimeError(
                "boto3 is required for S3 sources — pip install boto3") from e

        # accept s3://bucket/prefix as a single value too
        s3url = path or url
        if s3url:
            if not s3url.startswith("s3://"):
                raise ValueError(f"S3 path must start with s3:// — got {s3url!r}")
            rest = s3url[5:]
            bkt, _, pfx = rest.partition("/")
            bucket = bucket or bkt
            prefix = prefix or pfx
        if not bucket:
            raise ValueError("S3 source needs a bucket (or s3://bucket/prefix path)")
        self.bucket = bucket
        self.prefix = prefix.lstrip("/")
        if self.prefix and not self.prefix.endswith("/"):
            self.prefix += "/"

        kw: dict = {}
        if region:
            kw["region_name"] = region
        if endpoint_url:
            kw["endpoint_url"] = endpoint_url
        if aws_access_key_id:
            kw["aws_access_key_id"] = aws_access_key_id
        if aws_secret_access_key:
            kw["aws_secret_access_key"] = aws_secret_access_key
        if aws_session_token:
            kw["aws_session_token"] = aws_session_token
        self.client = boto3.client("s3", **kw)

        merged = dict(options or {})
        merged.update(opts)
        self.options = {k: v for k, v in merged.items()
                        if k in _OPT_KEYS and v is not None}

        # prove the bucket is reachable up front (mirrors file/db registration)
        self.client.head_bucket(Bucket=self.bucket)

    # -- keys ---------------------------------------------------------------
    def _key(self, dataset: str) -> str:
        name = dataset.split("::", 1)[0]
        if name.startswith("s3://"):
            rest = name[5:]
            return rest.split("/", 1)[-1] if "/" in rest else ""
        if self.prefix and not name.startswith(self.prefix):
            return self.prefix + name
        return name

    def _rel(self, key: str) -> str:
        if self.prefix and key.startswith(self.prefix):
            return key[len(self.prefix):]
        return key

    def _keys(self) -> list[str]:
        keys: list[str] = []
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=self.prefix):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if key.endswith("/"):
                    continue
                if _suffix(key) in _SUPPORTED:
                    keys.append(key)
        return sorted(keys)

    def _exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def _bytes(self, key: str) -> bytes:
        resp = self.client.get_object(Bucket=self.bucket, Key=key)
        return resp["Body"].read()

    # -- discovery -----------------------------------------------------------
    def list_datasets(self) -> list[str]:
        out: list[str] = []
        for key in self._keys():
            rel = self._rel(key)
            if _suffix(key) in _EXCEL:
                try:
                    xl = pd.ExcelFile(io.BytesIO(self._bytes(key)))
                    out.extend(f"{rel}::{sheet}" for sheet in xl.sheet_names)
                    continue
                except Exception:
                    pass
            out.append(rel)
        return out

    # -- parsing (same vocabulary as FileConnector, over bytes) ---------------
    def _delim_kwargs(self, suffix: str) -> dict:
        o = self.options
        kw: dict = {"low_memory": False}
        sep = o.get("sep", o.get("delimiter"))
        if sep is not None:
            kw["sep"] = sep
        elif suffix in _TSV:
            kw["sep"] = "\t"
        elif suffix in {".txt", ".dat"}:
            kw.update(sep=None, engine="python")
        if o.get("encoding"):
            kw["encoding"] = o["encoding"]
        if "header" in o:
            h = o["header"]
            if h in (False, "false", "none"):
                kw["header"] = None
            elif h in (True, "true"):
                kw["header"] = 0
            else:
                kw["header"] = int(h)
        if o.get("skiprows"):
            kw["skiprows"] = o["skiprows"]
        if o.get("names"):
            kw["names"] = o["names"]
            kw.setdefault("header", None)
        for k in ("na_values", "thousands", "decimal", "quotechar", "comment"):
            if k in o:
                kw[k] = o[k]
        if o.get("dtype") in ("str", str):
            kw["dtype"] = str
        return kw

    def _sniff_delimiter(self, raw: bytes) -> Optional[str]:
        try:
            sample = raw[:8192].decode(self.options.get("encoding", "utf-8"),
                                       errors="replace")
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|:")
            return dialect.delimiter
        except Exception:
            return None

    def load(self, dataset: str, limit: Optional[int] = None) -> pd.DataFrame:
        sheet = None
        name = dataset
        if "::" in dataset:
            name, sheet = dataset.split("::", 1)
        key = self._key(name)
        suffix = _suffix(key)
        raw = self._bytes(key)
        bio = io.BytesIO(raw)
        o = self.options

        if suffix in _EXCEL:
            df = pd.read_excel(bio, sheet_name=o.get("sheet", sheet or 0),
                               nrows=limit)
        elif suffix in _PARQUET:
            df = pd.read_parquet(bio)
            if limit:
                df = df.head(limit)
        elif suffix in _JSON | _NDJSON:
            lines = bool(o.get("json_lines")) or suffix in _NDJSON
            try:
                df = pd.read_json(bio, lines=lines)
            except ValueError:
                df = pd.read_json(io.BytesIO(raw), lines=not lines)
            if limit:
                df = df.head(limit)
        elif suffix in _DELIMITED:
            kw = self._delim_kwargs(suffix)
            if suffix in {".txt", ".dat"} and kw.get("sep") is None:
                sniffed = self._sniff_delimiter(raw)
                if sniffed:
                    kw.pop("engine", None)
                    kw["sep"] = sniffed
            df = pd.read_csv(bio, nrows=limit, **kw)
        else:
            raise ValueError(f"Unsupported file type: {suffix}")
        return df

    def row_count(self, dataset: str) -> Optional[int]:
        key = self._key(dataset)
        suffix = _suffix(key)
        try:
            raw = self._bytes(key)
            if suffix in _NDJSON or (suffix in _JSON
                                     and self.options.get("json_lines")):
                return sum(1 for line in raw.splitlines() if line.strip())
            if suffix in _DELIMITED:
                header = self.options.get("header", True)
                offset = 0 if header in (False, "false", "none", None) else 1
                return max(0, len(raw.splitlines()) - offset)
        except Exception:
            return None
        return None

    # -- writes (ETL target) --------------------------------------------------
    def save(self, dataset: str, df: pd.DataFrame,
             mode: str = "append", keys: Optional[list] = None):
        if mode == "upsert":
            if not keys:
                raise ValueError("upsert needs key columns (config keys=[...])")
            missing = [k for k in keys if k not in df.columns]
            if missing:
                raise ValueError(f"upsert key column(s) not in flow: {missing}")
            key = self._key(dataset)
            n_in = len(df)
            new_keys = {tuple(str(v) for v in row)
                        for row in df[keys].itertuples(index=False, name=None)}
            inserted, updated = n_in, 0
            if self._exists(key):
                old = self.load(dataset)
                old_keys = {tuple(str(v) for v in row)
                            for row in old[keys].itertuples(index=False, name=None)}
                flow_keys = [tuple(str(v) for v in row)
                             for row in df[keys].itertuples(index=False, name=None)]
                updated = sum(1 for k in flow_keys if k in old_keys)
                inserted = n_in - updated
                keep = ~pd.Series(
                    [tuple(str(v) for v in row) in new_keys
                     for row in old[keys].itertuples(index=False, name=None)],
                    index=old.index)
                df = pd.concat([old[keep], df], ignore_index=True)
            self.save(dataset, df, mode="replace")
            return {"rows": n_in, "inserted": inserted, "updated": updated}
        key = self._key(dataset)
        suffix = _suffix(key)
        if mode not in ("append", "replace", "fail"):
            raise ValueError(f"mode must be append|replace|fail, got {mode!r}")
        exists = self._exists(key)
        if mode == "fail" and exists:
            raise FileExistsError(f"Target exists: s3://{self.bucket}/{key}")
        if suffix not in _DELIMITED | _PARQUET | _JSON | _NDJSON:
            raise ValueError(
                f"Cannot write {suffix or 'extensionless'} datasets "
                "— S3 targets support CSV/TSV/Parquet/JSON")

        rows = len(df)
        if mode == "append" and exists:
            old = self.load(dataset)
            df = pd.concat([old, df], ignore_index=True)

        buf = io.BytesIO()
        if suffix in _PARQUET:
            df.to_parquet(buf, index=False)
        elif suffix in _JSON | _NDJSON:
            lines = suffix in _NDJSON or bool(self.options.get("json_lines"))
            buf.write(df.to_json(orient="records", lines=lines).encode("utf-8"))
        else:
            sep = self.options.get("sep") or self.options.get("delimiter") \
                or ("\t" if suffix in _TSV else ",")
            buf.write(df.to_csv(sep=sep, index=False).encode("utf-8"))
        self.client.put_object(Bucket=self.bucket, Key=key, Body=buf.getvalue())
        return rows

    def close(self) -> None:
        pass
