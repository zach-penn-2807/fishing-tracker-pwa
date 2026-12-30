"""Headless tests verifying CI/CD, linting, and container packaging configuration."""

from __future__ import annotations

import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_ruff_is_declared_in_dev_dependencies() -> None:
    pyproject_path = REPO_ROOT / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    prod_deps = data.get("project", {}).get("dependencies", [])
    dev_deps = data.get("dependency-groups", {}).get("dev", [])

    assert any(dep.lower().startswith("ruff") for dep in dev_deps), (
        "ruff must be listed under [dependency-groups] dev in pyproject.toml"
    )
    assert not any(dep.lower().startswith("ruff") for dep in prod_deps), (
        "ruff is a dev tool and must not be in production project.dependencies"
    )


def test_ruff_lint_config_is_pinned_in_pyproject() -> None:
    pyproject_path = REPO_ROOT / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    ruff_cfg = data.get("tool", {}).get("ruff", {})
    lint_cfg = ruff_cfg.get("lint", {})

    assert ruff_cfg.get("target-version") == "py313"
    assert {"E", "F", "I", "UP"}.issubset(set(lint_cfg.get("select", [])))


def test_gitignore_excludes_pytest_and_ruff_caches() -> None:
    gitignore_path = REPO_ROOT / ".gitignore"
    lines = {
        line.strip()
        for line in gitignore_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }

    assert ".pytest_cache/" in lines
    assert ".ruff_cache/" in lines
    assert "cloudrun*.env.yaml" in lines


def test_dockerignore_excludes_sensitive_and_local_artifacts() -> None:
    dockerignore_path = REPO_ROOT / ".dockerignore"
    assert dockerignore_path.exists(), ".dockerignore must exist at repository root"

    lines = {
        line.strip()
        for line in dockerignore_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }

    required_entries = {
        ".venv",
        "data/*.db",
        ".env",
        ".pytest_cache/",
        ".ruff_cache/",
        "scripts/",
        "tests/",
        "frontend/node_modules/",
        "frontend/dist/",
        "cloudrun*.env.yaml",
    }
    missing = required_entries - lines
    assert not missing, f".dockerignore is missing required entries: {sorted(missing)}"
    assert "frontend/" not in lines, ".dockerignore must keep frontend/ source for Docker Stage 1"
    assert "frontend" not in lines, ".dockerignore must keep frontend/ source for Docker Stage 1"


def test_dockerfile_uses_multistage_node_and_uv_uvicorn_on_port_8080() -> None:
    dockerfile_path = REPO_ROOT / "Dockerfile"
    assert dockerfile_path.exists(), "Dockerfile must exist at repository root"

    content = dockerfile_path.read_text(encoding="utf-8")

    assert "node:22-slim" in content, "Stage 1 must build the frontend on node:22-slim"
    assert "AS frontend-builder" in content
    assert "frontend/package.json" in content
    assert "frontend/package-lock.json" in content
    assert "npm ci" in content
    assert "npm run build" in content
    assert "python3.13" in content, "Stage 2 must be pinned to Python 3.13"
    assert "uv.lock" in content, "Dockerfile must copy uv.lock"
    assert "uv sync --frozen --no-dev" in content, (
        "Dockerfile must install frozen production-only dependencies via uv"
    )
    assert "COPY --from=frontend-builder /frontend/dist /app/frontend/dist" in content
    assert 'FRONTEND_DIST_DIR="/app/frontend/dist"' in content
    assert "uvicorn" in content
    assert "src.api.app:app" in content
    assert "--proxy-headers" in content
    assert "--forwarded-allow-ips=*" in content
    assert "EXPOSE 8080" in content, "Dockerfile must expose port 8080 for Cloud Run"
    assert "HEALTHCHECK" in content and "/api/health" in content, (
        "Dockerfile must include a HEALTHCHECK against FastAPI's /api/health endpoint"
    )

    for legacy in ("nginx-light", "docker/nginx.conf", "docker/start.sh", "/_stcore/health"):
        assert legacy not in content, f"Legacy Strangler Fig token {legacy!r} must be removed"


def test_legacy_docker_nginx_files_are_removed() -> None:
    assert not (REPO_ROOT / "docker" / "nginx.conf").exists(), (
        "docker/nginx.conf must be removed once uvicorn serves port 8080 directly"
    )
    assert not (REPO_ROOT / "docker" / "start.sh").exists(), (
        "docker/start.sh must be removed once uvicorn serves port 8080 directly"
    )


def test_github_actions_ci_workflow_runs_uv_ruff_and_pytest() -> None:
    workflow_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    assert workflow_path.exists(), ".github/workflows/ci.yml must exist"

    content = workflow_path.read_text(encoding="utf-8")

    assert "push:" in content
    assert "pull_request:" in content
    assert "main" in content
    assert "actions/checkout@v7" in content
    assert "astral-sh/setup-uv@v7" in content
    assert "python-version-file" not in content
    assert "uv python install" in content and ".python-version" in content
    assert "uv sync --frozen" in content
    assert "uv run ruff check" in content
    assert "uv run pytest" in content
    assert "scripts/export_openapi.py --check" in content


def test_github_actions_ci_workflow_runs_frontend_check_job() -> None:
    workflow_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    content = workflow_path.read_text(encoding="utf-8")

    assert "frontend:" in content
    assert "working-directory: frontend" in content
    assert "actions/setup-node@v4" in content
    assert 'node-version: "22"' in content
    assert "cache: npm" in content
    assert "frontend/package-lock.json" in content
    assert "npm ci" in content
    assert "npm run typecheck" in content
    assert "npm run test" in content
    assert "npm run build" in content


def test_readme_includes_live_ci_status_badge() -> None:
    readme_path = REPO_ROOT / "README.md"
    lines = readme_path.read_text(encoding="utf-8").splitlines()
    top_section = "\n".join(lines[:5])

    badge_url = (
        "https://github.com/zach-penn-2807/fishing-tracker-pwa/"
        "actions/workflows/ci.yml/badge.svg"
    )
    workflow_url = (
        "https://github.com/zach-penn-2807/fishing-tracker-pwa/"
        "actions/workflows/ci.yml"
    )

    assert badge_url in top_section, "CI status badge SVG must appear at the top of README.md"
    assert workflow_url in top_section, "CI status badge must link to the GitHub Actions workflow"


def test_dockerfile_monitor_uses_python_only_uv_uvicorn_on_port_8080() -> None:
    dockerfile_path = REPO_ROOT / "Dockerfile.monitor"
    assert dockerfile_path.exists(), "Dockerfile.monitor must exist at repository root"

    content = dockerfile_path.read_text(encoding="utf-8")

    assert "node:" not in content, "Monitor container must remain Python-only (no Node stage)"
    assert "python3.13" in content
    assert "uv.lock" in content
    assert "uv sync --frozen --no-dev" in content
    assert "uvicorn" in content
    assert "src.monitor.app:app" in content
    assert "--proxy-headers" in content
    assert "--forwarded-allow-ips=*" in content
    assert "EXPOSE 8080" in content
    assert "HEALTHCHECK" in content and "/api/health" in content
