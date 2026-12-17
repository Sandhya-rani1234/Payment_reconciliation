"""DBAdapter: read-only SQL against PostgreSQL (prod-like) or SQLite fixtures (local)."""
from __future__ import annotations

import asyncio

from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from ..contracts import SourceSpec
from .base import Adapter, DuplicateRecords, NotFound, TransientError, register_adapter

_ENGINES: dict[str, object] = {}


@register_adapter("db")
class DBAdapter(Adapter):
    def _engine(self, url: str):
        if url not in _ENGINES:
            _ENGINES[url] = create_engine(url, future=True)
        return _ENGINES[url]

    async def _call(self, spec: SourceSpec, params: dict, payload=None):
        query = spec.config["query"].strip()
        if not query.lower().startswith("select"):
            raise PermissionError("DBAdapter is read-only (SELECT only)")
        url = spec.config.get("url") or self.settings["sor_db_url"]
        mode = spec.config.get("mode", "one")

        def run():
            try:
                with self._engine(url).connect() as conn:
                    return [dict(r._mapping) for r in conn.execute(text(query), params)]
            except OperationalError as e:
                raise TransientError(str(e.orig))

        rows = await asyncio.to_thread(run)
        locator = f"{spec.config.get('table', 'db')}?{'&'.join(f'{k}={v}' for k, v in params.items())}"
        if mode == "many":
            return rows, locator, None
        if not rows:
            raise NotFound(f"no row in {spec.config.get('table', 'db')} for {params}")
        if len(rows) > 1:
            raise DuplicateRecords(f"{len(rows)} rows for {params}")
        vcol = spec.config.get("version_column")
        version = str(rows[0][vcol]) if vcol and rows[0].get(vcol) is not None else None
        return rows[0], locator, version
