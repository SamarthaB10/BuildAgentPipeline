"""JSON-per-project persistence. (Spec §11)

The whole ``ProjectState`` is written on every checkpoint via an atomic
temp-then-rename, so a crash mid-write never corrupts the checkpoint. Resume is
just ``load(project_id)`` and continue the loop.
"""

from __future__ import annotations

from pathlib import Path

from .models import ProjectState


class JSONStateStore:
    def __init__(self, data_dir: str):
        self.root = Path(data_dir)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, project_id: str) -> Path:
        return self.root / f"{project_id}.json"

    def save(self, state: ProjectState) -> None:
        # write to temp then rename = atomic, crash-safe checkpoint
        p = self._path(state.project_id)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(state.model_dump_json(indent=2))
        tmp.replace(p)

    def load(self, project_id: str) -> ProjectState:
        return ProjectState.model_validate_json(self._path(project_id).read_text())

    def exists(self, project_id: str) -> bool:
        return self._path(project_id).exists()

    def list_projects(self) -> list[str]:
        return [p.stem for p in self.root.glob("*.json")]
