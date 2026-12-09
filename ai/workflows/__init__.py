"""Workflow and automation engine (Module 09, Phase 10).

Durable, versioned workflows coordinate existing THANOS capabilities through
registered task adapters. The database is the record of every execution;
Redis Streams only carry delivery signals. See ``docs/WORKFLOW_ENGINE.md``.
"""
