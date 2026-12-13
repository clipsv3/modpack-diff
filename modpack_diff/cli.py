"""Command-line interface for modpack-diff."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from . import __version__
from .diff import DiffResult, diff_packs
from .parser import Mod, ModpackError, load_pack


def _label(m: Mod) -> str:
    return m.name + (" " + m.version if m.version else "")


def format_text(r: DiffResult, show_unchanged: bool = False) -> str:
    out: list[str] = []
    out.append("Comparing " + r.old.path + " (" + r.old.kind + ", " + str(len(r.old.mods)) + " mods)")
    out.append("     with " + r.new.path + " (" + r.new.kind + ", " + str(len(r.new.mods)) + " mods)")
    out.append("")
    if not r.has_changes:
        out.append("No differences: both packs have the same mods and versions.")
    if r.added:
        out.append("Added (" + str(len(r.added)) + "):")
        out += ["  + " + _label(m) for m in r.added]
        out.append("")
    if r.removed:
        out.append("Removed (" + str(len(r.removed)) + "):")
        out += ["  - " + _label(m) for m in r.removed]
        out.append("")
    if r.changed:
        out.append("Changed (" + str(len(r.changed)) + "):")
        out += [
            "  ~ " + c.name + ": " + (c.old.version or "?") + " -> " + (c.new.version or "?")
            for c in r.changed
        ]
        out.append("")
    if show_unchanged and r.unchanged:
        out.append("Unchanged (" + str(len(r.unchanged)) + "):")
        out += ["    " + _label(b) for _, b in sorted(r.unchanged, key=lambda p: p[1].name.lower())]
        out.append("")
    out.append(
        "Summary: "
        + str(len(r.added)) + " added, "
        + str(len(r.removed)) + " removed, "
        + str(len(r.changed)) + " changed, "
        + str(len(r.unchanged)) + " unchanged"
    )
    return "\n".join(out)


def _md(text: str) -> str:
    return text.replace("|", "\\|")


def format_markdown(r: DiffResult, show_unchanged: bool = False) -> str:
    out: list[str] = ["## Modpack diff", ""]
    out.append("**Old:** " + _md(r.old.path) + " (" + str(len(r.old.mods)) + " mods)  ")
    out.append("**New:** " + _md(r.new.path) + " (" + str(len(r.new.mods)) + " mods)")
    out.append("")
    out.append(
        "**"
        + str(len(r.added)) + " added, "
        + str(len(r.removed)) + " removed, "
        + str(len(r.changed)) + " changed, "
        + str(len(r.unchanged)) + " unchanged**"
    )
    out.append("")
    if not r.has_changes:
        out.append("_No differences._")
        return "\n".join(out)
    if r.added:
        out.append("### Added (" + str(len(r.added)) + ")")
        out.append("")
        out += ["- " + _md(_label(m)) for m in r.added]
        out.append("")
    if r.removed:
        out.append("### Removed (" + str(len(r.removed)) + ")")
        out.append("")
        out += ["- " + _md(_label(m)) for m in r.removed]
        out.append("")
    if r.changed:
        out.append("### Changed (" + str(len(r.changed)) + ")")
        out.append("")
        out.append("| Mod | Old | New |")
        out.append("| --- | --- | --- |")
        out += [
            "| " + _md(c.name) + " | " + _md(c.old.version or "?") + " | " + _md(c.new.version or "?") + " |"
            for c in r.changed
        ]
        out.append("")
    if show_unchanged and r.unchanged:
        out.append("<details><summary>Unchanged (" + str(len(r.unchanged)) + ")</summary>")
        out.append("")
        out += ["- " + _md(_label(b)) for _, b in sorted(r.unchanged, key=lambda p: p[1].name.lower())]
        out.append("")
        out.append("</details>")
    return "\n".join(out).rstrip() + "\n"


def format_json(r: DiffResult) -> str:
    return json.dumps(r.to_dict(), indent=2, ensure_ascii=False)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="modpack-diff",
        description=(
            "Compare two Minecraft modpack sources (CurseForge manifest.json/.zip, "
            "Modrinth .mrpack, or a mods/ directory of .jar files) and show added, "
            "removed and version-changed mods."
        ),
        epilog="Exit codes: 0 = identical, 1 = differences found, 2 = error.",
    )
    p.add_argument("old", help="old modpack source")
    p.add_argument("new", help="new modpack source")
    fmt = p.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true", help="print the diff as JSON")
    fmt.add_argument("--markdown", "--md", action="store_true", help="print the diff as Markdown")
    p.add_argument(
        "--show-unchanged", action="store_true", help="also list mods that did not change"
    )
    p.add_argument(
        "--exit-zero",
        action="store_true",
        help="always exit 0 on success, even when differences are found",
    )
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        old = load_pack(args.old)
        new = load_pack(args.new)
    except ModpackError as exc:
        print("modpack-diff: error: " + str(exc), file=sys.stderr)
        return 2
    except (OSError, PermissionError) as exc:
        print("modpack-diff: error: " + str(exc), file=sys.stderr)
        return 2

    result = diff_packs(old, new)
    if args.json:
        print(format_json(result))
    elif args.markdown:
        print(format_markdown(result, args.show_unchanged), end="")
    else:
        print(format_text(result, args.show_unchanged))

    if result.has_changes and not args.exit_zero:
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
