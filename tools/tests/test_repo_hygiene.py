"""Checks for accidental local files before the first software commit."""

from pathlib import Path
import subprocess

from tools.check_repo_hygiene import check_paths, collect_tracked_paths


def test_new_files_are_checked_before_staging(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "operator_token").write_text("synthetic test value")
    (tmp_path / "README.md").write_text("Example")
    paths = collect_tracked_paths(tmp_path)
    assert "operator_token" in paths
    issues = check_paths(paths, tmp_path, 20 * 1024 * 1024)
    assert any(issue.path == "operator_token" and issue.category == "secret-risk" for issue in issues)


def test_ignored_environment_is_excluded(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text(".env\n")
    (tmp_path / ".env").write_text("synthetic test value")
    assert ".env" not in collect_tracked_paths(tmp_path)


def test_generated_state_is_rejected(tmp_path: Path) -> None:
    issues = check_paths(["gui/backend/data/results.db", "ces/target/runtime.jar"], tmp_path, 1024)
    assert {issue.path for issue in issues} == {
        "gui/backend/data/results.db", "ces/target/runtime.jar",
    }
