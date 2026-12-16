"""DocumentAdapter: local folder of synthetic PDFs (optional SharePoint/Blob adapter later).
Returns page texts plus a document version (file content hash)."""
from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

from pypdf import PdfReader

from ..contracts import SourceSpec
from ..expr import render
from .base import Adapter, NotFound, register_adapter


@register_adapter("document")
class DocumentAdapter(Adapter):
    async def _call(self, spec: SourceSpec, params: dict, payload=None):
        folder = Path(spec.config.get("folder") or self.settings["document_root"])
        name = render(spec.config["filename"], {"p": params})
        path = folder / name

        def read():
            if not path.exists():
                raise NotFound(f"document {name} not found")
            raw = path.read_bytes()
            reader = PdfReader(str(path))
            pages = [{"page": i + 1, "text": p.extract_text() or ""} for i, p in enumerate(reader.pages)]
            version = "sha256:" + hashlib.sha256(raw).hexdigest()[:12]
            return {"document_type": spec.config.get("document_type"), "file": name,
                    "version": version, "pages": pages}, version

        data, version = await asyncio.to_thread(read)
        return data, f"file://{name}", version
