from dataclasses import dataclass
from enum import Enum


class Decision(str, Enum):
    SELECTED_FOR_INTEGRATION = "SELECTED_FOR_INTEGRATION"
    SELECTED_FOR_ISOLATED_SERVICE = "SELECTED_FOR_ISOLATED_SERVICE"
    SELECTED_FOR_LATER_PHASE = "SELECTED_FOR_LATER_PHASE"
    EVALUATE_FURTHER = "EVALUATE_FURTHER"
    REJECTED = "REJECTED"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class Record:
    name: str
    repo: str
    license_name: str
    inspected_commit: str
    decision: Decision
    capability: str | None
    installed: bool = False


def _row(
    name: str,
    repo: str,
    license_name: str,
    inspected_commit: str,
    decision: Decision,
    capability: str | None,
) -> Record:
    return Record(name, repo, license_name, inspected_commit, decision, capability, False)


RECORDS: tuple[Record, ...] = (
    _row(
        "LangGraph",
        "langchain-ai/langgraph",
        "MIT",
        "92eb24ce4dce",
        Decision.SELECTED_FOR_LATER_PHASE,
        "orchestration",
    ),
    _row(
        "Pydantic AI",
        "pydantic/pydantic-ai",
        "MIT",
        "7c31616ef508",
        Decision.REJECTED,
        None,
    ),
    _row(
        "LiteLLM",
        "BerriAI/litellm",
        "MIT outside enterprise/",
        "670d58229b8f",
        Decision.SELECTED_FOR_LATER_PHASE,
        None,
    ),
    _row(
        "vLLM Semantic Router",
        "vllm-project/semantic-router",
        "Apache-2.0",
        "711452ac8a04",
        Decision.REJECTED,
        None,
    ),
    _row(
        "Qdrant",
        "qdrant/qdrant",
        "Apache-2.0",
        "9195906acdca",
        Decision.SELECTED_FOR_LATER_PHASE,
        "vector_store",
    ),
    _row(
        "Graphiti",
        "getzep/graphiti",
        "Apache-2.0",
        "736cc2a1bf96",
        Decision.SELECTED_FOR_LATER_PHASE,
        "knowledge_graph",
    ),
    _row(
        "Mem0",
        "mem0ai/mem0",
        "Apache-2.0",
        "50d6f4435b39",
        Decision.REJECTED,
        None,
    ),
    _row(
        "Playwright",
        "microsoft/playwright",
        "Apache-2.0",
        "5c5b53596461",
        Decision.SELECTED_FOR_LATER_PHASE,
        "browser",
    ),
    _row(
        "Browser Use",
        "browser-use/browser-use",
        "MIT",
        "51b3cf3062e8",
        Decision.SELECTED_FOR_ISOLATED_SERVICE,
        None,
    ),
    _row(
        "Crawl4AI",
        "unclecode/crawl4ai",
        "Apache-2.0 plus attribution addendum",
        "4e4bab5d44a7",
        Decision.EVALUATE_FURTHER,
        None,
    ),
    _row(
        "OpenHands",
        "OpenHands/OpenHands",
        "MIT",
        "866c20e34726",
        Decision.SELECTED_FOR_ISOLATED_SERVICE,
        "coding_sandbox",
    ),
    _row(
        "OpenCode",
        "anomalyco/opencode",
        "MIT",
        "1eac5b253dd4",
        Decision.REJECTED,
        None,
    ),
    _row(
        "Langfuse",
        "langfuse/langfuse",
        "MIT Expat outside ee/",
        "c33fd4fe73a0",
        Decision.SELECTED_FOR_ISOLATED_SERVICE,
        "observability",
    ),
    _row(
        "Arize Phoenix",
        "Arize-ai/phoenix",
        "Elastic-2.0",
        "a1f9ef869a10",
        Decision.BLOCKED,
        None,
    ),
    _row(
        "DeepEval",
        "confident-ai/deepeval",
        "Apache-2.0 claimed by GitHub; root LICENSE not read",
        "65ccce3dfb35",
        Decision.EVALUATE_FURTHER,
        None,
    ),
    _row(
        "Promptfoo",
        "promptfoo/promptfoo",
        "MIT",
        "83fd78b23043",
        Decision.SELECTED_FOR_LATER_PHASE,
        "prompt_eval",
    ),
    _row(
        "Pipelock",
        "pipelab-org/pipelock",
        "Apache-2.0 core; enterprise ELv2",
        "77b3884a6ada",
        Decision.EVALUATE_FURTHER,
        None,
    ),
    _row(
        "Docling",
        "docling-project/docling",
        "MIT",
        "84b2d2ecf832",
        Decision.SELECTED_FOR_LATER_PHASE,
        "documents",
    ),
    _row(
        "MarkItDown",
        "microsoft/markitdown",
        "MIT",
        "06dd724d5ea9",
        Decision.REJECTED,
        None,
    ),
    _row(
        "VectorBT",
        "polakowo/vectorbt",
        "Apache-2.0 with Commons Clause",
        "16eae937db92",
        Decision.BLOCKED,
        None,
    ),
    _row(
        "NautilusTrader",
        "nautechsystems/nautilus_trader",
        "LGPL-3.0",
        "663695d39621",
        Decision.BLOCKED,
        None,
    ),
    _row(
        "QuantConnect LEAN",
        "QuantConnect/Lean",
        "Apache-2.0",
        "58c3d0e53eae",
        Decision.EVALUATE_FURTHER,
        None,
    ),
    _row(
        "MCP Python SDK",
        "modelcontextprotocol/python-sdk",
        "MIT",
        "77001c96f950",
        Decision.SELECTED_FOR_LATER_PHASE,
        "mcp",
    ),
    _row(
        "Optuna",
        "optuna/optuna",
        "MIT",
        "a2b99b253771",
        Decision.SELECTED_FOR_LATER_PHASE,
        "experiments",
    ),
)

MODEL_ROUTER_OWNER = "thanos-strategy-router"


class EcosystemNotEnabled(RuntimeError):
    pass


def records() -> tuple[Record, ...]:
    return RECORDS


def external_call(name: str) -> None:
    raise EcosystemNotEnabled(
        f"{name} is not installed. Phase 03.5 recorded a decision only."
    )


def owners() -> dict[str, str]:
    found: dict[str, str] = {}
    for row in RECORDS:
        if row.capability is None:
            continue
        if row.decision in {Decision.REJECTED, Decision.BLOCKED, Decision.EVALUATE_FURTHER}:
            raise ValueError(f"{row.name} cannot own {row.capability}")
        if row.capability in found:
            raise ValueError(f"two owners for {row.capability}")
        found[row.capability] = row.name
    return found
