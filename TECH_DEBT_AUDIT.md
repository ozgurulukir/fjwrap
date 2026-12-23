# Tech Debt Audit

## Executive Summary

The codebase is healthy after this review: 43 tests, Ruff, Python compilation, Bash syntax checking, ShellCheck, Desktop validation, and a real GIO launch all pass. The main risks were contract drift between Python and generated Bash, plus incomplete Desktop `Exec` escaping. Four concrete findings were fixed; no critical unresolved finding was confirmed in the reviewed paths. All four fixes were quick wins under 30 minutes each.

## Mental Model

`appimage` is a Python CLI that scans `APPS_DIR` and configured extra folders, generates Bash/firejail wrappers, and synchronizes GNOME desktop entries. `sandbox_config.py` is the shared slug, discovery, AppImage detection, path-rule, and `.conf` contract used by the CLI and GTK4 GUI. `appimage-gui` invokes the CLI, while `settings_dialog.py` edits per-application configuration and `import_dialog.py` handles file imports and extra-folder configuration. The tests redirect all writable directories to temporary locations.

## Findings Table

| ID | Category | File:Line | Severity | Effort (Hours) | Description | Recommendation |
| --- | --- | --- | --- | --- | --- | --- |
| TD-01 | Security / contract | `appimage:80-81` | High | 0.5 | Bash `read` silently drops NUL bytes, so a value such as `net=off\0` could be accepted by the wrapper while Python ignored it. | Translate NUL to SOH before the existing control-character validation; covered by path and flag regression tests. **Fixed.** |
| TD-02 | Type / contract | `sandbox_config.py:217-237`, `sandbox_config.py:254-260` | High | 0.5 | Strict UTF-8 decoding made Python discard the whole config when one invalid byte was present, while Bash still applied valid lines. | Use `surrogateescape` for config reads and writes so both sides preserve Linux filename bytes and process the same lines. **Fixed.** |
| TD-03 | Correctness | `appimage:443-455` | High | 1 | Desktop `Exec` escaping did not produce launchable entries for quotes, backslashes, dollar signs, or backticks in paths. | Escape each character for both Desktop string parsing and quoted-argument parsing; verified with `desktop-file-validate` and GIO. **Fixed.** |
| TD-04 | Correctness | `appimage:839-840` | Medium | 0.25 | A targeted install returned exit status 0 when every selected app was skipped, unlike targeted removal and unknown selectors. | Return 1 whenever selectors were supplied but no app was processed. **Fixed.** |
| TD-05 | Compatibility / open | `appimage:451-452` | Medium | 2 | Literal `%` in an executable path is spec-escaped as `%%`, but the GIO probe could not launch that unusual executable path. | Keep the spec-compliant behavior unless the maintainer requires `%` in `BIN_DIR`; if required, design and test a safe executable alias. **Open question.** |

## Top 5 Priorities

1. **TD-01 — NUL parser parity** (fixed): high security impact for very low effort.
2. **TD-02 — invalid-byte config parity** (fixed): high impact for very low effort.
3. **TD-03 — Desktop Exec escaping** (fixed): high correctness impact; retain the GIO launch check.
4. **TD-04 — targeted install status** (fixed): low effort and improves automation reliability.
5. **GUI and percent-path compatibility** (open): validate on the maintainer's supported GTK/GNOME versions before expanding scope.

## Quick Wins Checklist

- [x] Reject NUL-containing config values consistently in Python and Bash.
- [x] Preserve valid config lines when other lines contain invalid UTF-8.
- [x] Round-trip non-UTF-8 Linux paths through `save_config` and `load_config`.
- [x] Correct Desktop escaping and make targeted empty installs fail.
- [ ] Add an automated display-backed GUI smoke test when a graphical test environment is available.

## Looks Bad But Is Fine

- The extensionless `appimage` and `appimage-gui` entry points and files over 500 lines are intentional for this six-code-file tool set; the project explicitly has no dependency manager or package layout.
- The generated runtime wrapper remains Bash rather than Python. This is a deliberate launch-hot-path choice, and the generated wrapper passes both `bash -n` and ShellCheck.
- The broad `except BaseException` blocks in atomic-write cleanup re-raise the original exception after removing the temporary file; they do not swallow errors.
- `TARGET_APP=` wrapper recognition and the byte-8 `AI` AppImage signature are documented compatibility contracts, not accidental magic strings.

## Open Questions

- Should non-UTF-8 filenames remain supported through `surrogateescape`? This matches Bash and normal Linux filename behavior, but strict UTF-8-only configs would be a different policy.
- Should literal `%` in `BIN_DIR` be supported on the maintainer's GNOME/GIO versions? The current code follows the Desktop specification, but the GIO probe exposed a compatibility limitation.
- The GUI and import dialog passed a manual display-backed smoke test with temporary directories; automated display-backed coverage remains useful.
