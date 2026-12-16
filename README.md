# modpack-diff

[![Tests](https://github.com/clipsv3/modpack-diff/actions/workflows/tests.yml/badge.svg)](https://github.com/clipsv3/modpack-diff/actions/workflows/tests.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Compare two Minecraft modpack sources and get a clear list of **added**, **removed** and **version-changed** mods.

Works with any combination of:

- **CurseForge** exports (`.zip`) or a `manifest.json` (or an extracted export folder)
- **Modrinth** packs (`.mrpack`, including `.mrpack` files renamed to `.zip`)
- a **`mods/` directory** of `.jar` files (or a pack/instance folder that contains `mods/`)

Zero third-party dependencies: Python 3.10+ standard library only.

## Install

From a clone of this repository:

```bash
git clone https://github.com/clipsv3/modpack-diff.git
cd modpack-diff
pip install .
```

Or run it straight from the source tree without installing:

```bash
python -m modpack_diff OLD NEW
```

## Usage

```text
modpack-diff [-h] [--json | --markdown] [--show-unchanged] [--exit-zero] [--version] old new
```

```bash
# Two mods folders (or instance folders containing mods/)
modpack-diff ./old-instance/mods ./new-instance/mods

# Two CurseForge exports
modpack-diff pack-v1.2.zip pack-v1.3.zip

# CurseForge manifest.json files
modpack-diff old/manifest.json new/manifest.json

# Two Modrinth packs
modpack-diff pack-1.0.mrpack pack-1.1.mrpack

# Mix formats: what changed between a CurseForge export and an installed mods folder
modpack-diff pack-v1.2.zip ~/.minecraft/instances/MyPack/mods

# Markdown for changelogs or PR comments
modpack-diff old.zip new.zip --markdown

# JSON for scripts and CI
modpack-diff old.mrpack new.mrpack --json

# Also list mods that did not change
modpack-diff old new --show-unchanged
```

### Exit codes

| Code | Meaning |
| ---- | ------- |
| 0 | The two sources have the same mods and versions |
| 1 | Differences were found (use `--exit-zero` to always exit 0) |
| 2 | Error, e.g. a missing or unrecognised source |

## Example output

```text
$ modpack-diff v1/mods v2/mods
Comparing v1/mods (jars, 3 mods)
     with v2/mods (jars, 3 mods)

Added (1):
  + Sodium 0.6.0

Removed (1):
  - AppleSkin 3.0.5

Changed (1):
  ~ Create: 6.0.4 -> 6.0.6

Summary: 1 added, 1 removed, 1 changed, 1 unchanged
```

```markdown
$ modpack-diff v1/mods v2/mods --markdown
## Modpack diff

**Old:** v1/mods (3 mods)
**New:** v2/mods (3 mods)

**1 added, 1 removed, 1 changed, 1 unchanged**

### Added (1)

- Sodium 0.6.0

### Removed (1)

- AppleSkin 3.0.5

### Changed (1)

| Mod | Old | New |
| --- | --- | --- |
| Create | 6.0.4 | 6.0.6 |
```

```json
$ modpack-diff v1/mods v2/mods --json
{
  "old": { "path": "v1/mods", "type": "jars", "name": "mods", "minecraft": "", "loader": "", "mod_count": 3 },
  "new": { "path": "v2/mods", "type": "jars", "name": "mods", "minecraft": "", "loader": "", "mod_count": 3 },
  "summary": { "added": 1, "removed": 1, "changed": 1, "unchanged": 1 },
  "added": [
    { "key": "sodium", "name": "Sodium", "version": "0.6.0", "filename": "sodium-neoforge-0.6.0.jar" }
  ],
  "removed": [
    { "key": "appleskin", "name": "AppleSkin", "version": "3.0.5", "filename": "appleskin-neoforge-mc1.21.1-3.0.5.jar" }
  ],
  "changed": [
    { "key": "create", "name": "Create", "old_version": "6.0.4", "new_version": "6.0.6" }
  ]
}
```

## How mods are identified

- **JAR files**: the mod ID, display name and version are read from `fabric.mod.json`, `quilt.mod.json`, `META-INF/neoforge.mods.toml` or `META-INF/mods.toml` inside the JAR. If a JAR has no metadata, the name and version are parsed from the filename (e.g. `jei-1.21.1-neoforge-19.21.0.247.jar`).
- **Modrinth `.mrpack`**: mods are read from `modrinth.index.json` (file path, Modrinth project ID from the download URL, SHA-1) plus any JARs in `overrides/mods`. The version comes from the filename.
- **CurseForge**: mods are read from `manifest.json` as `projectID` + `fileID` pairs. If the export contains `modlist.html`, mod names are taken from it. JARs bundled in `overrides/mods` are read like normal mod JARs.

Mods are matched between the two sources by mod ID, then by identical file contents (SHA-1), then by name/slug aliases, so cross-format comparisons (e.g. CurseForge export vs. `mods/` folder) work when names can be resolved.

### Limitations

- A CurseForge `manifest.json` only stores numeric project and file IDs. Without `modlist.html`, mods are shown as `CurseForge project <id>` and versions as `file <fileID>`. When comparing two CurseForge manifests, a changed `fileID` means the mod was updated.
- When a CurseForge manifest entry (version known only as a file ID) is matched against a JAR or Modrinth entry, the versions cannot be compared directly, so the mod is reported as unchanged unless both sides have file contents with different SHA-1 hashes.
- Only files under `mods/` are compared; resource packs, shader packs and config files are ignored.

## Development

```bash
python -m unittest discover -s tests -v
```

## License

[MIT](LICENSE) (c) 2026 modpack-diff contributors
