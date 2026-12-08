# Open-source security review

This review is architectural. No dependency was installed, so no CVE scan of a lockfile was run. That is a limit, not a clean bill of health.

## Supply chain

- Pins are not added until an install is tested.
- `enterprise/` trees (LiteLLM, Langfuse, Pipelock) stay out. Their licenses differ from the core.
- Phoenix (ELv2), VectorBT (Commons Clause), and NautilusTrader (LGPL-3.0) are not imported.
- Crawl4AI's extra attribution clause is unresolved.
- DeepEval's root license file was not read.
- Installation scripts and Dockerfiles of the candidates were not executed.

## Isolation rules for anything selected later

- No host Docker socket for OpenHands or any coding agent.
- No production credentials in an agent environment.
- Playwright and Browser Use run in a separate worker, not in the API process.
- Egress is default-deny for that worker. Pipelock is a candidate proxy, not an installed control, and it does not replace THANOS policy.
- Promptfoo stays a developer tool. It is not an online red-team against third-party sites.
- Crawl, if ever enabled, honors robots rules, rate limits, and authentication walls. It does not bypass them.
- Tool calls that change code, spend money, or send orders need an approval gate. That gate is not built.
- Logs must keep the existing redaction. A trace export to Langfuse must not include secret values. Langfuse is not connected.

## What remains closed

- Live trading cannot boot when enabled.
- Chat without a configured provider returns an error.
- `external_call` raises `EcosystemNotEnabled` for every candidate, including the ones selected for a later phase.

## Unresolved

- No OSV or GitHub Advisory query was completed after the API rate limit.
- Pipelock's detection quality was not reproduced.
- Langfuse `ee/LICENSE` was not copied or read.
