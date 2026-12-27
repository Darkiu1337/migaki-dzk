"""Extensible metadata provider framework for Migaki's game catalog."""
from .base import MetadataProvider, ProviderCapabilities, ProviderError
from .registry import (
    PROVIDERS,
    get_provider,
    list_providers,
    lookup_ref,
    match_ref,
    search_providers,
)

__all__ = [
    "MetadataProvider",
    "ProviderCapabilities",
    "ProviderError",
    "PROVIDERS",
    "get_provider",
    "list_providers",
    "lookup_ref",
    "match_ref",
    "search_providers",
]
