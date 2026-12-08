"""Read a public GitHub repository record. The clone is not downloaded or run."""

from __future__ import annotations

import httpx

from ai.web.errors import WebError
from ai.web.fetch import USER_AGENT


def lookup_repo(owner: str, repo: str, client: httpx.Client) -> dict[str, object]:
    if not owner.strip() or not repo.strip() or "/" in owner or "/" in repo:
        raise WebError("bad_repo", "owner and repo must be single path segments", 400)
    response = client.get(
        f"https://api.github.com/repos/{owner}/{repo}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
    )
    if response.status_code != 200:
        raise WebError("github_unavailable", "the GitHub API did not return the repository", 502)
    payload = response.json()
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
        "executed": False,
    }
