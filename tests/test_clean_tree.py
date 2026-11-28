# SPDX-License-Identifier: MIT
"""Static checks that the clean release tree contains no legacy leakage."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

GENERATED_PARTS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".tox",
    ".eggs",
}

TEXT_SUFFIXES = {".py", ".md", ".toml", ".json", ".txt", ""}


def is_generated(path: Path) -> bool:
    return any(
        part in GENERATED_PARTS or part.endswith(".egg-info") for part in path.parts
    )


FORBIDDEN_ALL_TEXT = [
    "tradecompass-private",
    "D:\\Code\\WorkSpace",
    "1056526134@qq.com",
    "242773",
    "24.3万",
    "50/10/40",
]
FORBIDDEN_PYTHON_IMPORTS_OR_FLAGS = [
    "backtrader",
    "simplequant",
    "from tradecompass.notify",
    "import notify",
    "TradePilot",
    "openai",
    "llm",
    "place_order",
    "submit_order",
    "--push",
]
APPROVED_RUNTIME = {"pandas", "numpy", "exchange-calendars"}
APPROVED_DEV = {"pytest", "ruff"}
APPROVED_ANNOUNCEMENTS = {"pdfplumber"}


def text_files() -> list[Path]:
    return [
        path for path in ROOT.rglob("*")
        if path.is_file()
        and path.suffix in TEXT_SUFFIXES
        and path.name != "test_clean_tree.py"
        and not is_generated(path)
    ]


def test_required_files_exist() -> None:
    required = [
        "LICENSE",
        "NOTICE",
        "THIRD_PARTY_LICENSES.md",
        "README.md",
        "pyproject.toml",
        "docs/DECISION.md",
        "docs/interface.md",
        "docs/SPEC-OPEN-ETF-ENGINE-v0.1.md",
        "docs/MULTI-ASSET-RESEARCH-ROADMAP.md",
        "docs/STAGE1-BUNDLE-FORMAT.md",
        "docs/STAGE2-CLI.md",
        "docs/STAGE3-CORPORATE-ACTIONS.md",
        "docs/STAGE3B-IN-LIFE-CONVERSION.md",
        "docs/STAGE3C-ANNOUNCEMENT-PARSER.md",
        "docs/STAGE4-RESULT-SEAL.md",
        "docs/STAGE5-ANNOUNCEMENT-SOURCE-VERIFICATION.md",
        "docs/STAGE5B-ANNOUNCEMENT-DISCOVERY.md",
        "docs/HANDOFF.md",
        "docs/HANDOFF-PROMPT.md",
        "docs/PUBLISHING.md",
        "docs/dependency-audit.json",
        "docs/RELEASE-MANIFEST.json",
        "src/tradecompass/research_contracts.py",
        "src/tradecompass/data.py",
        "src/tradecompass/corporate_actions.py",
        "src/tradecompass/announcement_parser.py",
        "src/tradecompass/announcement_sources.py",
        "src/tradecompass/announcement_discovery.py",
        "src/tradecompass/release.py",
        "tests/test_engine_stage1.py",
        "tests/test_cli_stage2.py",
        "tests/test_corporate_actions_stage3.py",
        "tests/test_in_life_conversion_stage3b.py",
        "tests/test_announcement_parser_stage3c.py",
        "tests/test_release_stage4.py",
        "tests/test_announcement_sources_stage5.py",
        "tests/test_announcement_discovery_stage5b.py",
    ]
    missing = [name for name in required if not (ROOT / name).is_file()]
    assert not missing, missing


def test_all_python_files_have_spdx() -> None:
    offenders = []
    for path in ROOT.rglob("*.py"):
        if is_generated(path):
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        if not lines or lines[0] != "# SPDX-License-Identifier: MIT":
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, offenders


def test_no_private_or_real_account_leakage() -> None:
    offenders: list[str] = []
    for path in text_files():
        content = path.read_text(encoding="utf-8", errors="ignore")
        for token in FORBIDDEN_ALL_TEXT:
            if token in content:
                offenders.append(f"{path.relative_to(ROOT)}: {token}")
    assert not offenders, offenders


def test_python_sources_have_no_legacy_entrypoints() -> None:
    offenders: list[str] = []
    for path in (ROOT / "src").rglob("*.py"):
        content = path.read_text(encoding="utf-8").lower()
        for token in FORBIDDEN_PYTHON_IMPORTS_OR_FLAGS:
            if token.lower() in content:
                offenders.append(f"{path.relative_to(ROOT)}: {token}")
    assert not offenders, offenders


def test_pyproject_has_minimal_dependencies() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    assert project["license"]["text"] == "MIT"

    def names(values: list[str]) -> set[str]:
        result = set()
        for value in values:
            name = value
            for sep in ("[", "<", ">", "=", "~", "!", ";"):
                name = name.split(sep, 1)[0]
            result.add(name.strip())
        return result

    assert names(project["dependencies"]) == APPROVED_RUNTIME
    extras = project.get("optional-dependencies", {})
    assert set(extras) == {"dev", "announcements"}
    assert names(extras["dev"]) == APPROVED_DEV
    assert names(extras["announcements"]) == APPROVED_ANNOUNCEMENTS


def test_no_legacy_directories() -> None:
    forbidden = [
        ROOT / "config",
        SRC / "tradecompass/signals",
        SRC / "tradecompass/strategies",
        SRC / "tradecompass/research",
        SRC / "tradecompass/notify",
        SRC / "tradecompass/account",
        ROOT / ".workbuddy",
    ]
    assert not [path for path in forbidden if path.exists()]


def test_package_import_and_scaffold_behavior() -> None:
    import tradecompass
    from tradecompass.cli import build_parser
    from tradecompass.domain import AccountState
    from tradecompass.engine import PortfolioEngine
    from tradecompass.io import sha256_file
    from tradecompass.report import file_manifest

    assert tradecompass.__version__ == "0.1.0"
    assert AccountState("DEMO", "2026-01-06", 20.0).cash_available == 20.0
    assert sha256_file(ROOT / "LICENSE")
    assert file_manifest(ROOT, ["LICENSE"])["files"][0]["path"] == "LICENSE"
    parser = build_parser()
    args = parser.parse_args(["verify", "--bundle", "b", "--results", "r"])
    assert args.command == "verify"
    assert isinstance(PortfolioEngine, type)
