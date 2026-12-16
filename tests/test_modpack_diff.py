"""Tests for modpack-diff (standard-library unittest only)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modpack_diff.cli import main  # noqa: E402
from modpack_diff.diff import diff_packs  # noqa: E402
from modpack_diff.parser import ModpackError, load_pack, split_filename  # noqa: E402


def make_jar(path: Path, mod_id: str | None = None, version: str | None = None,
             name: str | None = None, kind: str = "neoforge", salt: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("dummy.class", "x" + salt)
        if mod_id is None:
            return
        if kind == "neoforge":
            zf.writestr(
                "META-INF/neoforge.mods.toml",
                'modLoader="javafml"\nloaderVersion="[4,)"\n\n[[mods]]\nmodId="'
                + mod_id + '"\nversion="' + (version or "$" + "{file.jarVersion}")
                + '"\ndisplayName="' + (name or mod_id) + '"\n',
            )
        elif kind == "forge":
            zf.writestr(
                "META-INF/mods.toml",
                '[[mods]]\nmodId="' + mod_id + '"\nversion="' + (version or "1.0")
                + '"\ndisplayName="' + (name or mod_id) + '"\n',
            )
        elif kind == "fabric":
            zf.writestr(
                "fabric.mod.json",
                json.dumps({"schemaVersion": 1, "id": mod_id, "version": version or "1.0",
                            "name": name or mod_id}),
            )


def run_cli(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


class TempDirCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()


class FilenameTests(unittest.TestCase):
    def test_split_filename(self) -> None:
        cases = {
            "create-1.21.1-6.0.6.jar": ("create", "6.0.6"),
            "jei-1.21.1-neoforge-19.21.0.247.jar": ("jei", "19.21.0.247"),
            "sodium-fabric-0.6.0+mc1.21.1.jar": ("sodium", "0.6.0+mc1.21.1"),
            "Iris-1.8.1+1.21.1-neoforge.jar": ("Iris", "1.8.1+1.21.1"),
            "somemod-1.2.3.jar": ("somemod", "1.2.3"),
            "createbigcannons-5.11.7+mc.1.21.1.jar": ("createbigcannons", "5.11.7+mc.1.21.1"),
            "[1.21.1] Something.jar": ("Something", ""),
            "sodium-0.6.0.jar.disabled": ("sodium", "0.6.0"),
        }
        for filename, expected in cases.items():
            with self.subTest(filename=filename):
                self.assertEqual(split_filename(filename), expected)


class JarDirectoryTests(TempDirCase):
    def build(self) -> tuple[Path, Path]:
        old = self.tmp / "old" / "mods"
        new = self.tmp / "new" / "mods"
        # Unchanged (same metadata version)
        make_jar(old / "jei-1.21.1-neoforge-19.21.0.1.jar", "jei", "19.21.0.1", "Just Enough Items")
        make_jar(new / "jei-1.21.1-neoforge-19.21.0.1.jar", "jei", "19.21.0.1", "Just Enough Items")
        # Changed via neoforge.mods.toml
        make_jar(old / "create-1.21.1-6.0.4.jar", "create", "6.0.4", "Create")
        make_jar(new / "create-1.21.1-6.0.6.jar", "create", "6.0.6", "Create")
        # Changed via fabric.mod.json
        make_jar(old / "sodium-fabric-0.5.11.jar", "sodium", "0.5.11", "Sodium", kind="fabric")
        make_jar(new / "sodium-fabric-0.6.0.jar", "sodium", "0.6.0", "Sodium", kind="fabric")
        # Changed, version only in filename (no metadata)
        make_jar(old / "nocfg-1.0.0.jar", salt="a")
        make_jar(new / "nocfg-1.1.0.jar", salt="b")
        # Removed
        make_jar(old / "oldmod-2.0.jar", "oldmod", "2.0", "Old Mod", kind="forge")
        # Added
        make_jar(new / "createbigcannons-5.11.7+mc.1.21.1.jar", "createbigcannons", "5.11.7",
                 "Create Big Cannons")
        return old, new

    def test_jar_directory_diff(self) -> None:
        old, new = self.build()
        r = diff_packs(load_pack(old), load_pack(new))
        self.assertEqual(sorted(m.name for m in r.added), ["Create Big Cannons"])
        self.assertEqual(sorted(m.name for m in r.removed), ["Old Mod"])
        changed = {c.name: (c.old.version, c.new.version) for c in r.changed}
        self.assertEqual(
            changed,
            {"Create": ("6.0.4", "6.0.6"), "Sodium": ("0.5.11", "0.6.0"), "nocfg": ("1.0.0", "1.1.0")},
        )
        self.assertEqual(len(r.unchanged), 1)

    def test_pack_root_with_mods_subdir(self) -> None:
        old, new = self.build()
        r = diff_packs(load_pack(old.parent), load_pack(new.parent))
        self.assertEqual(len(r.added), 1)
        self.assertEqual(len(r.removed), 1)

    def test_identical_dirs_exit_zero(self) -> None:
        old, _ = self.build()
        code, out, _ = run_cli(str(old), str(old))
        self.assertEqual(code, 0)
        self.assertIn("No differences", out)

    def test_text_output_and_exit_code(self) -> None:
        old, new = self.build()
        code, out, _ = run_cli(str(old), str(new))
        self.assertEqual(code, 1)
        self.assertIn("Added (1):", out)
        self.assertIn("+ Create Big Cannons 5.11.7", out)
        self.assertIn("- Old Mod 2.0", out)
        self.assertIn("~ Create: 6.0.4 -> 6.0.6", out)
        self.assertIn("Summary: 1 added, 1 removed, 3 changed, 1 unchanged", out)
        code, _, _ = run_cli(str(old), str(new), "--exit-zero")
        self.assertEqual(code, 0)

    def test_missing_source(self) -> None:
        code, _, err = run_cli(str(self.tmp / "nope"), str(self.tmp))
        self.assertEqual(code, 2)
        self.assertIn("no such file", err)


def cf_manifest(files: list[tuple[int, int]], name: str = "Pack") -> dict:
    return {
        "minecraft": {"version": "1.21.1", "modLoaders": [{"id": "neoforge-21.1.267", "primary": True}]},
        "manifestType": "minecraftModpack",
        "manifestVersion": 1,
        "name": name,
        "version": "1.0",
        "author": "tester",
        "files": [{"projectID": p, "fileID": f, "required": True} for p, f in files],
        "overrides": "overrides",
    }


def modlist_html(entries: list[tuple[str, str]]) -> str:
    items = "".join(
        '<li><a href="https://www.curseforge.com/minecraft/mc-mods/' + slug + '">' + label + "</a></li>\n"
        for slug, label in entries
    )
    return "<ul>\n" + items + "</ul>\n"


class CurseForgeTests(TempDirCase):
    def write_zip(self, path: Path, manifest: dict, html: str = "", overrides: dict | None = None) -> None:
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("manifest.json", json.dumps(manifest))
            if html:
                zf.writestr("modlist.html", html)
            for rel, builder in (overrides or {}).items():
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w") as jar:
                    jar.writestr("dummy", rel)
                zf.writestr("overrides/mods/" + rel, buf.getvalue())

    def test_manifest_json_diff(self) -> None:
        old = self.tmp / "old_manifest.json"
        new = self.tmp / "new_manifest.json"
        old.write_text(json.dumps(cf_manifest([(100, 1), (200, 2), (300, 3)])))
        new.write_text(json.dumps(cf_manifest([(100, 1), (200, 9), (400, 4)])))
        r = diff_packs(load_pack(old), load_pack(new))
        self.assertEqual([m.project_id for m in r.added], ["400"])
        self.assertEqual([m.project_id for m in r.removed], ["300"])
        self.assertEqual([(c.old.version, c.new.version) for c in r.changed], [("file 2", "file 9")])
        self.assertEqual(len(r.unchanged), 1)

    def test_curseforge_zip_diff_with_modlist_names(self) -> None:
        old = self.tmp / "old.zip"
        new = self.tmp / "new.zip"
        self.write_zip(
            old,
            cf_manifest([(100, 1), (200, 2), (300, 3)]),
            modlist_html([("create", "Create"), ("jei", "Just Enough Items (JEI)"), ("appleskin", "AppleSkin")]),
        )
        self.write_zip(
            new,
            cf_manifest([(100, 5), (200, 2), (400, 4)]),
            modlist_html([("create", "Create"), ("jei", "Just Enough Items (JEI)"), ("sodium", "Sodium")]),
        )
        code, out, _ = run_cli(str(old), str(new))
        self.assertEqual(code, 1)
        self.assertIn("+ Sodium", out)
        self.assertIn("- AppleSkin", out)
        self.assertIn("~ Create: file 1 -> file 5", out)

    def test_curseforge_override_jars(self) -> None:
        old_dir = self.tmp / "oldpack"
        new_dir = self.tmp / "newpack"
        for d, ver in ((old_dir, "1.0"), (new_dir, "1.1")):
            (d / "overrides" / "mods").mkdir(parents=True)
            (d / "manifest.json").write_text(json.dumps(cf_manifest([(100, 1)])))
            make_jar(d / "overrides" / "mods" / ("customlib-" + ver + ".jar"), "customlib", ver, "Custom Lib")
        r = diff_packs(load_pack(old_dir), load_pack(new_dir))
        self.assertEqual([(c.name, c.old.version, c.new.version) for c in r.changed],
                         [("Custom Lib", "1.0", "1.1")])
        self.assertEqual(r.added, [])
        self.assertEqual(r.removed, [])

    def test_curseforge_vs_jar_dir_cross_format(self) -> None:
        cf = self.tmp / "pack.zip"
        self.write_zip(
            cf,
            cf_manifest([(100, 1), (200, 2)]),
            modlist_html([("create", "Create"), ("jei", "Just Enough Items (JEI)")]),
        )
        mods = self.tmp / "instance" / "mods"
        make_jar(mods / "create-1.21.1-6.0.6.jar", "create", "6.0.6", "Create")
        make_jar(mods / "sodium-0.6.0.jar", "sodium", "0.6.0", "Sodium", kind="fabric")
        r = diff_packs(load_pack(cf), load_pack(mods))
        self.assertEqual([m.name for m in r.added], ["Sodium"])
        self.assertEqual([m.name for m in r.removed], ["Just Enough Items (JEI)"])
        # Create matched across formats. The CurseForge side only knows "file 1",
        # which cannot be compared to "6.0.6", so it counts as unchanged.
        self.assertEqual(r.changed, [])
        self.assertEqual(len(r.unchanged), 1)


def mr_index(files: list[tuple[str, str, str]], overrides_extra: bool = False) -> dict:
    return {
        "formatVersion": 1,
        "game": "minecraft",
        "versionId": "1.0.0",
        "name": "MR Pack",
        "dependencies": {"minecraft": "1.21.1", "neoforge": "21.1.267"},
        "files": [
            {
                "path": "mods/" + filename,
                "hashes": {"sha1": sha1, "sha512": "0"},
                "downloads": ["https://cdn.modrinth.com/data/" + project + "/versions/abc123/" + filename],
                "fileSize": 1,
            }
            for filename, project, sha1 in files
        ],
    }


class ModrinthTests(TempDirCase):
    def write_mrpack(self, path: Path, index: dict, overrides: dict[str, bytes] | None = None) -> None:
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("modrinth.index.json", json.dumps(index))
            for rel, data in (overrides or {}).items():
                zf.writestr(rel, data)

    def test_mrpack_diff(self) -> None:
        old = self.tmp / "old.mrpack"
        new = self.tmp / "new.mrpack"
        self.write_mrpack(old, mr_index([
            ("create-1.21.1-6.0.4.jar", "LNytGWDc", "a1"),
            ("jei-1.21.1-neoforge-19.21.0.1.jar", "u6dRKJwZ", "b1"),
            ("appleskin-neoforge-mc1.21-3.0.5.jar", "EsAfCjCV", "c1"),
        ]))
        self.write_mrpack(new, mr_index([
            ("create-1.21.1-6.0.6.jar", "LNytGWDc", "a2"),
            ("jei-1.21.1-neoforge-19.21.0.1.jar", "u6dRKJwZ", "b1"),
            ("sodium-neoforge-0.6.0.jar", "AANobbMI", "d1"),
        ]))
        r = diff_packs(load_pack(old), load_pack(new))
        self.assertEqual([(m.name, m.version) for m in r.added], [("sodium", "0.6.0")])
        self.assertEqual([m.name for m in r.removed], ["appleskin"])
        self.assertEqual([(c.name, c.old.version, c.new.version) for c in r.changed],
                         [("create", "6.0.4", "6.0.6")])
        self.assertEqual(len(r.unchanged), 1)

    def test_mrpack_override_jar(self) -> None:
        buf_old, buf_new = io.BytesIO(), io.BytesIO()
        for buf, ver in ((buf_old, "1.0"), (buf_new, "2.0")):
            with zipfile.ZipFile(buf, "w") as jar:
                jar.writestr("fabric.mod.json", json.dumps({"id": "mylib", "version": ver, "name": "My Lib"}))
        old = self.tmp / "old.mrpack"
        new = self.tmp / "new.mrpack"
        self.write_mrpack(old, mr_index([]), {"overrides/mods/mylib-1.0.jar": buf_old.getvalue()})
        self.write_mrpack(new, mr_index([]), {"overrides/mods/mylib-2.0.jar": buf_new.getvalue()})
        r = diff_packs(load_pack(old), load_pack(new))
        self.assertEqual([(c.name, c.old.version, c.new.version) for c in r.changed], [("My Lib", "1.0", "2.0")])

    def test_mrpack_renamed_to_zip(self) -> None:
        p = self.tmp / "pack.zip"
        self.write_mrpack(p, mr_index([("create-1.21.1-6.0.4.jar", "LNytGWDc", "a1")]))
        self.assertEqual(load_pack(p).kind, "modrinth")

    def test_mrpack_vs_jar_dir(self) -> None:
        mr = self.tmp / "pack.mrpack"
        self.write_mrpack(mr, mr_index([
            ("create-1.21.1-6.0.4.jar", "LNytGWDc", "a1"),
            ("jei-1.21.1-neoforge-19.21.0.1.jar", "u6dRKJwZ", "b1"),
        ]))
        mods = self.tmp / "mods"
        make_jar(mods / "create-1.21.1-6.0.4.jar", "create", "6.0.4", "Create")
        make_jar(mods / "jei-1.21.1-neoforge-19.21.0.2.jar", "jei", "19.21.0.2", "Just Enough Items")
        r = diff_packs(load_pack(mr), load_pack(mods))
        # Same filename + same content? content differs because mrpack has no jar; versions compare.
        self.assertEqual([c.name for c in r.changed], ["Just Enough Items"])
        self.assertEqual(len(r.unchanged), 1)

    def test_bad_mrpack(self) -> None:
        p = self.tmp / "bad.mrpack"
        with zipfile.ZipFile(p, "w") as zf:
            zf.writestr("readme.txt", "hi")
        with self.assertRaises(ModpackError):
            load_pack(p)


class OutputFormatTests(TempDirCase):
    def setUp(self) -> None:
        super().setUp()
        self.old = self.tmp / "old"
        self.new = self.tmp / "new"
        make_jar(self.old / "create-1.21.1-6.0.4.jar", "create", "6.0.4", "Create")
        make_jar(self.old / "jei-1.21.1-neoforge-19.21.0.1.jar", "jei", "19.21.0.1", "Just Enough Items")
        make_jar(self.new / "create-1.21.1-6.0.6.jar", "create", "6.0.6", "Create")
        make_jar(self.new / "sodium-0.6.0.jar", "sodium", "0.6.0", "Sodium", kind="fabric")

    def test_json_output(self) -> None:
        code, out, _ = run_cli(str(self.old), str(self.new), "--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(data["summary"], {"added": 1, "removed": 1, "changed": 1, "unchanged": 0})
        self.assertEqual(data["added"][0]["name"], "Sodium")
        self.assertEqual(data["removed"][0]["name"], "Just Enough Items")
        self.assertEqual(data["changed"][0]["old_version"], "6.0.4")
        self.assertEqual(data["changed"][0]["new_version"], "6.0.6")
        self.assertEqual(data["old"]["type"], "jars")

    def test_markdown_output(self) -> None:
        code, out, _ = run_cli(str(self.old), str(self.new), "--markdown")
        self.assertEqual(code, 1)
        self.assertIn("## Modpack diff", out)
        self.assertIn("### Added (1)", out)
        self.assertIn("- Sodium 0.6.0", out)
        self.assertIn("### Removed (1)", out)
        self.assertIn("- Just Enough Items 19.21.0.1", out)
        self.assertIn("| Mod | Old | New |", out)
        self.assertIn("| Create | 6.0.4 | 6.0.6 |", out)

    def test_markdown_no_changes(self) -> None:
        code, out, _ = run_cli(str(self.old), str(self.old), "--md")
        self.assertEqual(code, 0)
        self.assertIn("_No differences._", out)

    def test_json_and_markdown_exclusive(self) -> None:
        with self.assertRaises(SystemExit):
            run_cli(str(self.old), str(self.new), "--json", "--markdown")


class MetadataEncodingTests(TempDirCase):
    def test_jar_metadata_with_utf8_bom(self) -> None:
        mods = self.tmp / "mods"
        mods.mkdir()
        bom = b"\xef\xbb\xbf"
        with zipfile.ZipFile(mods / "bomfabric-1.0.jar", "w") as zf:
            zf.writestr("fabric.mod.json", bom + json.dumps(
                {"id": "bomfabric", "version": "1.2.3", "name": "BOM Fabric"}).encode())
        with zipfile.ZipFile(mods / "bomquilt-1.0.jar", "w") as zf:
            zf.writestr("quilt.mod.json", bom + json.dumps(
                {"quilt_loader": {"id": "bomquilt", "version": "2.0",
                                  "metadata": {"name": "BOM Quilt"}}}).encode())
        with zipfile.ZipFile(mods / "bomforge-1.0.jar", "w") as zf:
            zf.writestr("META-INF/mods.toml", bom + (
                '[[mods]]\nmodId="bomforge"\nversion="3.0"\ndisplayName="BOM Forge"\n').encode())
        pack = load_pack(mods)
        self.assertEqual(
            sorted((m.name, m.version) for m in pack.mods),
            [("BOM Fabric", "1.2.3"), ("BOM Forge", "3.0"), ("BOM Quilt", "2.0")],
        )


if __name__ == "__main__":
    unittest.main()
