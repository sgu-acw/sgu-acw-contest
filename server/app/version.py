"""客户端语义化版本号规范化与比较工具。"""

from __future__ import annotations

import re

_SEMVER_RE = re.compile(r"^[vV]?(\d+)\.(\d+)\.(\d+)$")


def parse_semver_tuple(raw: str | None) -> tuple[int, int, int] | None:
    if not raw:
        return None
    match = _SEMVER_RE.match(raw.strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def normalize_semver(raw: str | None) -> str | None:
    parsed = parse_semver_tuple(raw)
    if parsed is None:
        return None
    return f"{parsed[0]}.{parsed[1]}.{parsed[2]}"


def is_client_version_satisfied(current: str | None, min_required: str | None) -> bool:
    req = parse_semver_tuple(min_required)
    if req is None:
        return True
    cur = parse_semver_tuple(current)
    if cur is None:
        return False
    return cur >= req
