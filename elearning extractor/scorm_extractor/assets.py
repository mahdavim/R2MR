from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote


@dataclass
class AssetResolver:
    scorm_root: Path
    output_root: Path

    def __post_init__(self) -> None:
        self.assets_root = self.scorm_root / "assets"
        self.by_name: dict[str, list[Path]] = {}
        self.by_relative: dict[str, Path] = {}
        if self.assets_root.exists():
            for path in self.assets_root.rglob("*"):
                if not path.is_file():
                    continue
                rel = path.relative_to(self.assets_root).as_posix()
                self.by_relative[rel.lower()] = path
                self.by_name.setdefault(path.name.lower(), []).append(path)

    def resolve(self, media: dict[str, Any]) -> Path | None:
        for key in ("crushedKey", "url", "key", "src", "poster", "filename", "originalUrl"):
            value = media.get(key)
            if isinstance(value, str):
                resolved = self.resolve_string(value)
                if resolved:
                    return resolved
        return None

    def resolve_string(self, value: str) -> Path | None:
        if not value or value.startswith(("http://", "https://", "data:")):
            return None
        value = unquote(value).replace("\\", "/").strip("/")
        candidates = [
            self.scorm_root / value,
            self.assets_root / value,
        ]
        parts = value.split("/")
        for index, part in enumerate(parts):
            if part == "assets":
                candidates.append(self.assets_root.joinpath(*parts[index + 1 :]))
            if part == "courses" and index + 2 < len(parts):
                candidates.append(self.assets_root.joinpath(*parts[index + 2 :]))
        candidates.append(self.assets_root / Path(value).name)

        for candidate in candidates:
            if candidate.exists() and candidate.is_file():
                return candidate
        return self.by_relative.get(value.lower()) or self._by_basename(Path(value).name)

    def _by_basename(self, name: str) -> Path | None:
        matches = self.by_name.get(name.lower(), [])
        return matches[0] if matches else None

    def copy_file(self, source: Path, subfolder: str) -> str:
        if self.assets_root in source.parents:
            relative = source.relative_to(self.assets_root)
        else:
            relative = Path(source.name)
        target = self.output_root / subfolder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            shutil.copy2(source, target)
        return target.relative_to(self.output_root).as_posix()

    def copy_directory(self, source: Path, subfolder: str) -> str:
        target = self.output_root / subfolder / source.name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(source, target)
        return target.relative_to(self.output_root).as_posix()

