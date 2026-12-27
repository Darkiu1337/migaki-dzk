"""Central metadata provider registry for Migaki."""
from __future__ import annotations

from .base import MetadataProvider, ProviderError
from .dlsite import DlsiteProvider
from .f95zone import F95zoneProvider
from .kimochi import KimochiProvider
from .ryuugames import RyuugamesProvider
from .vndb import VndbProvider

PROVIDERS: dict[str, MetadataProvider] = {
    "vndb": VndbProvider(),
    "dlsite": DlsiteProvider(),
    "ryuugames": RyuugamesProvider(),
    "kimochi": KimochiProvider(),
    "f95zone": F95zoneProvider(),
}


def list_providers() -> list[dict]:
    return [p.describe() for p in PROVIDERS.values()]


def get_provider(provider_id: str) -> MetadataProvider | None:
    return PROVIDERS.get(str(provider_id or "").strip().lower())


def match_ref(ref: str) -> MetadataProvider | None:
    raw = str(ref or "").strip()
    if not raw:
        return None
    for p in PROVIDERS.values():
        if p.match_ref(raw):
            return p
    return None


def search_providers(query: str, provider_ids: list[str] | None = None, limit: int = 8) -> dict:
    q = str(query or "").strip()
    if not q:
        return {"results": [], "errors": {}}
    selected = [
        str(pid).strip().lower()
        for pid in (provider_ids or list(PROVIDERS.keys()))
        if str(pid).strip().lower() in PROVIDERS
    ]
    results: list[dict] = []
    errors: dict[str, str] = {}
    for pid in selected:
        prov = PROVIDERS[pid]
        if not prov.capabilities.can_search:
            continue
        try:
            hits = prov.search(q, limit=limit)
            results.extend(hits)
        except ProviderError as exc:
            errors[pid] = str(exc)
        except Exception as exc:
            errors[pid] = f"Unexpected error: {exc}"
    return {"results": results, "errors": errors}


def lookup_ref(ref: str, provider_id: str = "") -> dict:
    raw = str(ref or "").strip()
    if not raw:
        return {"results": [], "errors": {"lookup": "Empty URL or ID."}}
    prov = get_provider(provider_id) if provider_id else match_ref(raw)
    if prov is None:
        return {
            "results": [],
            "errors": {"lookup": "Could not recognize provider from this URL or ID."},
        }
    try:
        item = prov.lookup(raw)
        return {"results": [item] if item else [], "errors": {}}
    except ProviderError as exc:
        return {"results": [], "errors": {prov.id: str(exc)}}
    except Exception as exc:
        return {"results": [], "errors": {prov.id: f"Unexpected error: {exc}"}}
