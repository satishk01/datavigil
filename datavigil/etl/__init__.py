"""Visual ETL designer — pipeline DAGs of typed components.

- components : the transformation palette (Informatica-style:
  source, target, expression, filter, lookup, joiner, union, router,
  aggregator, sorter, rank, sequence, dedup, pivot, unpivot, select)
- engine     : DAG validation-by-execution, preview, run, pseudocode
- store      : pipelines persisted under {app_dir}/etl/
"""
from .components import COMPONENTS, component_catalog                # noqa: F401
from .engine import (topo_order, validate, preview, run_pipeline,    # noqa: F401
                     pseudocode)
from .store import (list_pipelines, load_pipeline, save_pipeline,    # noqa: F401
                    delete_pipeline)
