# Tech Debt Audit

## Executive Summary

The codebase is healthy after this review cycle: 58 tests (CLI end-to-end, Python↔Bash `.conf` parity, headless GUI/dialog logic), Ruff lint/format, Python compilation, and a local/CI test gate all pass. Two high-severity defects were found and fixed: a `UnicodeEncodeError` crash on non-UTF-8 Linux filenames written to stdout, and desktop-entry hijacking via `Name=` collision. Four earlier findings remain fixed, and the dual `.conf` parser is now guarded by a 19-case parity fixture (4 test methods). No unresolved critical or high finding is confirmed in the reviewed paths.

## Mental Model

`appimage` is a Python CLI that scans `APPS_DIR` and configured extra folders, generates Bash/firejail wrappers, and synchronizes GNOME desktop entries. `sandbox_config.py` is the shared slug, discovery, AppImage detection, path-rule, and `.conf` contract used by the CLI and GTK4 GUI. `appimage-gui` invokes the CLI, while `settings_dialog.py` edits per-application configuration and `import_dialog.py` handles file imports and extra-folder configuration. `test_appimage.py` and `test_gui.py` redirect all writable directories to temporary locations and cover CLI behavior, parser parity, and headless GUI logic.

## Findings Table

| ID | Category | File:Line | Severity | Effort (Hours) | Description | Recommendation |
| --- | --- | --- | --- | --- | --- | --- |
| TD-01 | Security / contract | `appimage:79-82` | High | 0.5 | Bash `read` silently drops NUL bytes, so a value such as `net=off\0` could be accepted by the wrapper while Python ignored it. | Translate NUL to SOH before control-character validation; covered by path and flag regression tests. **Fixed.** |
| TD-02 | Type / contract | `sandbox_config.py:140-151`, `sandbox_config.py:200-210` | High | 0.5 | Strict UTF-8 decoding made Python discard the whole config when one invalid byte was present, while Bash still applied valid lines. | Use `surrogateescape` for config reads and writes. **Fixed.** |
| TD-03 | Correctness | `appimage:443-455` | High | 1 | Desktop `Exec` escaping did not produce launchable entries for quotes, backslashes, dollar signs, or backticks in paths. | Escape each character for both Desktop string parsing and quoted-argument parsing; verified with `desktop-file-validate` and GIO. **Fixed.** |
| TD-04 | Correctness | `appimage:832-833` | Medium | 0.25 | A targeted install returned exit status 0 when every selected app was skipped. | Return 1 whenever selectors were supplied but no app was processed. **Fixed.** |
| TD-05 | Compatibility / open | `appimage:451-452` | Medium | 2 | Literal `%` in an executable path is spec-escaped as `%%`, but the GIO probe could not launch that unusual executable path. | Keep the spec-compliant behavior unless the maintainer requires `%` in `BIN_DIR`. **Open question.** |
| TD-06 | Output / contract | `appimage:32-37`, `appimage:677`, `appimage:811` | High | 0.5 | `surrogateescape` filenames crashed the CLI with `UnicodeEncodeError` on stdout under UTF-8 locales (`test_import_supports_non_utf8_filename` failed at HEAD). | Reconfigure `sys.stdout`/`sys.stderr` with `errors="backslashreplace"` in `main()`; added install/import non-UTF-8 regression tests. **Fixed.** |
| TD-07 | Correctness / security | `appimage:562-572` | High | 1 | `Name=`-based desktop matching let an unrelated shortcut (`Name=Alpha`, `Exec=/usr/bin/alpha %U`) be hijacked to the AppImage wrapper and permanently corrupted on `--remove`. | Restrict ownership to desktop-file stem and exact `app`/`wrapper` Exec paths; added install/remove regression test. **Fixed.** |
| TD-08 | Test debt / CI | `.github/workflows/tests.yml`, `.githooks/pre-commit`, `TECH_DEBT_AUDIT.md:9` | Medium | 0.5 | Audit claimed 43 passing tests while HEAD failed 1, and no automated gate enforced lint/tests. | Add GitHub Actions checks plus an opt-in local pre-commit hook; run `unittest discover` and refresh this audit. **Fixed.** |
| TD-09 | Test debt | `test_gui.py`, `appimage-gui:99-115`, `settings_dialog.py:25-54`, `import_dialog.py:19-29` | Medium | 2 | 1,321 LOC of GUI/dialog code had no automated tests. | Extract pure seams (`_import_args`, `_install_args`, `_wrapped_slugs`, `_classify_paths`, `_add_folder_error`) and add 9 headless tests. **Fixed** for logic; display-backed smoke test remains manual. |
| TD-10 | Consistency | `appimage:39-113`, `sandbox_config.py:16-260`, `test_appimage.ConfigParityTest` | Medium | 1.5 | `.conf` grammar and path rules are parsed twice (embedded Bash wrapper and Python). | Keep the Bash launch-hot-path by design and guard parity with a 19-case fixture (4 test methods) comparing Python `load_config` output to generated firejail arguments. **Mitigated / guarded.** |
| TD-11 | UX / compatibility | `appimage-gui:111`, `appimage-gui:622` | Low | 0.5 | Block-buffered child stdout delays GUI log output; `Gtk.CssProvider.load_from_string` requires GTK ≥ 4.10, undocumented. | Spawn CLI with `-u` and document GTK ≥ 4.10 (or guard with `hasattr`). **Open.** |

## Top 5 Priorities

1. **TD-06 — stdout surrogate crash** (fixed): broke non-UTF-8 filename support introduced at HEAD; 0.5 h including tests.
2. **TD-07 — desktop-entry hijack** (fixed): prevented permanent corruption of unrelated system shortcuts; 1 h including test.
3. **TD-08 — test gate & stale audit** (fixed): prevents regressions from reaching commits/PRs; 0.5 h.
4. **TD-09 — GUI logic coverage** (fixed): headless tests for selection, argument building, path validation, and folder rules.
5. **TD-10 — dual-parser parity** (guarded): 19-case fixture keeps Python and Bash `.conf` behavior aligned without rewriting the runtime wrapper.

## Quick Wins Checklist

- [x] Reject NUL-containing config values consistently in Python and Bash.
- [x] Preserve valid config lines when other lines contain invalid UTF-8.
- [x] Round-trip non-UTF-8 Linux paths through `save_config` and `load_config`.
- [x] Correct Desktop escaping and make targeted empty installs fail.
- [x] Reconfigure CLI stdio so non-UTF-8 filenames never crash install/import.
- [x] Restrict desktop-entry matching to file stem and exact Exec paths.
- [x] Enforce lint/format/tests via CI and `.githooks/pre-commit`.
- [ ] Add an automated display-backed GUI smoke test when a graphical test environment is available.
- [ ] Spawn the CLI unbuffered from the GUI and document GTK ≥ 4.10.

## Looks Bad But Is Fine

- The extensionless `appimage` and `appimage-gui` entry points and files over 500 lines are intentional for this six-code-file tool set; the project explicitly has no dependency manager or package layout.
- The generated runtime wrapper remains Bash rather than Python. This is a deliberate launch-hot-path choice, and the generated wrapper passes both `bash -n` and ShellCheck.
- The broad `except BaseException` blocks in atomic-write cleanup re-raise the original exception after removing the temporary file; they do not swallow errors.
- `TARGET_APP=` wrapper recognition and the byte-8 `AI` AppImage signature are documented compatibility contracts, not accidental magic strings.
- The `.conf` parser duplication is intentional to keep the Bash launch path self-contained; `ConfigParityTest` now verifies behavioral equivalence across flags, path rules, control characters, CRLF, home aliases, symlinks, and non-UTF-8 bytes.
- The wrapper's `--whitelist` behavior when home paths are configured is correct: per `firejail(1)`, `--whitelist` mounts a tmpfs on the top directory, hiding the rest of the real home.

## Open Questions

- Should non-UTF-8 filenames remain supported through `surrogateescape` plus `backslashreplace` console output? This matches Bash and normal Linux filename behavior, but strict UTF-8-only configs would be a different policy.
- Should literal `%` in `BIN_DIR` be supported on the maintainer's GNOME/GIO versions? The current code follows the Desktop specification, but the GIO probe exposed a compatibility limitation.
- Desktop ownership now uses file stem or exact Exec path; a pre-existing `<slug>.desktop` or `<slug>-*.desktop` whose Exec points to a same-named system binary (`/usr/bin/<slug>`) remains inherently ambiguous (the existing `alpha-handler.desktop` test deliberately preserves legacy stem-prefix updates). Should the tool refuse to touch such entries or install under a distinct filename instead?
- Should the dual Bash/Python config parser eventually be unified via code generation, or is the parity fixture sufficient?
- The GUI and import dialog passed a manual display-backed smoke test with temporary directories; automated display-backed coverage remains useful.
