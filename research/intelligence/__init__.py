"""Chart intelligence and market learning (Phase 09).

Builds on ``research.discovery`` (datasets, quality gate, statistics, chart
detectors, causal tests, store). Everything here reads stored historical
bars, records what was knowable at each bar close, and labels findings with
an explicit evidence level. Nothing here places orders or changes a trading
parameter; findings reach trading code only through the versioned, advisory
``interface.research_context``.
"""
