"""Version-adaptive agent harness for the Blood programming language."""

from .benchmark import (
    BenchmarkSummary,
    TaskIntegrityResult,
    load_tasks,
    summarize_attempts,
    verify_task_integrity,
)
from .capabilities import (
    PackageManifest,
    check_capability_ceiling,
    parse_package_blood,
)
from .diagnostics import (
    compress_diagnostics,
    load_diagnostics_map,
    parse_diagnostics,
)
from .models import (
    FAILURE_BUCKETS,
    SKILL_TIERS,
    AttemptResult,
    BenchmarkTask,
    CapabilityDiff,
    CliCapabilities,
    Diagnostic,
    PackDiffReport,
    SnippetCheckResult,
    ToolchainPack,
    TrajectoryRecord,
    VerificationReport,
    VerificationStageResult,
)
from .pack import (
    build_pack,
    compile_skill_tiers,
    diff_packs,
    extract_blood_snippets,
    load_pack,
    probe_compiler,
    upgrade_dry_run,
    verify_snippets,
)
from .runner import (
    BloodVerificationRunner,
    ModelClient,
    OpenAICompatibleClient,
    RepairLoop,
    RepairOutcome,
)

__version__ = "0.1.0"

__all__ = [
    "AttemptResult",
    "BenchmarkSummary",
    "BenchmarkTask",
    "BloodVerificationRunner",
    "CapabilityDiff",
    "CliCapabilities",
    "Diagnostic",
    "FAILURE_BUCKETS",
    "ModelClient",
    "OpenAICompatibleClient",
    "PackDiffReport",
    "PackageManifest",
    "RepairLoop",
    "RepairOutcome",
    "SKILL_TIERS",
    "SnippetCheckResult",
    "TaskIntegrityResult",
    "ToolchainPack",
    "TrajectoryRecord",
    "VerificationReport",
    "VerificationStageResult",
    "__version__",
    "build_pack",
    "check_capability_ceiling",
    "compile_skill_tiers",
    "compress_diagnostics",
    "diff_packs",
    "extract_blood_snippets",
    "load_diagnostics_map",
    "load_pack",
    "load_tasks",
    "parse_diagnostics",
    "parse_package_blood",
    "probe_compiler",
    "summarize_attempts",
    "upgrade_dry_run",
    "verify_snippets",
    "verify_task_integrity",
]
