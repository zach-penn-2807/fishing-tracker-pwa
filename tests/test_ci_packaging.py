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
    }
    missing = required_entries - lines
    assert not missing, f".dockerignore is missing required entries: {sorted(missing)}"


def test_dockerfile_pins_python_313_uv_nginx_port_8080_and_healthcheck() -> None:
    dockerfile_path = REPO_ROOT / "Dockerfile"
    assert dockerfile_path.exists(), "Dockerfile must exist at repository root"

    content = dockerfile_path.read_text(encoding="utf-8")

    assert "python3.13" in content, "Dockerfile must be pinned to Python 3.13"
    assert "nginx-light" in content, "Dockerfile must install nginx-light for root /sw.js serving"
    assert "uv.lock" in content, "Dockerfile must copy uv.lock"
    assert "uv sync --frozen --no-dev" in content, (
        "Dockerfile must install frozen production-only dependencies via uv"
    )
    assert "docker/nginx.conf" in content
    assert "docker/start.sh" in content
    assert "EXPOSE 8080" in content, "Dockerfile must expose port 8080 for Cloud Run"
    assert "HEALTHCHECK" in content and "/_stcore/health" in content, (
        "Dockerfile must include a HEALTHCHECK against Streamlit's /_stcore/health endpoint"
    )


def test_nginx_proxy_serves_root_sw_and_forwards_streamlit_websockets() -> None:
    nginx_conf_path = REPO_ROOT / "docker" / "nginx.conf"
    start_sh_path = REPO_ROOT / "docker" / "start.sh"
    assert nginx_conf_path.exists(), "docker/nginx.conf must exist"
    assert start_sh_path.exists(), "docker/start.sh must exist"

    nginx_conf = nginx_conf_path.read_text(encoding="utf-8")
    assert "listen 8080;" in nginx_conf
    assert "client_max_body_size 15M;" in nginx_conf
    assert "location = /sw.js" in nginx_conf
    assert "alias /app/static/sw.js;" in nginx_conf
    assert 'Service-Worker-Allowed "/"' in nginx_conf
    assert "location /_stcore/stream" in nginx_conf
    assert "http://127.0.0.1:8501" in nginx_conf
    assert 'proxy_set_header Connection "upgrade";' in nginx_conf

    start_sh = start_sh_path.read_text(encoding="utf-8")
    assert "--server.port=8501" in start_sh
    assert "--server.address=127.0.0.1" in start_sh
    assert "nginx" in start_sh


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