"""Match mods between two packs and compute added / removed / changed."""

from __future__ import annotations

from dataclasses import dataclass, field

from .parser import Mod, Pack


@dataclass
class Change:
    old: Mod
    new: Mod

    @property
    def name(self) -> str:
        return self.new.name if not self.new.name.startswith("CurseForge project ") else self.old.name


@dataclass
class DiffResult:
    old: Pack
    new: Pack
    added: list[Mod] = field(default_factory=list)
    removed: list[Mod] = field(default_factory=list)
    changed: list[Change] = field(default_factory=list)
    unchanged: list[tuple[Mod, Mod]] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.removed or self.changed)

    def to_dict(self) -> dict:
        def pack_info(p: Pack) -> dict:
            return {
                "path": p.path,
                "type": p.kind,
                "name": p.name,
                "minecraft": p.minecraft,
                "loader": p.loader,
                "mod_count": len(p.mods),
            }

        return {
            "old": pack_info(self.old),
            "new": pack_info(self.new),
            "summary": {
                "added": len(self.added),
                "removed": len(self.removed),
                "changed": len(self.changed),
                "unchanged": len(self.unchanged),
            },
            "added": [m.to_dict() for m in self.added],
            "removed": [m.to_dict() for m in self.removed],
            "changed": [
                {
                    "key": c.new.key,
                    "name": c.name,
                    "old_version": c.old.version,
                    "new_version": c.new.version,
                }
                for c in self.changed
            ],
        }


def _sort_key(m: Mod) -> tuple[str, str]:
    return (m.name.lower(), m.key)


def _same_version(a: Mod, b: Mod) -> bool:
    """Decide whether a matched pair is the same version."""
    # Same file contents => same mod, regardless of naming.
    if a.sha1 and b.sha1 and a.sha1 == b.sha1:
        return True
    # Two CurseForge entries: compare fileIDs.
    if a.source == "curseforge" and b.source == "curseforge" and a.file_id and b.file_id:
        return a.file_id == b.file_id
    # Two Modrinth entries with no filename version: compare Modrinth version IDs.
    if a.source == "modrinth" and b.source == "modrinth":
        if a.version.startswith("version ") or b.version.startswith("version "):
            if a.file_id and b.file_id:
                return a.file_id == b.file_id
    # CurseForge manifests only store fileIDs ("file 123"), which cannot be
    # compared with a real version string from a JAR or .mrpack. Without file
    # contents to compare, treat the matched mod as unchanged.
    if a.version.startswith("file ") != b.version.startswith("file "):
        return True
    if a.version and b.version:
        return a.version.lower() == b.version.lower()
    # Fall back to filename comparison when versions could not be determined.
    if a.filename and b.filename:
        return a.filename.lower() == b.filename.lower()
    return a.version == b.version


def diff_packs(old: Pack, new: Pack) -> DiffResult:
    result = DiffResult(old=old, new=new)
    old_mods = list(old.mods)
    new_mods = list(new.mods)
    old_used = [False] * len(old_mods)
    new_used = [False] * len(new_mods)
    pairs: list[tuple[int, int]] = []

    # Pass 1: identical primary keys.
    index: dict[str, list[int]] = {}
    for i, m in enumerate(old_mods):
        index.setdefault(m.key, []).append(i)
    for j, n in enumerate(new_mods):
        for i in index.get(n.key, []):
            if not old_used[i]:
                old_used[i] = new_used[j] = True
                pairs.append((i, j))
                break

    # Pass 2: identical file contents (sha1).
    sha_index: dict[str, list[int]] = {}
    for i, m in enumerate(old_mods):
        if not old_used[i] and m.sha1:
            sha_index.setdefault(m.sha1, []).append(i)
    for j, n in enumerate(new_mods):
        if new_used[j] or not n.sha1:
            continue
        for i in sha_index.get(n.sha1, []):
            if not old_used[i]:
                old_used[i] = new_used[j] = True
                pairs.append((i, j))
                break

    # Pass 3: overlapping aliases (mod id, filename-derived name, display name, slug).
    for j, n in enumerate(new_mods):
        if new_used[j]:
            continue
        best = None
        for i, m in enumerate(old_mods):
            if old_used[i]:
                continue
            if m.aliases & n.aliases:
                best = i
                break
        if best is not None:
            old_used[best] = new_used[j] = True
            pairs.append((best, j))

    for i, j in pairs:
        a, b = old_mods[i], new_mods[j]
        if _same_version(a, b):
            result.unchanged.append((a, b))
        else:
            result.changed.append(Change(a, b))
    result.removed = [m for i, m in enumerate(old_mods) if not old_used[i]]
    result.added = [m for j, m in enumerate(new_mods) if not new_used[j]]

    result.added.sort(key=_sort_key)
    result.removed.sort(key=_sort_key)
    result.changed.sort(key=lambda c: (c.name.lower(), c.new.key))
    return result
