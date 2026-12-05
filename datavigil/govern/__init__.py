"""Data governance: catalog, sensitivity classification, lineage, glossary.

- classify : per-column sensitivity detection (PII / financial / credential)
- catalog  : persisted dataset registry — owner, steward, tier, tags,
             column classifications
- lineage  : dataset + column-level edge graph with impact analysis;
             reconcile mappings auto-harvest into edges
- glossary : business terms mapped to columns
"""
from .classify import classify_dataset, classify_name, dataset_level  # noqa: F401
from .catalog import (list_entries, get_entry, ensure_entry,          # noqa: F401
                      update_entry, enrich_entry, node_id)
from .lineage import (load_edges, add_edge, remove_edge, graph,        # noqa: F401
                      upstream, downstream, impact, column_lineage,
                      sync_mapping_edge, remove_edges_for_job)
from .glossary import list_terms, set_term, delete_term               # noqa: F401
