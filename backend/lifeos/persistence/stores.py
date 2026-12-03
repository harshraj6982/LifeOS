"""Row stores: the thin storage layer under the repository.

Neither store exposes a delete method. Append-only tables reject ``upsert``
(no UPDATE), so mutation of Audit_Records, Execution_Events, Plan_Versions,
Artifact versions and Verification_Records is impossible through this API.
"""

from __future__ import annotations

import copy
import json
from typing import Any, Protocol

from lifeos.persistence.tables import TABLES, TableSpec

Row = dict[str, Any]


class DuplicateKeyError(Exception):
    """INSERT hit an existing primary key."""


class AppendOnlyViolation(Exception):
    """Attempted UPDATE (or overwrite) of an append-only table."""


class RowStore(Protocol):
    def insert(self, table: str, row: Row) -> Row: ...
    def upsert(self, table: str, row: Row) -> None: ...
    def get(self, table: str, key: tuple) -> Row | None: ...
    def select(
        self,
        table: str,
        where: dict[str, Any] | None = None,
        order_by: tuple[str, ...] = (),
    ) -> list[Row]: ...


def _spec(table: str) -> TableSpec:
    try:
        return TABLES[table]
    except KeyError:
        raise ValueError(f"unknown table {table!r}") from None


def _check_columns(spec: TableSpec, names) -> None:
    unknown = set(names) - set(spec.columns) - {"seq"}
    if unknown:
        raise ValueError(f"unknown columns for {spec.name}: {sorted(unknown)}")


class InMemoryRowStore:
    """Dict-backed store with the same semantics as the PostgreSQL schema."""

    def __init__(self) -> None:
        self._data: dict[str, dict[tuple, Row]] = {n: {} for n in TABLES}
        self._seq = 0

    def _key(self, spec: TableSpec, row: Row) -> tuple:
        return tuple(row[c] for c in spec.primary_key)

    def insert(self, table: str, row: Row) -> Row:
        spec = _spec(table)
        _check_columns(spec, row)
        missing = set(spec.columns) - set(row)
        if missing:
            raise ValueError(f"missing columns for {table}: {sorted(missing)}")
        key = self._key(spec, row)
        if key in self._data[table]:
            raise DuplicateKeyError(f"{table}{key}")
        stored = copy.deepcopy(row)
        if spec.has_seq:
            self._seq += 1
            stored["seq"] = self._seq
        self._data[table][key] = stored
        return copy.deepcopy(stored)

    def upsert(self, table: str, row: Row) -> None:
        spec = _spec(table)
        if spec.append_only:
            raise AppendOnlyViolation(f"{table} is append-only")
        _check_columns(spec, row)
        missing = set(spec.columns) - set(row)
        if missing:
            raise ValueError(f"missing columns for {table}: {sorted(missing)}")
        self._data[table][self._key(spec, row)] = copy.deepcopy(row)

    def get(self, table: str, key: tuple) -> Row | None:
        _spec(table)
        row = self._data[table].get(tuple(key))
        return copy.deepcopy(row) if row is not None else None

    def select(self, table, where=None, order_by=()):
        spec = _spec(table)
        where = where or {}
        _check_columns(spec, list(where) + list(order_by))
        rows = [r for r in self._data[table].values() if all(r.get(k) == v for k, v in where.items())]
        for col in reversed(order_by):
            rows.sort(key=lambda r, c=col: (r.get(c) is None, r.get(c)))
        return copy.deepcopy(rows)


class PostgresRowStore:
    """psycopg 3 store. Pass an open ``psycopg.Connection`` (autocommit or not;
    each write commits). Connect as the ``lifeos_app`` role so database grants
    enforce append-only tables as well."""

    def __init__(self, conn) -> None:
        self._conn = conn

    @classmethod
    def connect(cls, dsn: str) -> "PostgresRowStore":
        import psycopg
        from psycopg.rows import dict_row

        return cls(psycopg.connect(dsn, row_factory=dict_row))

    def close(self) -> None:
        self._conn.close()

    @staticmethod
    def _adapt(row: Row) -> Row:
        from psycopg.types.json import Jsonb

        return {k: Jsonb(v) if k == "payload" else v for k, v in row.items()}

    @staticmethod
    def _load(row: Row) -> Row:
        out = dict(row)
        if isinstance(out.get("payload"), str):
            out["payload"] = json.loads(out["payload"])
        return out

    def _execute(self, sql: str, params: tuple = (), fetch: bool = False):
        try:
            with self._conn.cursor() as cur:
                cur.execute(sql, params)
                result = cur.fetchall() if fetch else None
            self._conn.commit()
            return result
        except Exception:
            self._conn.rollback()
            raise

    def insert(self, table: str, row: Row) -> Row:
        import psycopg.errors

        spec = _spec(table)
        _check_columns(spec, row)
        cols = list(row)
        sql = (
            f"INSERT INTO {table} ({', '.join(cols)}) "
            f"VALUES ({', '.join(['%s'] * len(cols))}) RETURNING *"
        )
        try:
            rows = self._execute(sql, tuple(self._adapt(row).values()), fetch=True)
        except psycopg.errors.UniqueViolation as exc:
            raise DuplicateKeyError(str(exc)) from exc
        return self._load(rows[0])

    def upsert(self, table: str, row: Row) -> None:
        spec = _spec(table)
        if spec.append_only:
            raise AppendOnlyViolation(f"{table} is append-only")
        _check_columns(spec, row)
        cols = list(row)
        updates = [c for c in cols if c not in spec.primary_key]
        sql = (
            f"INSERT INTO {table} ({', '.join(cols)}) "
            f"VALUES ({', '.join(['%s'] * len(cols))}) "
            f"ON CONFLICT ({', '.join(spec.primary_key)}) DO UPDATE SET "
            + ", ".join(f"{c} = EXCLUDED.{c}" for c in updates)
        )
        self._execute(sql, tuple(self._adapt(row).values()))

    def get(self, table: str, key: tuple) -> Row | None:
        spec = _spec(table)
        where = " AND ".join(f"{c} = %s" for c in spec.primary_key)
        rows = self._execute(f"SELECT * FROM {table} WHERE {where}", tuple(key), fetch=True)
        return self._load(rows[0]) if rows else None

    def select(self, table, where=None, order_by=()):
        spec = _spec(table)
        where = where or {}
        _check_columns(spec, list(where) + list(order_by))
        clauses, params = [], []
        for col, val in where.items():
            if val is None:
                clauses.append(f"{col} IS NULL")
            else:
                clauses.append(f"{col} = %s")
                params.append(val)
        sql = f"SELECT * FROM {table}"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        if order_by:
            sql += " ORDER BY " + ", ".join(order_by)
        return [self._load(r) for r in self._execute(sql, tuple(params), fetch=True)]
