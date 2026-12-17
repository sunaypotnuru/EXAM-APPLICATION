"""
Regression tests for GitHub Actions CI/CD workflows (.github/workflows/*.yml):
- Valid YAML & explicit timeout-minutes on every job (prevents runaway 360-min hangs)
- Concurrency cancellation enabled (preserves compute budget on rapid pushes)
- Heavy 10x macOS / 2x Windows agent & matrix builds gated via detect-changes
- Security workflow gates heavy pip-audit & Trivy image builds and avoids bash backtick injection
- Native installer workflows (`build_windows_nuitka.ps1`, `build_macos_installer.sh`) verified
"""

from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
WF_DIR = ROOT / ".github" / "workflows"


def test_github_workflows_compute_budget_and_integrity():
    if not WF_DIR.is_dir():
        pytest.skip(".github/workflows not present inside runtime container image")

    yaml = pytest.importorskip("yaml")
    for name in ("ci.yml", "docker-publish.yml", "security-scan.yml"):
        path = WF_DIR / name
        assert path.is_file(), f"Missing workflow {path}"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert "concurrency" in data, f"{name} must define concurrency to save compute minutes"
        jobs = data.get("jobs", {})
        assert jobs, f"{name} has no jobs"
        for job_id, job in jobs.items():
            assert "timeout-minutes" in job and int(job["timeout-minutes"]) <= 45, (
                f"{name}:{job_id} must set bounded timeout-minutes"
            )

    ci_text = (WF_DIR / "ci.yml").read_text(encoding="utf-8")
    assert "detect-changes" in ci_text
    assert "test_os_matrix" in ci_text
    assert "run_agent_builds" in ci_text
    assert 'RUN_CROSS_OS="true"' in ci_text
    assert 'RUN_AGENTS="true"' in ci_text
    assert "Pre-warm Go build cache (Windows)" in ci_text
    assert "Verify & Run Windows Native Installers (MSI & Burn EXE)" in ci_text
    assert "Add-MpPreference" in ci_text
    assert "macos-latest" in ci_text
    assert "macos-15-intel" in ci_text
    assert "macos-arm64-installers" in ci_text
    assert "release-assets/unlock.ps1" not in ci_text
    assert "release-assets/pre_exam_check.bat" not in ci_text

    sec_text = (WF_DIR / "security-scan.yml").read_text(encoding="utf-8")
    assert "scan-scope" in sec_text
    assert "run_heavy_deps=true" in sec_text
    assert "cache-from: type=gha" in sec_text
    assert 'echo "- Python security (`pip-audit`' not in sec_text
