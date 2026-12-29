"""Read-only compiler introspection lookup tool (`blood map`, `blood show`, `blood guide`)."""

from __future__ import annotations

import fnmatch
from pathlib import Path

from .diagnostics import strip_ansi
from .models import ToolchainPack
from .pack import (
    CommandRunner,
    default_command_runner,
    offline_blood_env,
    reject_flag_injection,
)


def _should_fallback_offline(rc: int, err: str) -> bool:
    if rc in (126, 127):
        return True
    lower = err.lower()
    return (
        "no blood workspace or package found" in lower
        or "cannot be used with" in lower
        or "needs an accepted head" in lower
    )


class CompilerLookupTool:
    """Safe, read-only lookup wrapper over `blood map`, `blood show`, and `blood guide`."""

    def __init__(
        self,
        pack: ToolchainPack,
        *,
        blood_bin: str = "blood",
        workspace: Path | None = None,
        timeout_s: float = 15.0,
        runner: CommandRunner = default_command_runner,
    ) -> None:
        self.pack = pack
        self.blood_bin = blood_bin
        self.workspace = workspace
        self.timeout_s = timeout_s
        self._runner = runner

    def _base(self) -> list[str]:
        cmd = [self.blood_bin]
        if self.pack.capabilities.has_read_only_store and self.workspace is not None:
            cmd.append("--read-only-store")
        return cmd

    def map_signatures(self, pattern: str) -> str:
        safe_pat = reject_flag_injection(pattern, field_name="signature pattern")
        if self.pack.capabilities.has_map:
            rc, out, err = self._runner(
                [*self._base(), "map", "--sig", safe_pat],
                self.workspace,
                offline_blood_env(),
                self.timeout_s,
            )
            cleaned_out = strip_ansi(out).strip()
            cleaned_err = strip_ansi(err).strip()
            if rc == 0 and cleaned_out:
                return cleaned_out[:4000]
            if cleaned_err and not _should_fallback_offline(rc, cleaned_err):
                return cleaned_err[:1000]
        # Offline fallback to pack stdlib_index using glob or substring matching
        syms = self.pack.stdlib_index.get("symbols", {})
        pat_l = safe_pat.lower()
        has_glob = any(ch in pat_l for ch in ("*", "?", "["))
        hits = [
            f"{k}: {v}"
            for k, v in sorted(syms.items())
            if (fnmatch.fnmatchcase(k.lower(), pat_l) if has_glob else pat_l in k.lower())
        ]
        return "\n".join(hits) if hits else f"No signatures matched {safe_pat!r}."

    def show_symbol(self, symbol: str) -> str:
        safe_sym = reject_flag_injection(symbol, field_name="symbol")
        if self.pack.capabilities.has_show:
            rc, out, err = self._runner(
                [*self._base(), "show", "--sig", "--docs", safe_sym],
                self.workspace,
                offline_blood_env(),
                self.timeout_s,
            )
            cleaned_out = strip_ansi(out).strip()
            cleaned_err = strip_ansi(err).strip()
            if rc == 0 and cleaned_out:
                return cleaned_out[:4000]
            if cleaned_err and not _should_fallback_offline(rc, cleaned_err):
                return cleaned_err[:1000]
        syms = self.pack.stdlib_index.get("symbols", {})
        if safe_sym in syms:
            return f"{safe_sym}: {syms[safe_sym]}"
        return f"Symbol not found in pack stdlib index: {safe_sym}"

    def guide_topic(self, topic: str) -> str:
        safe_topic = reject_flag_injection(topic, field_name="guide topic")
        if self.pack.capabilities.has_guide:
            rc, out, err = self._runner(
                [self.blood_bin, "guide", safe_topic],
                self.workspace,
                offline_blood_env(),
                self.timeout_s,
            )
            cleaned_out = strip_ansi(out).strip()
            cleaned_err = strip_ansi(err).strip()
            if rc == 0 and cleaned_out:
                return cleaned_out[:4000]
            if cleaned_err and not _should_fallback_offline(rc, cleaned_err):
                return cleaned_err[:4000]
        if safe_topic == "std":
            excerpt = str(self.pack.stdlib_index.get("guide_std_excerpt", "")).strip()
            if excerpt:
                return excerpt[:4000]
        return f"Pack {self.pack.blood_version} does not expose `blood guide {safe_topic}`."
