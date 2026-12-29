"""Parser and capability-ceiling guard for Blood package.blood manifests."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .models import CapabilityDiff

_STRING_FIELD_RE = re.compile(r'\b(name|version|toolchain|entry)\s*:\s*"([^"]*)"')
_CAPS_BLOCK_RE = re.compile(r"\bcaps\s*:\s*\[([^\]]*)\]", re.DOTALL)
_CAP_TOKEN_RE = re.compile(r"\.[A-Za-z_][A-Za-z0-9_]*")
_LINE_COMMENT_RE = re.compile(r"//[^\n]*")


@dataclass(frozen=True)
class PackageManifest:
    """Parsed representation of a Blood package.blood file."""

    name: str
    version: str
    toolchain: str
    caps: tuple[str, ...]
    entry: str = ""


def parse_package_blood(text: str) -> PackageManifest:
    """Parse Package { ... } metadata and capability list without executing code."""
    stripped = _LINE_COMMENT_RE.sub("", text)
    if "Package" not in stripped:
        raise ValueError("package.blood does not contain a Package block")
    fields = dict(_STRING_FIELD_RE.findall(stripped))
    for required in ("name", "version", "toolchain"):
        if not fields.get(required):
            raise ValueError(f"package.blood missing required field: {required}")
    caps_match = _CAPS_BLOCK_RE.search(stripped)
    caps: tuple[str, ...] = ()
    if caps_match:
        seen: list[str] = []
        for token in _CAP_TOKEN_RE.findall(caps_match.group(1)):
            if token not in seen:
                seen.append(token)
        caps = tuple(seen)
    return PackageManifest(
        name=fields["name"],
        version=fields["version"],
        toolchain=fields["toolchain"],
        caps=caps,
        entry=fields.get("entry", ""),
    )


def parse_package_blood_file(path: Path) -> PackageManifest:
    """Read and parse a package.blood file from disk."""
    if not path.is_file():
        raise FileNotFoundError(f"package.blood not found: {path}")
    return parse_package_blood(path.read_text(encoding="utf-8"))


def normalize_cap(cap: str) -> str:
    """Normalize capability tokens to leading-dot form (e.g., '.Fs')."""
    cleaned = cap.strip()
    if not cleaned:
        raise ValueError("capability name cannot be empty")
    return cleaned if cleaned.startswith(".") else f".{cleaned}"


def check_capability_ceiling(
    baseline_text: str,
    candidate_text: str,
    allowed_caps: tuple[str, ...] | list[str] | None = None,
    *,
    allow_toolchain_change: bool = False,
) -> CapabilityDiff:
    """Verify candidate package.blood stays within the declared capability ceiling."""
    base = parse_package_blood(baseline_text)
    cand = parse_package_blood(candidate_text)

    if allowed_caps is None:
        allowed_set = frozenset(base.caps)
    else:
        allowed_set = frozenset(normalize_cap(c) for c in allowed_caps)

    base_set = frozenset(base.caps)
    cand_set = frozenset(cand.caps)

    added = tuple(sorted(cand_set - base_set))
    removed = tuple(sorted(base_set - cand_set))
    violated = tuple(sorted(cand_set - allowed_set))
    toolchain_changed = cand.toolchain != base.toolchain

    reasons: list[str] = []
    if violated:
        reasons.append(f"disallowed capabilities declared: {', '.join(violated)}")
    if toolchain_changed and not allow_toolchain_change:
        reasons.append(f"toolchain pin changed unexpectedly: {base.toolchain} -> {cand.toolchain}")

    return CapabilityDiff(
        baseline_caps=tuple(sorted(base_set)),
        candidate_caps=tuple(sorted(cand_set)),
        allowed_caps=tuple(sorted(allowed_set)),
        added_caps=added,
        removed_caps=removed,
        violated_caps=violated,
        toolchain_changed=toolchain_changed,
        passed=not reasons,
        reason="; ".join(reasons),
    )
