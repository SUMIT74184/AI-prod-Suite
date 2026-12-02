"""
workflow_engine
===============
Runs user-defined workflows: a DAG of blocks (trigger, AI, HTTP, output)
saved from the canvas in the Workflow module.

    schema.py      the definition format (pydantic)
    templating.py  {{trigger.x}} / {{steps.<id>.output.y}} resolution
    registry.py    block base class and catalog
    blocks/        the block implementations
    validator.py   graph and config checks, run at publish and before a run
    store.py       all SQL for workflows, versions, runs, steps, events, files
    executor.py    one run: ready-set scheduling, retries, timeouts, cancel
    worker.py      claims queued runs, holds leases, recovers crashed runs

See workflow_engine_plan.md at the repo root for the design.
"""
