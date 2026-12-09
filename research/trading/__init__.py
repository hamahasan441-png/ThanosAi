"""Trading and MT5 (Phase 13, Module 12).

Deterministic infrastructure between research and any future broker
execution: strategy packages and eligibility gates, an independent risk
engine, portfolio exposure, an execution simulator, paper trading, a
read-only MT5 telemetry bridge and an append-only trading journal.

There is no live order path. Nothing here sends an order to a broker, and
no component needs a model provider. Research nominates, validation
measures, the risk engine authorises or rejects, and paper execution
follows fixed rules.
"""

VERSION = "13.0"
