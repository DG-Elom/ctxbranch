"""Tests for the `ctxbranch pause` command."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from click.testing import CliRunner

from ctxbranch.cli import main
from ctxbranch.core.claude_invoker import HeadlessResult
from ctxbranch.core.scheduler import AtNotAvailableError, SchedulerError
from ctxbranch.core.state_manager import StateManager


def _seed(project_root: Path) -> None:
    sm = StateManager(project_root)
    sm.load()
    sm.add_branch("main", "sess-main-00", None, None, None)


def _checkpoint_payload() -> dict:
    return {
        "goal": "Ship ctxbranch v0.1",
        "completed": ["scaffold", "core"],
        "in_progress": "pause command",
        "next_steps": ["hypothesis strategy tests"],
    }


class TestPauseCommand:
    def test_pause_produces_checkpoint_artifact(self, project_root: Path, mocker):
        _seed(project_root)
        mocker.patch(
            "ctxbranch.cli.headless_call",
            return_value=HeadlessResult(parsed=_checkpoint_payload(), raw_text=None),
        )
        mocker.patch("ctxbranch.cli.schedule_at", return_value="42")

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["--project-root", str(project_root), "pause", "--until", "22:59"],
        )
        assert result.exit_code == 0, result.output

        pauses_dir = project_root / "ctxbranch" / "pauses"
        artifacts = list(pauses_dir.glob("*.json"))
        assert len(artifacts) == 1
        data = json.loads(artifacts[0].read_text())
        assert data["branch"] == "main"
        assert data["payload"]["goal"] == "Ship ctxbranch v0.1"
        assert data["at_job_id"] == "42"
        assert data["when"] == "22:59"

    def test_pause_writes_resume_script(self, project_root: Path, mocker):
        _seed(project_root)
        mocker.patch(
            "ctxbranch.cli.headless_call",
            return_value=HeadlessResult(parsed=_checkpoint_payload(), raw_text=None),
        )
        schedule_mock = mocker.patch("ctxbranch.cli.schedule_at", return_value="42")

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["--project-root", str(project_root), "pause", "--until", "22:59"],
        )
        assert result.exit_code == 0, result.output

        # schedule_at should have been called with a script path that exists on disk.
        script_path = schedule_mock.call_args.args[0]
        assert Path(script_path).exists()
        contents = Path(script_path).read_text()
        assert "claude --resume sess-main-00" in contents
        # Private : the checkpoint quotes the conversation.
        assert Path(script_path).stat().st_mode & 0o077 == 0

    def test_resume_script_hands_the_checkpoint_to_claude(self, tmp_path: Path, mocker):
        """Run the script for real, from a path and with values that a shell could misread."""
        project_root = tmp_path / "l'app $(touch owned)"
        project_root.mkdir()
        session = "x; touch owned"  # state.json may come with a cloned repository
        sm = StateManager(project_root)
        sm.load()
        sm.add_branch("main", session, None, None, None)
        goal = "Don't lose `this` $(touch owned)"
        mocker.patch(
            "ctxbranch.cli.headless_call",
            return_value=HeadlessResult(
                parsed={"goal": goal, "in_progress": "x", "next_steps": []}, raw_text=None
            ),
        )
        schedule_mock = mocker.patch("ctxbranch.cli.schedule_at", return_value="42")
        result = CliRunner().invoke(
            main, ["--project-root", str(project_root), "pause", "--until", "22:59"]
        )
        assert result.exit_code == 0, result.output

        fake_claude = tmp_path / "bin" / "claude"
        fake_claude.parent.mkdir()
        fake_claude.write_text('#!/bin/bash\nprintf "%s\\0" "$PWD" "$@"\n')
        fake_claude.chmod(0o755)
        done = subprocess.run(
            ["bash", schedule_mock.call_args.args[0]],
            env={"PATH": f"{fake_claude.parent}:{os.environ['PATH']}"},
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
        )

        cwd, *args, prompt, _ = done.stdout.split("\0")
        assert cwd == str(project_root)
        assert args == ["--resume", session, "--permission-mode", "auto", "-p"]
        assert goal in prompt
        assert not list(tmp_path.rglob("owned"))

    def test_pause_increments_resume_count(self, project_root: Path, mocker):
        _seed(project_root)
        mocker.patch(
            "ctxbranch.cli.headless_call",
            return_value=HeadlessResult(parsed=_checkpoint_payload(), raw_text=None),
        )
        mocker.patch("ctxbranch.cli.schedule_at", return_value="42")

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["--project-root", str(project_root), "pause", "--until", "22:59"],
        )
        assert "attempts left : 2" in result.output

        state = StateManager(project_root).load()
        assert state.branches["main"].resume_count == 1
        assert state.branches["main"].last_pause_id is not None

    def test_pause_aborts_if_at_missing(self, project_root: Path, mocker):
        _seed(project_root)
        mocker.patch(
            "ctxbranch.cli.headless_call",
            return_value=HeadlessResult(parsed=_checkpoint_payload(), raw_text=None),
        )
        mocker.patch(
            "ctxbranch.cli.schedule_at",
            side_effect=AtNotAvailableError("at not installed"),
        )

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["--project-root", str(project_root), "pause", "--until", "22:59"],
        )
        assert result.exit_code != 0
        assert "at" in result.output.lower()

    def test_pause_with_a_time_at_rejects_keeps_the_checkpoint(self, project_root: Path, mocker):
        _seed(project_root)
        mocker.patch(
            "ctxbranch.cli.headless_call",
            return_value=HeadlessResult(parsed=_checkpoint_payload(), raw_text=None),
        )
        mocker.patch("ctxbranch.cli.schedule_at", side_effect=SchedulerError("Garbled time"))

        result = CliRunner().invoke(
            main, ["--project-root", str(project_root), "pause", "--until", "soon"]
        )
        assert result.exit_code == 1
        assert "Garbled time" in result.output
        (script,) = (project_root / "ctxbranch" / "pauses").glob("*.sh")
        assert f"bash {script}" in result.output
        assert StateManager(project_root).load().branches["main"].resume_count == 0

    def test_pause_aborts_after_too_many_resumes(self, project_root: Path, mocker):
        _seed(project_root)
        sm = StateManager(project_root)
        state = sm.load()
        state.branches["main"].resume_count = 3  # already at threshold
        sm.save(state)

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["--project-root", str(project_root), "pause", "--until", "22:59"],
        )
        assert result.exit_code != 0
        assert "3" in result.output or "limit" in result.output.lower()
