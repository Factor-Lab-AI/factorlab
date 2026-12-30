"""Public collector v1 entry points. No plugin loads on import."""
from .schema import CollectorError, preview_collector
from .store import get_collector, list_collectors, save_collector
from .transactions import collector_database, stage_collector, discard_staged_collector
from .runner import collect_source, collection_rows

__all__ = [
    "CollectorError", "preview_collector", "get_collector", "list_collectors",
    "collector_database", "stage_collector", "discard_staged_collector", "save_collector", "collect_source", "collection_rows",
]
