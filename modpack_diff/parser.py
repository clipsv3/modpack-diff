"""Read modpack sources into a uniform list of mods.

Supported sources:

* a directory of .jar files, or a pack root containing mods/
* a CurseForge export (.zip) or its manifest.json
* a Modrinth pack (.mrpack)

Only the Python standard library is used.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

try:  # Python 3.11+
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    tomllib = None  # type: ignore[assignment]


class ModpackError(Exception):
    """Raised when a source cannot be read or recognised."""


@dataclass
class Mod:
    """A single mod found in a modpack source."""

    key: str
    name: str
    version: str = ""
    filename: str = ""
    project_id: str = ""
    file_id: str = ""
    sha1: str = ""
    source: str = ""
    aliases: set[str] = field(default_factory=set)

    def to_dict(self) -> dict:
        d = {"key": self.key, "name": self.name, "version": self.version}
        if self.filename:
            d["filename"] = self.filename
        return d


@dataclass
class Pack:
    path: str
    kind: str  # "jars" | "curseforge" | "modrinth"
    name: str = ""
    minecraft: str = ""
    loader: str = ""
    mods: list[Mod] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Name / version helpers
# ---------------------------------------------------------------------------

_JAR_EXT = re.compile(r"\.jar(\.disabled)?$", re.IGNORECASE)
_MC_VERSION = re.compile(r"^v?1\.\d+(\.\d+)?([.-].*)?$", re.IGNORECASE)
_MC_TAG = re.compile(r"^mc[-_]?1\.\d+", re.IGNORECASE)
_VERSION_START = re.compile(r"^v?\d")
_LOADERS = {
    "forge", "neoforge", "fabric", "quilt", "neoforged", "fabricmc", "all",
    "universal", "release", "client", "server",
}


def normalize(text: str) -> str:
    """Lowercase and drop everything except letters and digits."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def split_filename(filename: str) -> tuple[str, str]:
    """Best-effort split of a mod JAR filename into (name, version).

    Examples::

        create-1.21.1-6.0.6.jar            -> ("create", "6.0.6")
        jei-1.21.1-neoforge-19.21.0.247.jar -> ("jei", "19.21.0.247")
        sodium-fabric-0.6.0+mc1.21.1.jar   -> ("sodium", "0.6.0+mc1.21.1")
        Iris-1.8.1+1.21.1-neoforge.jar     -> ("Iris", "1.8.1+1.21.1")
    """
    stem = _JAR_EXT.sub("", Path(filename).name)
    # Drop bracketed prefixes such as "[1.21.1] " or "(NeoForge) ".
    stem = re.sub(r"^\s*(\[[^\]]*\]|\([^)]*\))\s*[-_ ]*", "", stem)
    tokens = [t.strip("[]()") for t in re.split(r"[-_ ]+", stem)]
    tokens = [t for t in tokens if t]
    if not tokens:
        return stem, ""

    name_tokens: list[str] = [tokens[0]]
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if (
            t.lower() in _LOADERS
            or _MC_VERSION.match(t)
            or _MC_TAG.match(t)
            or _VERSION_START.match(t)
        ):
            break
        name_tokens.append(t)
        i += 1

    rest = tokens[i:]
    # Drop leading Minecraft-version and loader tokens that sit before the real version.
    while rest:
        t = rest[0]
        later = rest[1:]
        later_has_version = any(
            _VERSION_START.match(x) and x.lower() not in _LOADERS for x in later
        )
        if t.lower() in _LOADERS:
            if later:
                rest = later
                continue
            rest = []
            break
        if _MC_TAG.match(t):
            rest = later
            continue
        if _MC_VERSION.match(t) and later_has_version:
            rest = later
            continue
        break

    # Drop trailing loader / mc tags.
    while rest and (rest[-1].lower() in _LOADERS or _MC_TAG.match(rest[-1])):
        rest = rest[:-1]

    return "-".join(name_tokens), "-".join(rest)


# ---------------------------------------------------------------------------
# JAR metadata
# ---------------------------------------------------------------------------

def _clean_version(v: object) -> str:
    s = str(v or "").strip()
    if not s or s.startswith("$" + "{"):
        return ""
    return s


_TOML_MOD = re.compile(r"\[\[mods\]\](.*?)(?=\n\s*\[\[|\Z)", re.DOTALL)


def _toml_field(block: str, name: str) -> str:
    pattern = r"^\s*" + name + r"\s*=\s*(?:\"([^\"]*)\"|'([^']*)')"
    m = re.search(pattern, block, re.MULTILINE)
    if not m:
        return ""
    return (m.group(1) if m.group(1) is not None else m.group(2) or "").strip()


def _parse_mods_toml(text: str) -> dict:
    if tomllib is not None:
        try:
            data = tomllib.loads(text)
            mods = data.get("mods") or []
            if mods and isinstance(mods, list) and isinstance(mods[0], dict):
                first = mods[0]
                return {
                    "id": str(first.get("modId", "")),
                    "name": str(first.get("displayName", "")),
                    "version": _clean_version(first.get("version", "")),
                }
        except Exception:
            pass
    m = _TOML_MOD.search(text)
    block = m.group(1) if m else text
    return {
        "id": _toml_field(block, "modId"),
        "name": _toml_field(block, "displayName"),
        "version": _clean_version(_toml_field(block, "version")),
    }


def _parse_fabric_json(text: str) -> dict:
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    if "quilt_loader" in data and isinstance(data["quilt_loader"], dict):
        ql = data["quilt_loader"]
        md = ql.get("metadata") if isinstance(ql.get("metadata"), dict) else {}
        return {
            "id": str(ql.get("id", "")),
            "name": str(md.get("name", "") or ""),
            "version": _clean_version(ql.get("version", "")),
        }
    name = data.get("name", "")
    return {
        "id": str(data.get("id", "")),
        "name": name if isinstance(name, str) else "",
        "version": _clean_version(data.get("version", "")),
    }


def read_jar_metadata(data: bytes) -> dict:
    """Return {"id", "name", "version"} from a mod JAR's metadata (may be empty)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            for candidate in ("fabric.mod.json", "quilt.mod.json"):
                if candidate in names:
                    # utf-8-sig also accepts metadata saved with a UTF-8 BOM.
                    meta = _parse_fabric_json(zf.read(candidate).decode("utf-8-sig", "replace"))
                    if meta.get("id"):
                        return meta
            for candidate in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                if candidate in names:
                    meta = _parse_mods_toml(zf.read(candidate).decode("utf-8-sig", "replace"))
                    if meta.get("id"):
                        return meta
    except (zipfile.BadZipFile, OSError, RuntimeError):
        pass
    return {}


def mod_from_jar(filename: str, data: bytes | None) -> Mod:
    fname_name, fname_version = split_filename(filename)
    meta = read_jar_metadata(data) if data else {}
    mod_id = str(meta.get("id", "") or "")
    name = meta.get("name") or fname_name
    version = meta.get("version") or fname_version
    key = normalize(mod_id) or normalize(fname_name)
    aliases = {a for a in (normalize(mod_id), normalize(fname_name), normalize(name)) if a}
    sha1 = hashlib.sha1(data).hexdigest() if data else ""
    return Mod(
        key=key or normalize(filename),
        name=name or filename,
        version=version,
        filename=Path(filename).name,
        sha1=sha1,
        source="jar",
        aliases=aliases or {normalize(filename)},
    )


# ---------------------------------------------------------------------------
# Source loading
# ---------------------------------------------------------------------------

def _is_mod_jar(name: str) -> bool:
    return bool(_JAR_EXT.search(name)) and "__MACOSX" not in name


def _load_jar_dir(path: Path) -> Pack:
    mods_dir = path / "mods" if (path / "mods").is_dir() else path
    mods = []
    for p in sorted(mods_dir.iterdir()):
        if p.is_file() and _is_mod_jar(p.name):
            mods.append(mod_from_jar(p.name, p.read_bytes()))
    return Pack(path=str(path), kind="jars", name=path.name, mods=mods)


def _override_jars(zf: zipfile.ZipFile, overrides: str) -> dict[str, bytes]:
    """Map mods/<file>.jar (relative to the overrides dir) -> bytes."""
    out: dict[str, bytes] = {}
    prefix = overrides.strip("/") + "/mods/" if overrides else "mods/"
    for info in zf.infolist():
        n = info.filename
        if n.startswith(prefix) and "/" not in n[len(prefix):] and _is_mod_jar(n):
            out["mods/" + n[len(prefix):]] = zf.read(info)
    return out


_MODLIST_LINK = re.compile(
    r"<a\s+href=\"https?://(?:www\.)?curseforge\.com/minecraft/(?:mc-mods|shaders|texture-packs|mc-addons)/([^\"/?]+)\"[^>]*>([^<]*)</a>",
    re.IGNORECASE,
)


def _parse_curseforge_manifest(
    manifest: dict, jars: dict[str, bytes] | None = None, modlist_html: str = ""
) -> list[Mod]:
    jars = jars or {}
    slugs = [(slug, label.strip()) for slug, label in _MODLIST_LINK.findall(modlist_html)]
    mods: list[Mod] = []
    for entry in manifest.get("files", []) or []:
        if not isinstance(entry, dict):
            continue
        pid = str(entry.get("projectID", "") or "")
        fid = str(entry.get("fileID", "") or "")
        if not pid:
            continue
        mods.append(
            Mod(
                key="cf:" + pid,
                name="CurseForge project " + pid,
                version=("file " + fid) if fid else "",
                project_id=pid,
                file_id=fid,
                source="curseforge",
                aliases={"cf:" + pid},
            )
        )

    # CurseForge's modlist.html lists projects in the same order as manifest "files".
    if slugs and len(slugs) == len(mods):
        for mod, (slug, label) in zip(mods, slugs):
            mod.name = label or slug
            mod.aliases.update({normalize(slug), normalize(label)} - {""})

    extra: list[Mod] = []
    for rel, data in sorted(jars.items()):
        jar = mod_from_jar(rel, data)
        target = next((m for m in mods if jar.aliases & m.aliases), None)
        if target is not None:
            target.filename = jar.filename
            target.sha1 = jar.sha1
            target.aliases |= jar.aliases
            if target.name.startswith("CurseForge project ") and jar.name:
                target.name = jar.name
            if jar.version:
                target.version = jar.version
        else:
            extra.append(jar)
    mods.extend(extra)
    return mods


def _pack_from_cf_manifest(path: Path, manifest: dict, jars: dict[str, bytes], html: str) -> Pack:
    if not isinstance(manifest, dict):
        raise ModpackError(str(path) + ": manifest.json is not a JSON object")
    mc = manifest.get("minecraft") or {}
    loaders = mc.get("modLoaders") or [] if isinstance(mc, dict) else []
    loader = next((l.get("id", "") for l in loaders if isinstance(l, dict) and l.get("primary")), "")
    if not loader and loaders and isinstance(loaders[0], dict):
        loader = loaders[0].get("id", "")
    return Pack(
        path=str(path),
        kind="curseforge",
        name=str(manifest.get("name", "") or ""),
        minecraft=str(mc.get("version", "") or "") if isinstance(mc, dict) else "",
        loader=str(loader or ""),
        mods=_parse_curseforge_manifest(manifest, jars, html),
    )


def _load_curseforge_zip(path: Path) -> Pack:
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ModpackError(str(path) + ": not a valid zip archive") from exc
    with zf:
        names = set(zf.namelist())
        manifest_name = "manifest.json"
        if manifest_name not in names:
            candidates = [n for n in names if n.endswith("/manifest.json") and n.count("/") == 1]
            if not candidates:
                raise ModpackError(str(path) + ": no manifest.json found in zip")
            manifest_name = sorted(candidates)[0]
        root = manifest_name[: -len("manifest.json")]
        try:
            manifest = json.loads(zf.read(manifest_name).decode("utf-8-sig"))
        except ValueError as exc:
            raise ModpackError(str(path) + ": manifest.json is not valid JSON") from exc
        overrides = str((manifest.get("overrides") if isinstance(manifest, dict) else "") or "overrides")
        jars = _override_jars(zf, root + overrides)
        html = ""
        if root + "modlist.html" in names:
            html = zf.read(root + "modlist.html").decode("utf-8", "replace")
    return _pack_from_cf_manifest(path, manifest, jars, html)


def _load_curseforge_manifest_file(path: Path) -> Pack:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ModpackError(str(path) + ": manifest.json is not valid JSON") from exc
    jars: dict[str, bytes] = {}
    overrides = str((manifest.get("overrides") if isinstance(manifest, dict) else "") or "overrides")
    odir = path.parent / overrides / "mods"
    if odir.is_dir():
        for p in sorted(odir.iterdir()):
            if p.is_file() and _is_mod_jar(p.name):
                jars["mods/" + p.name] = p.read_bytes()
    html = ""
    ml = path.parent / "modlist.html"
    if ml.is_file():
        html = ml.read_text(encoding="utf-8", errors="replace")
    return _pack_from_cf_manifest(path, manifest, jars, html)


_MODRINTH_DL = re.compile(r"cdn\.modrinth\.com/data/([^/]+)/versions/([^/]+)/", re.IGNORECASE)


def _load_mrpack(path: Path) -> Pack:
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ModpackError(str(path) + ": not a valid .mrpack archive") from exc
    with zf:
        try:
            index = json.loads(zf.read("modrinth.index.json").decode("utf-8-sig"))
        except KeyError as exc:
            raise ModpackError(str(path) + ": no modrinth.index.json in archive") from exc
        except ValueError as exc:
            raise ModpackError(str(path) + ": modrinth.index.json is not valid JSON") from exc
        overrides: dict[str, bytes] = {}
        for info in zf.infolist():
            for r in ("overrides/", "client-overrides/", "server-overrides/"):
                if info.filename.startswith(r) and not info.is_dir():
                    overrides.setdefault(info.filename[len(r):], zf.read(info))

    if not isinstance(index, dict):
        raise ModpackError(str(path) + ": modrinth.index.json is not a JSON object")

    mods: list[Mod] = []
    indexed_paths: set[str] = set()
    for f in index.get("files", []) or []:
        if not isinstance(f, dict):
            continue
        rel = str(f.get("path", ""))
        indexed_paths.add(rel)
        parts = rel.split("/")
        if len(parts) < 2 or parts[0] != "mods" or not _is_mod_jar(rel):
            continue
        env = f.get("env") or {}
        if isinstance(env, dict) and env.get("client") == "unsupported" and env.get("server") == "unsupported":
            continue
        filename = parts[-1]
        data = overrides.get(rel)
        fname_name, fname_version = split_filename(filename)
        meta = read_jar_metadata(data) if data else {}
        project = version_id = ""
        for url in f.get("downloads", []) or []:
            m = _MODRINTH_DL.search(str(url))
            if m:
                project, version_id = m.group(1), m.group(2)
                break
        sha1 = str((f.get("hashes") or {}).get("sha1", "") or "")
        version = meta.get("version") or fname_version or (("version " + version_id) if version_id else "")
        mod_id = normalize(str(meta.get("id", "") or ""))
        key = mod_id or ("mr:" + project if project else normalize(fname_name))
        aliases = {normalize(fname_name), mod_id, normalize(str(meta.get("name", "") or ""))} - {""}
        if project:
            aliases.add("mr:" + project)
        mods.append(
            Mod(
                key=key,
                name=str(meta.get("name") or fname_name or filename),
                version=version,
                filename=filename,
                project_id=project,
                file_id=version_id,
                sha1=sha1,
                source="modrinth",
                aliases=aliases or {normalize(filename)},
            )
        )

    for rel, data in sorted(overrides.items()):
        parts = rel.split("/")
        if len(parts) == 2 and parts[0] == "mods" and _is_mod_jar(rel) and rel not in indexed_paths:
            mods.append(mod_from_jar(rel, data))

    deps = index.get("dependencies") or {}
    if not isinstance(deps, dict):
        deps = {}
    loader = next((k for k in deps if k != "minecraft"), "")
    return Pack(
        path=str(path),
        kind="modrinth",
        name=str(index.get("name", "") or ""),
        minecraft=str(deps.get("minecraft", "") or ""),
        loader=loader,
        mods=mods,
    )


def load_pack(path: str | Path) -> Pack:
    """Detect the type of path and load its mods."""
    p = Path(path).expanduser()
    if not p.exists():
        raise ModpackError(str(path) + ": no such file or directory")

    if p.is_dir():
        if (p / "modrinth.index.json").is_file():
            raise ModpackError(
                str(path) + ": looks like an extracted .mrpack; zip it back into a .mrpack first"
            )
        if (p / "manifest.json").is_file():
            return _load_curseforge_manifest_file(p / "manifest.json")
        return _load_jar_dir(p)

    suffix = p.suffix.lower()
    if p.name.lower() == "manifest.json" or suffix == ".json":
        return _load_curseforge_manifest_file(p)
    if suffix == ".mrpack":
        return _load_mrpack(p)
    if suffix == ".zip":
        try:
            with zipfile.ZipFile(p) as zf:
                names = set(zf.namelist())
        except zipfile.BadZipFile as exc:
            raise ModpackError(str(path) + ": not a valid zip archive") from exc
        if "modrinth.index.json" in names:
            return _load_mrpack(p)
        return _load_curseforge_zip(p)
    if suffix == ".jar":
        raise ModpackError(str(path) + ": pass the mods/ directory, not a single JAR")
    raise ModpackError(
        str(path) + ": unrecognised source (expected a mods/ directory, CurseForge .zip/"
        "manifest.json, or Modrinth .mrpack)"
    )
