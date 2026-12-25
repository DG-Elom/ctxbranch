"""State manager — persists the branch tree to <project>/ctxbranch/state.json."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

STATE_FILE = "state.json"
STATE_DIR = "ctxbranch"
DEFAULT_BRANCH_NAME = "main"


class Intent(str, Enum):
    DIGRESSION = "digression"
    HYPOTHESIS = "hypothesis"
    AB = "ab"
    CHECKPOINT = "checkpoint"


class BranchStatus(str, Enum):
    ACTIVE = "active"
    MERGED = "merged"
    THROWN = "thrown"


class Branch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    session_id: str
    parent: str | None
    intent: Intent | None
    description: str | None
    created_at: str = Field(default_factory=lambda: _utc_now_iso())
    status: BranchStatus = BranchStatus.ACTIVE
    children: list[str] = Field(default_factory=list)
    merged_at: str | None = None
    merge_id: str | None = None
    resume_count: int = 0
    last_pause_id: str | None = None


class State(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    current_branch: str = DEFAULT_BRANCH_NAME
    branches: dict[str, Branch] = Field(default_factory=dict)


class StateManager:
    """Load, mutate and persist the branch state for a project."""

    def __init__(self, project_root: Path) -> None:
        self.project_root = Path(project_root)
        self.state_dir = self.project_root / STATE_DIR
        self.state_file = self.state_dir / STATE_FILE
        self._state: State | None = None
        #: Where `load` moved a state file it could not read, if that happened.
        self.corrupt_backup: Path | None = None

    def load(self) -> State:
        """Load state from disk ; return empty state if missing or corrupt."""
        if not self.state_file.is_file():
            self._state = State()
            return self._state

        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            self._state = State.model_validate(data)
        except ValueError:  # bad encoding, bad JSON or unexpected fields
            self._set_aside_corrupt()
            self._state = State()
        return self._state

    def save(self, state: State | None = None) -> None:
        """Write the in-memory state to disk, atomically : a failed write keeps the old file."""
        if state is not None:
            self._state = state
        if self._state is None:
            raise RuntimeError("No state loaded — call load() first")
        self.state_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_dir / f"{STATE_FILE}.{os.getpid()}.tmp"
        try:
            tmp.write_text(
                self._state.model_dump_json(indent=2, exclude_none=False), encoding="utf-8"
            )
            os.replace(tmp, self.state_file)
        finally:
            tmp.unlink(missing_ok=True)

    def add_branch(
        self,
        name: str,
        session_id: str,
        parent: str | None,
        intent: Intent | None,
        description: str | None,
    ) -> Branch:
        state = self._ensure_loaded()
        if name in state.branches:
            raise ValueError(f"branch {name!r} already exists")
        if parent is not None and parent not in state.branches:
            raise ValueError(f"unknown parent branch {parent!r}")

        branch = Branch(
            name=name,
            session_id=session_id,
            parent=parent,
            intent=intent,
            description=description,
        )
        state.branches[name] = branch
        if parent is not None:
            state.branches[parent].children.append(name)
        self.save()
        return branch

    def merge_branch(self, name: str, merge_id: str) -> Branch:
        state = self._ensure_loaded()
        branch = self._get_branch(state, name)
        if branch.status == BranchStatus.MERGED:
            raise ValueError(f"branch {name!r} already merged")
        branch.status = BranchStatus.MERGED
        branch.merge_id = merge_id
        branch.merged_at = _utc_now_iso()
        self.save()
        return branch

    def throw_branch(self, name: str) -> Branch:
        state = self._ensure_loaded()
        branch = self._get_branch(state, name)
        branch.status = BranchStatus.THROWN
        self.save()
        return branch

    def record_pause(self, branch_name: str, pause_id: str) -> Branch:
        """Increment resume_count and store last_pause_id on the branch."""
        state = self._ensure_loaded()
        branch = self._get_branch(state, branch_name)
        branch.resume_count += 1
        branch.last_pause_id = pause_id
        self.save()
        return branch

    def switch_branch(self, name: str) -> None:
        state = self._ensure_loaded()
        if name not in state.branches:
            raise ValueError(f"unknown branch {name!r}")
        state.current_branch = name
        self.save()

    def remove_branch(self, name: str) -> None:
        """Remove a branch entry from state entirely.

        Does not touch the underlying `.jsonl` file — only the branch tree metadata.
        If the branch has children, they become orphans (their `parent` is cleared).
        If the branch is the current one, current_branch falls back to its parent or `main`.
        """
        state = self._ensure_loaded()
        if name not in state.branches:
            raise ValueError(f"unknown branch {name!r}")
        branch = state.branches[name]
        if branch.parent and branch.parent in state.branches:
            state.branches[branch.parent].children = [
                c for c in state.branches[branch.parent].children if c != name
            ]
        for child_name in branch.children:
            if child_name in state.branches:
                state.branches[child_name].parent = None
        if state.current_branch == name:
            state.current_branch = branch.parent or DEFAULT_BRANCH_NAME
        del state.branches[name]
        self.save()

    def _ensure_loaded(self) -> State:
        if self._state is None:
            return self.load()
        return self._state

    def _get_branch(self, state: State, name: str) -> Branch:
        if name not in state.branches:
            raise ValueError(f"unknown branch {name!r}")
        return state.branches[name]

    def _set_aside_corrupt(self) -> None:
        self.corrupt_backup = self.state_dir / f"{STATE_FILE}.bak-{int(time.time())}"
        os.replace(self.state_file, self.corrupt_backup)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
