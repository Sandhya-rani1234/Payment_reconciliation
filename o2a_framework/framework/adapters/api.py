"""APIAdapter: HTTPX client. Base URLs come from settings; tests/demo bind an in-process
ASGI mock (labeled source_mode=mock), production binds a real base URL."""
from __future__ import annotations

import httpx

from ..contracts import SourceSpec
from ..expr import render
from .base import Adapter, NotFound, TransientError, register_adapter


@register_adapter("api")
class APIAdapter(Adapter):
    def _client(self, service: str) -> httpx.AsyncClient:
        svc = self.settings["services"][service]
        if "asgi_app" in svc:
            return httpx.AsyncClient(transport=httpx.ASGITransport(app=svc["asgi_app"]),
                                     base_url="http://mock.local", timeout=svc.get("timeout_s", 5))
        return httpx.AsyncClient(base_url=svc["base_url"], timeout=svc.get("timeout_s", 5),
                                 headers=svc.get("headers", {}))

    async def _call(self, spec: SourceSpec, params: dict, payload=None):
        cfg = spec.config
        path = render(cfg["path"], {"p": params})
        method = cfg.get("method", "GET").upper()
        async with self._client(cfg["service"]) as client:
            try:
                resp = await client.request(method, path, json=payload if method != "GET" else None,
                                            headers={"Idempotency-Key": params.get("idempotency_key", "")} if params.get("idempotency_key") else None)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                raise TransientError(str(e))
        if resp.status_code == 404:
            raise NotFound(f"{method} {path} -> 404")
        if resp.status_code >= 500 or resp.status_code == 429:
            raise TransientError(f"{method} {path} -> {resp.status_code}")
        if resp.status_code >= 400:
            raise ValueError(f"{method} {path} -> {resp.status_code}: {resp.text[:200]}")
        data = resp.json()
        return data, f"{cfg['service']}:{method} {path}", resp.headers.get("ETag")
