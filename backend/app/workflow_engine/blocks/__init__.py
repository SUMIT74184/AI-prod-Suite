"""Importing this package registers every block (see registry.py). Order = catalog order."""

from app.workflow_engine.blocks import trigger, ai, library, logic, data, http, email, output  # noqa: F401
