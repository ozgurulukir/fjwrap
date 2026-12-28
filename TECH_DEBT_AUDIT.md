# Tech Debt Audit

## Executive Summary

This audit now retains only unresolved items and accepted design trade-offs. No unresolved critical or high finding is confirmed in the reviewed paths. Completed fixes have been removed from the findings, priorities, and checklist.

## Mental Model

`fjwrap` is a Python CLI that scans `APPS_DIR` and configured extra folders, generates Bash/firejail wrappers, and synchronizes GNOME desktop entries. `sandbox_config.py` is the shared slug, discovery, AppImage detection, path-rule, and `.conf` contract used by the CLI and GTK4 GUI. `fjwrap-gui` invokes the CLI, while `settings_dialog.py` edits per-application configuration and `import_dialog.py` handles file imports and extra-folder configuration. `test_fjwrap.py` and `test_gui.py` redirect all writable directories to temporary locations and cover CLI behavior, parser parity, and headless GUI logic.

## Findings Table

| ID | Category | File:Line | Severity | Effort (Hours) | Description | Recommendation |
| --- | --- | --- | --- | --- | --- | --- |
| TD-05 | Compatibility / open | `fjwrap:451-452` | Medium | 2 | Literal `%` in an executable path is spec-escaped as `%%`, but the GIO probe could not launch that unusual executable path. | Keep the spec-compliant behavior unless the maintainer requires `%` in `BIN_DIR`. **Open question.** |
| TD-09 | Test debt | `test_gui.py`, `fjwrap-gui:99-115`, `settings_dialog.py:25-54`, `import_dialog.py:19-29` | Medium | 2 | Headless logic tests cover pure logic, but real widget interaction still lacks automated display-backed coverage. | Add an automated display-backed GUI smoke test when a graphical test environment is available. **Open.** |
| TD-11 | UX / compatibility | `fjwrap-gui:111`, `fjwrap-gui:622` | Low | 0.5 | Block-buffered child stdout delays GUI log output; `Gtk.CssProvider.load_from_string` requires GTK ≥ 4.10, undocumented. | Spawn CLI with `-u` and document GTK ≥ 4.10 (or guard with `hasattr`). **Open.** |

## Priorities

1. **TD-09 — display-backed GUI smoke coverage** (open): add automated widget coverage when a graphical test environment is available.
2. **TD-11 — GUI output and GTK compatibility** (open): spawn the CLI unbuffered and document or guard GTK ≥ 4.10.
3. **TD-05 — `%` path compatibility** (open question): confirm maintainer GNOME/GIO behavior before changing spec-compliant escaping.

## Quick Wins Checklist

- [ ] Add an automated display-backed GUI smoke test when a graphical test environment is available.
- [ ] Spawn the CLI unbuffered from the GUI and document GTK ≥ 4.10.

## Looks Bad But Is Fine

- The extensionless `fjwrap` and `fjwrap-gui` entry points and files over 500 lines are intentional for this six-code-file tool set; the project explicitly has no dependency manager or package layout.
- The generated runtime wrapper remains Bash rather than Python. This is a deliberate launch-hot-path choice, and the generated wrapper passes both `bash -n` and ShellCheck.
- The broad `except BaseException` blocks in atomic-write cleanup re-raise the original exception after removing the temporary file; they do not swallow errors.
- `TARGET_APP=` wrapper recognition and the byte-8 `AI` AppImage signature are documented compatibility contracts, not accidental magic strings.
- The `.conf` parser duplication is intentional to keep the Bash launch path self-contained; any future unification is tracked under Open Questions.
- The wrapper's `--whitelist` behavior when home paths are configured is correct: per `firejail(1)`, `--whitelist` mounts a tmpfs on the top directory, hiding the rest of the real home.

## Open Questions

- Should literal `%` in `BIN_DIR` be supported on the maintainer's GNOME/GIO versions? The current code follows the Desktop specification, but the GIO probe exposed a compatibility limitation.
- Desktop ownership now uses file stem or exact Exec path; a pre-existing `<slug>.desktop` or `<slug>-*.desktop` whose Exec points to a same-named system binary (`/usr/bin/<slug>`) remains inherently ambiguous (the existing `alpha-handler.desktop` test deliberately preserves legacy stem-prefix updates). Should the tool refuse to touch such entries or install under a distinct filename instead?
- Should the dual Bash/Python config parser eventually be unified via code generation, or is the parity fixture sufficient?
- The GUI and import dialog passed a manual display-backed smoke test with temporary directories; automated display-backed coverage remains useful.
