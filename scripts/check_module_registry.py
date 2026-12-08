"""Fail if a registered module is missing or marked VERIFIED without evidence."""

from __future__ import annotations

import re
import sys
from pathlib import Path

REQUIRED = {
    "01": "Android Application",
    "02": "AI Core",
    "03": "Multi-Agent Intelligence",
    "04": "Memory and Knowledge Engine",
    "05": "Web Intelligence",
    "06": "Autonomous Software Engineering",
    "07": "Tools and Plugins",
    "08": "Multimodal Intelligence",
    "09": "Workflow and Automation Engine",
    "10": "Quantitative Research Lab",
    "11": "AMQI X",
    "12": "Trading and MT5",
    "13": "Security",
    "14": "Observability",
    "15": "Self-Improvement",
}

HEADING = re.compile(r"^## MODULE (\d{2}) — (.+)$", re.MULTILINE)
STATUS = re.compile(
    r"^Status:\s+(PLANNED|DESIGNED|SCAFFOLDED|IMPLEMENTED|TESTED|VERIFIED|BLOCKED)\s*$",
    re.MULTILINE,
)


def check(text: str) -> list[str]:
    matches = list(HEADING.finditer(text))
    problems: list[str] = []
    seen: dict[str, str] = {}
    for index, match in enumerate(matches):
        number, title = match.group(1), match.group(2)
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        section = text[match.start() : end]
        seen[number] = title
        if REQUIRED.get(number) != title:
            problems.append(f"module {number} title is {title!r}")
        status = STATUS.search(section)
        if status is None:
            problems.append(f"module {number} has no status")
            continue
        for label in ("Purpose:", "Depends on:", "Phase:"):
            if label not in section:
                problems.append(f"module {number} missing {label}")
        if status.group(1) == "VERIFIED" and "Validation:" not in section:
            problems.append(f"module {number} is VERIFIED without a Validation line")
    for number, title in REQUIRED.items():
        if number not in seen:
            problems.append(f"missing module {number} {title}")
    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    path = root / "docs" / "MODULE_REGISTRY.md"
    if not path.is_file():
        print(f"missing {path}")
        return 1
    problems = check(path.read_text(encoding="utf-8"))
    if problems:
        print("module registry check failed:")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print(f"module registry ok: {len(REQUIRED)} modules")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
