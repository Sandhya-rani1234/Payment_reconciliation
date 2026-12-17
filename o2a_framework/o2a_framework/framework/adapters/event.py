"""EventAdapter: reads the latest validated event of a type for a case from the state store."""
from __future__ import annotations

from ..contracts import SourceSpec
from .base import Adapter, NotFound, register_adapter


@register_adapter("event")
class EventAdapter(Adapter):
    async def _call(self, spec: SourceSpec, params: dict, payload=None):
        repo = self.settings["repo"]
        evt = repo.latest_event(params["case_key"], spec.config["event_type"])
        if not evt:
            raise NotFound(f"no {spec.config['event_type']} event for {params['case_key']}")
        return evt, f"event:{evt['event_id']}", evt.get("document_version")
