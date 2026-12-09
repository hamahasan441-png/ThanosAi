from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(BACKEND))

# Phase 14 enforces authentication by default. The suites written before it
# exercise behaviour, not authentication, so they run with THANOS_AUTH_MODE
# disabled (refused in production by the settings validator). Phase 14 tests
# build their apps with auth_mode="enforced" explicitly.
os.environ.setdefault("THANOS_AUTH_MODE", "disabled")
