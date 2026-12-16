"""Market science knowledge, evidence documents and structured reasoning.

Submodules:

* ``catalog``     -- the versioned market-science knowledge system (domains A-I
  of the master intelligence prompt): what each concept needs, what can be
  measured from price data and what cannot.
* ``documents``   -- an append-only, versioned knowledge base of facts,
  assumptions and hypotheses with source attribution, publication and
  availability timestamps, point-in-time reads, contradiction detection,
  outdated detection and search.
* ``fundamentals`` -- the point-in-time gate for fundamental and macro
  observations (publication time, availability time, market, source).
* ``reasoning``   -- the structured reasoning record: observation, context,
  question, hypotheses, evidence, counter-evidence, causal limitations,
  probability, invalidation, decision and monitoring, plus autonomous
  questions generated only from the observation.
"""

from research.knowledge.catalog import CATALOG_VERSION, catalog_hash, domains, entries, entry
from research.knowledge.documents import KnowledgeBase, KnowledgeBaseError
from research.knowledge.fundamentals import FundamentalError, is_available, point_in_time
from research.knowledge.reasoning import REQUIRED_SECTIONS, ReasoningError, analyze, questions_for

__all__ = [
    "CATALOG_VERSION",
    "FundamentalError",
    "KnowledgeBase",
    "KnowledgeBaseError",
    "REQUIRED_SECTIONS",
    "ReasoningError",
    "analyze",
    "catalog_hash",
    "domains",
    "entries",
    "entry",
    "is_available",
    "point_in_time",
    "questions_for",
]
