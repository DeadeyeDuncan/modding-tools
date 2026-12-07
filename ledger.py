#!/usr/bin/env python3
"""Ledger CLI - validated reads/writes for Claude-managed manual mod-install ledgers.

Games: Skyrim SE (C:\\Modding\\skyrim-manual\\ledger.json),
Cyberpunk 2077 (C:\\Modding\\cyberpunk-manual\\ledger.json).
Run via:  py -3 C:\\Modding\\tools\\ledger.py <command> --game skyrim|cp77
Spec: docs/2026-07-04-ledger-cli-design.md
"""
import argparse
import copy
import datetime
import difflib
import json
import os
import re
import shutil
import sys
import uuid
from pathlib import Path

GAMES = {
    "skyrim": Path(r"C:\Modding\skyrim-manual\ledger.json"),
    "cp77": Path(r"C:\Modding\cyberpunk-manual\ledger.json"),
}
BACKUP_KEEP = 20
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VANILLA_PLUGINS = {"skyrim.esm", "update.esm", "dawnguard.esm", "hearthfires.esm", "dragonborn.esm"}


class LedgerError(Exception):
    """Raised for any condition that must abort without writing."""


_STR_FIELDS = ("version", "source", "role", "type", "note", "manifest",
               "removedTo", "removedReason")


def validate_data(data):
    """Return list of violation strings. Empty list = valid.

    Structure strict, vocabulary open: unknown extra keys are never flagged.
    """
    if not isinstance(data, dict) or not isinstance(data.get("mods"), list):
        return ["ledger root must be an object containing a 'mods' array"]
    v = []
    seen = {}
    for i, e in enumerate(data["mods"]):
        if not isinstance(e, dict):
            v.append(f"entry #{i}: not an object")
            continue
        name = e.get("name")
        label = name if isinstance(name, str) and name.strip() else f"entry #{i}"
        if not isinstance(name, str) or not name.strip():
            v.append(f"entry #{i}: missing or empty 'name'")
        else:
            key = name.strip().lower()
            if key in seen:
                v.append(f"{label}: duplicate name (also entry #{seen[key]})")
            else:
                seen[key] = i
        inst = e.get("installed")
        if not (isinstance(inst, str) and DATE_RE.match(inst)):
            v.append(f"{label}: 'installed' missing or not YYYY-MM-DD")
        if "removed" in e:
            if not (isinstance(e["removed"], str) and DATE_RE.match(e["removed"])):
                v.append(f"{label}: 'removed' not YYYY-MM-DD")
            reason = e.get("removedReason")
            if not (isinstance(reason, str) and reason.strip()):
                v.append(f"{label}: 'removed' requires non-empty 'removedReason'")
        # nexusId/plugin/str-fields treat None as absent; masters/esl/requires deliberately reject null
        for f in _STR_FIELDS:
            if f in e and e[f] is not None and not isinstance(e[f], str):
                v.append(f"{label}: '{f}' should be a string")
        for f in ("nexusId", "fileCount"):
            val = e.get(f)
            if f in e and val is not None and (isinstance(val, bool) or not isinstance(val, int)):
                v.append(f"{label}: '{f}' should be an integer")
        if "esl" in e and not isinstance(e["esl"], bool):
            v.append(f"{label}: 'esl' should be a boolean")
        if "masters" in e and not isinstance(e["masters"], list):
            v.append(f"{label}: 'masters' should be a list")
        plugin = e.get("plugin")
        if "plugin" in e and plugin is not None and not isinstance(plugin, (str, list)):
            v.append(f"{label}: 'plugin' should be a string, list, or null")
        if "requires" in e and not isinstance(e["requires"], (list, str)):
            v.append(f"{label}: 'requires' should be a list or string")
    return v


def load_ledger(path):
    path = Path(path)
    if not path.is_file():
        raise LedgerError(f"ledger not found: {path}")
    try:
        return json.loads(path.read_bytes().decode("utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as ex:
        raise LedgerError(f"ledger unparseable: {path}: {ex}")


def save_ledger(path, data, allow_violations=()):
    """Validate -> backup -> write temp -> atomic replace. Never partial.

    allow_violations: exact violation strings tolerated (used by migrate for
    pre-existing MANUAL items it just reported).
    """
    path = Path(path)
    violations = [v for v in validate_data(data) if v not in set(allow_violations)]
    if violations:
        raise LedgerError("refusing to write invalid ledger:\n  " + "\n  ".join(violations))
    backups = path.parent / "backups"
    backups.mkdir(exist_ok=True)
    if path.is_file():
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        shutil.copy2(path, backups / f"{path.name}.bak-{stamp}")
        old = sorted(backups.glob(f"{path.name}.bak-*"))
        for stale in old[:-BACKUP_KEEP]:
            stale.unlink()
    text = json.dumps(data, indent=4, ensure_ascii=False).replace("\n", "\r\n") + "\r\n"
    # tmp must stay in path.parent: os.replace is only atomic same-volume
    for stale_tmp in path.parent.glob(f"{path.name}.tmp-*"):
        stale_tmp.unlink(missing_ok=True)
    tmp = path.parent / f"{path.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    try:
        tmp.write_bytes(text.encode("utf-8"))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def safe_print(s):
    try:
        print(s)
    except UnicodeEncodeError:
        print(s.encode("ascii", "backslashreplace").decode("ascii"))


def find_entry(data, name):
    key = name.strip().lower()
    for e in data["mods"]:
        if isinstance(e.get("name"), str) and e["name"].strip().lower() == key:
            return e
    return None


def today():
    return datetime.date.today().isoformat()


def _resolve_ledger(args):
    if getattr(args, "ledger", None):
        return Path(args.ledger)
    game = getattr(args, "game", None)
    if game in GAMES:
        return GAMES[game]
    raise LedgerError(f"unknown --game {game!r}; pass --game skyrim|cp77 or --ledger <path>")


def _entry_line(e):
    bits = [e.get("name", "?")]
    if e.get("version"):
        bits.append(f"v{e['version']}")
    bits.append(f"installed {e.get('installed', '?')}")
    plugin = e.get("plugin")
    if plugin:
        bits.append(", ".join(plugin) if isinstance(plugin, list) else plugin)
    if "removed" in e:
        bits.append(f"[REMOVED {e['removed']}]")
    return "  ".join(bits)


def sanitize_name(name):
    out = re.sub(r"[^A-Za-z0-9.+-]+", "-", name.strip()).strip("-")
    return out or "unnamed"


def write_manifest(ledger_path, name, paths, expect_absent=True):
    """Write manifests\\<sanitized>.txt (UTF-8 BOM, CRLF). Returns (pointer, count)."""
    mdir = Path(ledger_path).parent / "manifests"
    mdir.mkdir(exist_ok=True)
    fname = sanitize_name(name) + ".txt"
    target = mdir / fname
    body = "\r\n".join(paths) + "\r\n"
    if target.exists():
        existing = target.read_bytes().decode("utf-8-sig").replace("\r\n", "\n").strip()
        if existing != "\n".join(paths).strip():
            if expect_absent:
                raise LedgerError(f"manifest already exists with different content: {target}")
    target.write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))
    return f"manifests\\{fname}", len(paths)


def read_staged_list(path):
    p = Path(path)
    if not p.is_file():
        raise LedgerError(f"staged file list not found: {p}")
    lines = p.read_bytes().decode("utf-8-sig").replace("\r\n", "\n").split("\n")
    return [x.strip() for x in lines if x.strip()]


def _plugin_value(plugins):
    if not plugins:
        return None
    return plugins[0] if len(plugins) == 1 else plugins


def _scoped_allowance(data, entry_name):
    """Pre-existing violations minus those on the entry being edited.

    Lets add/update/remove work incrementally on an imperfect ledger: unrelated
    entries' existing violations never block the edit, but the edited entry
    itself must validate (you cannot make IT worse; fixing it clears naturally).
    """
    pre = validate_data(data)
    key = entry_name.strip().lower()
    return [v for v in pre if not v.lower().startswith(key + ":")]


def cmd_add(args):
    path = _resolve_ledger(args)
    data = load_ledger(path)
    if find_entry(data, args.name):
        raise LedgerError(f"entry {args.name!r} already exists - use `update`")
    allowance = _scoped_allowance(data, args.name)
    e = {"name": args.name}
    if args.nexus_id is not None:
        e["nexusId"] = args.nexus_id
    for field, val in (("version", args.version), ("source", args.source),
                       ("role", args.role), ("note", args.note)):
        if val:
            e[field] = val
    plugin = _plugin_value(args.plugin)
    if plugin is not None:
        e["plugin"] = plugin
    if args.esl:
        e["esl"] = True
    staged = None
    if args.files_from:
        staged = read_staged_list(args.files_from)
        # pointer fields set up-front; the file is written only after the
        # assembled entry is known to validate (no orphan manifests)
        e["manifest"] = f"manifests\\{sanitize_name(args.name)}.txt"
        e["fileCount"] = len(staged)
    e["installed"] = args.installed or today()
    data["mods"].append(e)
    violations = [v for v in validate_data(data) if v not in set(allowance)]
    if violations:
        raise LedgerError("refusing to write invalid ledger:\n  " + "\n  ".join(violations))
    if staged is not None:
        e["manifest"], e["fileCount"] = write_manifest(path, args.name, staged)
    save_ledger(path, data, allow_violations=allowance)
    safe_print(f"added: {_entry_line(e)}")
    return 0


def cmd_update(args):
    path = _resolve_ledger(args)
    data = load_ledger(path)
    e = find_entry(data, args.name)
    if e is None:
        close = difflib.get_close_matches(
            args.name, [x.get("name", "") for x in data["mods"]], n=3)
        raise LedgerError(f"no entry named {args.name!r}" +
                          (f"; close: {', '.join(close)}" if close else ""))
    allowance = _scoped_allowance(data, e["name"])
    for field, val in (("version", args.version), ("source", args.source),
                       ("role", args.role), ("note", args.note),
                       ("installed", args.installed)):
        if val is not None:
            e[field] = val
    if args.nexus_id is not None:
        e["nexusId"] = args.nexus_id
    plugin = _plugin_value(args.plugin)
    if plugin is not None:
        e["plugin"] = plugin
    if args.append_note:
        stamp = f"[{today()}] {args.append_note}"
        e["note"] = (e["note"] + "\n" + stamp) if e.get("note") else stamp
    save_ledger(path, data, allow_violations=allowance)
    safe_print(f"updated: {_entry_line(e)}")
    return 0


def cmd_remove(args):
    path = _resolve_ledger(args)
    data = load_ledger(path)
    e = find_entry(data, args.name)
    if e is None:
        raise LedgerError(f"no entry named {args.name!r}")
    if "removed" in e:
        raise LedgerError(f"{e['name']!r} already removed on {e['removed']}")
    if not args.reason.strip():
        raise LedgerError("--reason must be non-empty")
    allowance = _scoped_allowance(data, e["name"])
    e["removed"] = today()
    e["removedReason"] = args.reason
    if args.to:
        e["removedTo"] = args.to
    save_ledger(path, data, allow_violations=allowance)
    safe_print(f"removed: {_entry_line(e)}")
    return 0


def migrate_data(data, ledger_path):
    """Normalize drift-era fields. Returns (report_lines, manual_lines, pending_writes).

    report_lines: changes made (or that would be made); manual_lines: things a
    human must fix (e.g. missing installed dates); pending_writes: (name, paths)
    manifest extractions, deferred so nothing touches disk until the migrated
    ledger is known to validate.
    """
    report, manual, pending = [], [], []
    claimed = {}  # casefolded manifest filename -> (label, content) extracted this run
    for e in data["mods"]:
        if not isinstance(e, dict):
            continue
        label = e.get("name", "?")
        if "nexus" in e:
            value = e["nexus"]
            if "nexusId" in e and e["nexusId"] != value:
                manual.append(f"SKIP {label}: nexus={value} conflicts nexusId={e['nexusId']}")
            elif isinstance(value, int) and not isinstance(value, bool):
                e.setdefault("nexusId", value)
                del e["nexus"]
                report.append(f"{label}: nexus -> nexusId")
            elif isinstance(value, str) and value.isdigit():
                e["nexusId"] = int(value)
                del e["nexus"]
                report.append(f"{label}: nexus '{value}' -> nexusId {int(value)}")
            else:
                manual.append(f"MANUAL {label}: nexus={value!r} not an integer - resolve manually")
        if "notes" in e:
            if e.get("note"):
                e["note"] = e["note"] + "\n" + str(e["notes"])
            else:
                e["note"] = str(e["notes"])
            del e["notes"]
            report.append(f"{label}: notes -> note")
        for alias in ("esp", "esm"):
            if alias in e:
                value = e[alias]
                if isinstance(value, str) and value.strip():
                    if e.get("plugin") and e["plugin"] != value:
                        manual.append(f"SKIP {label}: {alias}={value!r} conflicts plugin={e['plugin']!r}")
                    else:
                        e["plugin"] = value
                        del e[alias]
                        report.append(f"{label}: {alias} -> plugin ({value!r})")
                elif value is False or value is None:
                    del e[alias]
                    report.append(f"{label}: {alias}={value!r} dropped (no plugin)")
                else:
                    manual.append(f"MANUAL {label}: {alias}={value!r} is not a filename - resolve manually")
        if "files" in e and "manifest" in e:
            manual.append(f"SKIP {label}: has both 'files' and 'manifest' ({e['manifest']!r}) - review manually")
        elif isinstance(e.get("files"), str) and e["files"].strip():
            manual.append(f"MANUAL {label}: 'files' is prose text, not a list - convert manually")
        elif isinstance(e.get("files"), list) and e["files"]:
            try:
                fname = sanitize_name(label) + ".txt"
                pointer, count = f"manifests\\{fname}", len(e["files"])
                target = Path(ledger_path).parent / "manifests" / fname
                if target.exists():
                    existing = target.read_bytes().decode("utf-8-sig").replace("\r\n", "\n").strip()
                    if existing != "\n".join(e["files"]).strip():
                        raise LedgerError(f"manifest already exists with different content: {target}")
                # distinct names can sanitize to one file ("Mod A" / "Mod  A" /
                # "MOD-a"); a mid-write clash would orphan the first manifest
                content = "\n".join(e["files"]).strip()
                prior = claimed.get(fname.casefold())
                if prior and prior[1] != content:
                    raise LedgerError(f"{pointer} already claimed by {prior[0]!r} "
                                      f"with different content")
                claimed[fname.casefold()] = (label, content)
                pending.append((label, e["files"]))
                e["manifest"] = pointer
                e["fileCount"] = count
                del e["files"]
                report.append(f"{label}: {count} inline files -> {pointer}")
            except LedgerError as ex:
                manual.append(f"SKIP {label} (manifest collision): {ex}")
        elif "files" in e:  # empty list/blank string, no manifest: no content to extract
            del e["files"]
            report.append(f"{label}: empty 'files' dropped (fileCount {e.get('fileCount')} kept)")
        if "installed" not in e:
            manual.append(f"MANUAL {label}: no 'installed' date - backfill with "
                          f"`update --name \"{label}\" --installed YYYY-MM-DD`")
        elif not (isinstance(e["installed"], str) and DATE_RE.match(e["installed"])):
            manual.append(f"MANUAL {label}: 'installed' {e['installed']!r} is not YYYY-MM-DD - fix with "
                          f"`update --name \"{label}\" --installed YYYY-MM-DD`")
        if "removed" in e and not (isinstance(e["removed"], str) and DATE_RE.match(e["removed"])):
            manual.append(f"MANUAL {label}: 'removed' {e['removed']!r} is not YYYY-MM-DD - fix manually")
    return report, manual, pending


def cmd_migrate(args):
    path = _resolve_ledger(args)
    data = load_ledger(path)
    pre_existing = validate_data(data)  # violations that predate migration (e.g. missing installed dates)
    work = data if args.apply else copy.deepcopy(data)
    report, manual, pending = migrate_data(work, path)
    for line in report:
        safe_print(("" if args.apply else "would: ") + line)
    for line in manual:
        safe_print(line)
    # save-gate simulation: migration may not introduce NEW violations; both
    # modes report BLOCKED lines, and nothing (manifests included) is written
    new_violations = [v for v in validate_data(work) if v not in set(pre_existing)]
    for v in new_violations:
        safe_print(f"BLOCKED: would create violation: {v}")
    safe_print(f"{len(report)} change(s), {len(manual)} manual item(s), "
               f"{len(new_violations)} blocked"
               + ("" if args.apply else " [dry-run - use --apply]"))
    if new_violations:
        return 2 if args.apply else 1
    if args.apply and report:
        for name, paths in pending:
            write_manifest(path, name, paths)
        save_ledger(path, work, allow_violations=pre_existing)
    return 1 if manual else 0


def parse_plugins_txt(path):
    """Return dict of enabled plugins: lowercase name -> original-case name ('*' prefix = enabled)."""
    p = Path(path)
    if not p.is_file():
        raise LedgerError(f"Plugins.txt not found: {p}")
    out = {}
    for line in p.read_bytes().decode("utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("*"):
            name = line[1:].strip()
            out[name.lower()] = name
    return out


def _entry_plugins(e):
    """Plugin filenames claimed by an entry. Splits legacy 'A.esp + B.esp' joined
    strings; ignores prose placeholders like '(DLL)' (only .esp/.esl/.esm count)."""
    plugin = e.get("plugin")
    if isinstance(plugin, str):
        vals = [x.strip() for x in plugin.split(" + ")]
    elif isinstance(plugin, list):
        vals = [x.strip() for x in plugin if isinstance(x, str)]
    else:
        return []
    return [v for v in vals if v.lower().endswith((".esp", ".esl", ".esm"))]


def cmd_check(args):
    path = _resolve_ledger(args)
    data = load_ledger(path)
    findings = []  # (severity, message)
    for v in validate_data(data):
        findings.append(("ERROR", v))
    active = [e for e in data["mods"] if isinstance(e, dict) and "removed" not in e]
    removed = [e for e in data["mods"] if isinstance(e, dict) and "removed" in e]

    plugins_txt = data.get("pluginsTxt")
    if plugins_txt:
        enabled = parse_plugins_txt(plugins_txt)
        claims = {}
        for e in active:
            for pl in _entry_plugins(e):
                key = pl.lower()
                if key in claims:
                    findings.append(("ERROR", f"{pl} claimed by both "
                                     f"{claims[key]!r} and {e.get('name')!r}"))
                else:
                    claims[key] = e.get("name")
                if key not in enabled:
                    findings.append(("ERROR", f"{e.get('name')}: plugin {pl} "
                                     f"not enabled in Plugins.txt"))
        for key in sorted(enabled):
            if key in VANILLA_PLUGINS or key.startswith("cc"):
                continue
            if key not in claims:
                findings.append(("WARN", f"Plugins.txt: {enabled[key]} not owned by any "
                                 f"active ledger entry"))

    root = data.get("dataDir") or data.get("installDir")
    ledger_dir = Path(path).parent
    for e in active + removed:
        pointer = e.get("manifest")
        if not pointer:
            continue
        mpath = ledger_dir / pointer
        if not mpath.is_file():
            findings.append(("ERROR", f"{e.get('name')}: manifest missing: {pointer}"))
            continue
        if not root:
            continue
        paths = [x.strip() for x in mpath.read_bytes().decode("utf-8-sig").splitlines()
                 if x.strip() and not x.strip().startswith("#")]

        def _resolve(p):
            rel = p.replace("\\", "/")
            if rel.lower().startswith("data/"):
                rel = rel[5:]  # legacy manifests include the Data\ segment
            return (Path(root) / rel).exists()
        hits = [p for p in paths if _resolve(p)]
        if "removed" not in e:
            missing = [p for p in paths if p not in set(hits)]
            if missing:
                shown = "; ".join(missing[:5])
                findings.append(("WARN", f"{e.get('name')}: {len(missing)}/{len(paths)} "
                                 f"manifest file(s) missing on disk: {shown}"))
        elif hits:
            findings.append(("INFO", f"{e.get('name')} (removed): {len(hits)}/{len(paths)} "
                             f"file(s) still on disk (later mod may own them)"))

    counts = {"ERROR": 0, "WARN": 0, "INFO": 0}
    for sev, msg in findings:
        counts[sev] += 1
        safe_print(f"{sev}: {msg}")
    safe_print(f"{counts['ERROR']} error(s), {counts['WARN']} warning(s), "
               f"{counts['INFO']} info")
    return 1 if counts["ERROR"] or counts["WARN"] else 0


def cmd_get(args):
    data = load_ledger(_resolve_ledger(args))
    e = find_entry(data, args.name)
    if e is None:
        close = difflib.get_close_matches(
            args.name, [x.get("name", "") for x in data["mods"]], n=3)
        raise LedgerError(f"no entry named {args.name!r}" +
                          (f"; close: {', '.join(close)}" if close else ""))
    safe_print(json.dumps(e, indent=2, ensure_ascii=False))
    return 0


def cmd_list(args):
    data = load_ledger(_resolve_ledger(args))
    mods = data["mods"]
    if args.active:
        mods = [e for e in mods if "removed" not in e]
    if args.removed:
        mods = [e for e in mods if "removed" in e]
    if args.since:
        mods = [e for e in mods if e.get("installed", "") >= args.since]
    if args.count:
        total = len(data["mods"])
        removed = sum(1 for e in data["mods"] if "removed" in e)
        safe_print(f"{total} total, {total - removed} active, {removed} removed"
                   f" ({len(mods)} matching filters)")
        return 0
    for e in mods:
        safe_print(_entry_line(e))
    return 0


def cmd_validate(args):
    data = load_ledger(_resolve_ledger(args))
    violations = validate_data(data)
    for x in violations:
        safe_print(f"VIOLATION: {x}")
    safe_print(f"{len(violations)} violation(s)")
    return 1 if violations else 0


def build_parser():
    p = argparse.ArgumentParser(prog="ledger.py", description=__doc__)

    def add_globals(parser):
        # SUPPRESS: unprovided flags set no attribute, so subparser parsing
        # never clobbers a value parsed before the subcommand (bpo-9351)
        parser.add_argument("--game", default=argparse.SUPPRESS,
                            help="skyrim | cp77 (validated in _resolve_ledger for exit-2 contract)")
        parser.add_argument("--ledger", default=argparse.SUPPRESS,
                            help="explicit ledger.json path (overrides --game)")

    add_globals(p)
    common = argparse.ArgumentParser(add_help=False)
    add_globals(common)
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("get", parents=[common])
    sp.add_argument("--name", required=True)
    sp.set_defaults(func=cmd_get)

    sp = sub.add_parser("list", parents=[common])
    sp.add_argument("--active", action="store_true")
    sp.add_argument("--removed", action="store_true")
    sp.add_argument("--since")
    sp.add_argument("--count", action="store_true")
    sp.set_defaults(func=cmd_list)

    sp = sub.add_parser("validate", parents=[common])
    sp.set_defaults(func=cmd_validate)

    sp = sub.add_parser("add", parents=[common])
    sp.add_argument("--name", required=True)
    sp.add_argument("--nexus-id", type=int, dest="nexus_id")
    sp.add_argument("--version")
    sp.add_argument("--source")
    sp.add_argument("--plugin", action="append", default=[])
    sp.add_argument("--esl", action="store_true")
    sp.add_argument("--role")
    sp.add_argument("--note")
    sp.add_argument("--installed", help="override auto date (YYYY-MM-DD)")
    sp.add_argument("--files-from", help="staged file list -> writes manifests\\<name>.txt")
    sp.set_defaults(func=cmd_add)

    sp = sub.add_parser("update", parents=[common])
    sp.add_argument("--name", required=True)
    sp.add_argument("--nexus-id", type=int, dest="nexus_id")
    sp.add_argument("--version")
    sp.add_argument("--source")
    sp.add_argument("--plugin", action="append", default=[])
    sp.add_argument("--role")
    sp.add_argument("--note", help="replace note")
    sp.add_argument("--append-note", dest="append_note", help="append dated line to note")
    sp.add_argument("--installed", help="set/backfill install date (YYYY-MM-DD)")
    sp.set_defaults(func=cmd_update)

    sp = sub.add_parser("remove", parents=[common])
    sp.add_argument("--name", required=True)
    sp.add_argument("--reason", required=True)
    sp.add_argument("--to", help="backup path the files were moved to")
    sp.set_defaults(func=cmd_remove)

    sp = sub.add_parser("migrate", parents=[common])
    sp.add_argument("--apply", action="store_true", help="execute (default: dry-run)")
    sp.set_defaults(func=cmd_migrate)

    sp = sub.add_parser("check", parents=[common])
    sp.set_defaults(func=cmd_check)
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except LedgerError as ex:
        safe_print(f"ERROR: {ex}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
