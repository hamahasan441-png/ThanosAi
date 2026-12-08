"""Read a public GitHub repository record. The clone is not downloaded or run."""

from __future__ import annotations

import json
import re

import httpx

from ai.web.errors import WebError
from ai.web.fetch import USER_AGENT

# GitHub owner and repository names. Rejects "..", "?", "#", and "/" so the
# caller cannot steer the request to another API path.
_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def lookup_repo(owner: str, repo: str, client: httpx.Client) -> dict[str, object]:
    names = (owner, repo)
    if any(not _NAME.fullmatch(name) or name in {".", ".."} for name in names):
        raise WebError("bad_repo", "owner and repo must be plain GitHub names", 400)
    try:
        response = client.get(
            f"https://api.github.com/repos/{owner}/{repo}",
            headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
        )
    except httpx.HTTPError as exc:
        raise WebError("github_unavailable", "the GitHub API could not be reached", 502) from exc
    if response.status_code != 200:
        raise WebError("github_unavailable", "the GitHub API did not return the repository", 502)
    try:
        payload = response.json()
    except json.JSONDecodeError as exc:
        raise WebError("github_unavailable", "the GitHub API returned invalid JSON", 502) from exc
    if not isinstance(payload, dict):
        raise WebError("github_unavailable", "the GitHub API returned an unexpected body", 502)
    license_info = payload.get("license")
    spdx = license_info.get("spdx_id") if isinstance(license_info, dict) else None
    return {
        "full_name": payload.get("full_name"),
        "license": spdx,
        "archived": bool(payload.get("archived")),
        "default_branch": payload.get("default_branch"),
        "stars": payload.get("stargazers_count"),
        "pushed_at": payload.get("pushed_at"),
        "executed": False,
    }
