"""Adapter contract: SourceSpec + fetch() -> AdapterResponse, with bounded retries for
transient errors and a normalized error envelope. Business "not found" is not an outage."""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from ..contracts import ErrorEnvelope, EvidenceRef, FailureCode, SourceSpec

ADAPTERS: dict[str, type["Adapter"]] = {}


def register_adapter(kind: str):
    def deco(cls):
        ADAPTERS[kind] = cls
        cls.kind = kind
        return cls
    return deco


class TransientError(Exception):
    """Timeouts, connection failures, 5xx, locked DB: retried at most `max_retries` times."""


class NotFound(Exception):
    pass


class DuplicateRecords(Exception):
    """More rows than the source contract allows: a business data-quality finding."""


@dataclass
class AdapterResponse:
    status: str                         # OK | NOT_FOUND | ERROR
    data: Any = None
    evidence: Optional[EvidenceRef] = None
    error: Optional[ErrorEnvelope] = None
    attempts: int = 1
    source_mode: str = "mock"


def content_hash(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:16]


class Adapter:
    kind = "base"

    def __init__(self, settings: dict):
        self.settings = settings

    async def _call(self, spec: SourceSpec, params: dict, payload: Any = None) -> tuple[Any, str, Optional[str]]:
        """Return (data, locator, version). Raise NotFound or TransientError."""
        raise NotImplementedError

    async def fetch(self, spec: SourceSpec, params: dict, correlation_id: str, payload: Any = None) -> AdapterResponse:
        attempts = 0
        last: Optional[str] = None
        while attempts <= spec.max_retries:
            attempts += 1
            try:
                data, locator, version = await asyncio.wait_for(self._call(spec, params, payload), spec.timeout_s)
                ev = EvidenceRef(ref_id=f"{correlation_id}:{spec.alias}:{int(time.time()*1000)}",
                                 source=spec.alias, locator=locator, version=version,
                                 content_hash=content_hash(data))
                return AdapterResponse("OK", data, ev, attempts=attempts,
                                       source_mode=self.settings.get("source_mode", "mock"))
            except NotFound as e:
                return AdapterResponse("NOT_FOUND", error=ErrorEnvelope(
                    code=FailureCode.SOURCE_NOT_FOUND, message=str(e) or "record not found",
                    source=spec.alias), attempts=attempts)
            except DuplicateRecords as e:
                return AdapterResponse("ERROR", error=ErrorEnvelope(
                    code=FailureCode.DUPLICATE_RECORDS, message=str(e), source=spec.alias), attempts=attempts)
            except (TransientError, asyncio.TimeoutError) as e:
                last = f"{type(e).__name__}: {e}"
                if attempts <= spec.max_retries:
                    await asyncio.sleep(self.settings.get("retry_backoff_s", 0.05) * attempts)
            except Exception as e:  # non-transient technical failure: no retry
                return AdapterResponse("ERROR", error=ErrorEnvelope(
                    code=FailureCode.DEPENDENCY_UNAVAILABLE, message=f"{type(e).__name__}: {e}",
                    source=spec.alias), attempts=attempts)
        return AdapterResponse("ERROR", error=ErrorEnvelope(
            code=FailureCode.DEPENDENCY_UNAVAILABLE, message=last or "unavailable", source=spec.alias,
            retryable=True, attempts=attempts), attempts=attempts)
