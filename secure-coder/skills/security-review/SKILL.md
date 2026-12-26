---
name: security-review
description: Find and fix security vulnerabilities in code. Runs seccheck.py (built-in rules plus Semgrep, Bandit, Gitleaks, pip-audit and npm audit when installed), triages the findings, explains each one, and fixes them one at a time, only after the user approves each fix.
license: MIT
compatibility: Requires Python 3.8+. Optional scanners - semgrep, bandit, gitleaks, pip-audit, npm
metadata:
  author: Inams
  version: "1.0.0"
---

# Security review with seccheck.py

When the power is installed, the script is at `~/.kiro/powers/installed/secure-coder/skills/security-review/scripts/seccheck.py` (on Windows, `%USERPROFILE%\.kiro\powers\installed\secure-coder\...`). Run it with `python`, or `python3` on macOS and Linux. If the file isn't there, search for `seccheck.py` under `~/.kiro`.

The last thing it prints is one JSON object. Read `ok`, `counts`, `scanners`, `findings` and `files` from it.

## The one rule: ask before every fix

Never change code without the user's approval for that specific fix.
- Propose **one finding at a time**. If several findings are the same flaw on the same lines, you can group them, but say which IDs the change covers.
- Show the exact change before applying it: the file, the lines, and a before/after diff.
- Wait for an answer. "yes" applies the fix. "no" or "skip" moves on to the next finding. "stop" ends the fixing. Silence or any other answer is not approval.
- A "yes" covers only the change you showed. If you then need a different or bigger change, ask again.
- Also ask first before installing packages, upgrading dependencies, deleting files, rewriting git history or rotating keys.
- **Never print a secret in full**, whether in triage notes, diffs or summaries. Show only the first 4 characters followed by `****` (for example `- GITHUB_TOKEN = "ghp_****"`). The real value stays in the file; the user doesn't need it in the chat log.
- The user can say "fix all low findings" or "yes to all of the same kind". Only then may you apply that group without asking each time. Still list each change as you make it.

## Step 1: Check the scanners (once per session)

```
python seccheck.py doctor
```

The built-in rules always work. For each missing scanner, tell the user the `install` hint once and keep going. Don't install anything yourself unless they agree.

## Step 2: Scan

| Goal | Command |
|---|---|
| Whole project | `scan <path>` |
| Only what changed since the last commit (good before a commit or PR) | `scan <path> --changed` |
| Changed since a branch | `scan <path> --changed main` |
| One file | `scan path/to/file.py` |
| Secrets in all of git history | `scan <path> --only gitleaks --history` |
| Just dependencies | `scan <path> --only pip_audit npm_audit` |
| CI gate | `scan <path> --fail-on high` (exit code 2 if anything high or worse) |

Other options:
- `--min-severity medium`: hide anything below medium.
- `--output-dir <dir>`: where to write the report files. The default is the current folder. To keep reports out of the user's repo, pick a folder outside it or one that's in `.gitignore`.
- `--no-report`: don't write report files.

Each finding has an `id` (F1, F2, ...), `severity`, `title`, `file`, `line`, `cwe`, `tools` and `also`. The `also` list holds other tools' names for the same line. The full details, fix hints and redacted code are in the report's JSON or Markdown file.

## Step 3: Triage before you report

Scanners produce false positives. For each finding, open the code and check it in context:
- **Real:** untrusted input reaches the dangerous call, or a real secret is committed.
- **Probably safe:** the value is a constant, it's validated or allow-listed first, or it's test code or a fixture. Say why.
- **Unsure:** say what you'd need to know.

Group the user's view by what matters, not by tool:
1. **Critical/high, confirmed:** secrets, injection (SQL, command, code), unsafe deserialization, auth bypass, disabled TLS.
2. **Vulnerable dependencies:** package, current version, fixed version, and whether the vulnerable code is likely used.
3. **Medium/low:** a short list.
4. **Dismissed as false positives,** each with a one-line reason.

For every real issue, explain in two or three sentences how an attacker would use it, in plain words.

## Step 4: Fix, one approved change at a time

For each finding you propose to fix, in order of severity:

```
F4 · HIGH · SQL injection (CWE-89) · app.py:12
An attacker can put ' OR '1'='1 in ?name= and read every user.
Proposed fix: use a parameter instead of an f-string.

- rows = conn.execute(f"SELECT * FROM users WHERE name = '{name}'").fetchall()
+ rows = conn.execute("SELECT * FROM users WHERE name = ?", (name,)).fetchall()

Apply this fix? (yes / no / skip / stop)
```

Fix rules:
- Make the smallest change that removes the flaw. Keep the code's style, and don't refactor anything else.
- Fix the cause, not the symptom. Use parameterized queries rather than escaping, an argument list rather than a "safer" shell string, and `textContent` or a sanitizer rather than a regex.
- **For secrets:** move the value to an environment variable and add a `.env.example` placeholder. Tell the user that **the secret must be rotated**, because it's in git history. Deleting it from the code doesn't make it safe.
- **For dependencies:** propose the exact version bump. Warn about major-version changes. Ask before running `npm audit fix`, `pip install -U` or editing a lockfile.
- If a fix needs a decision only the user can make (an allowed-origins list, an allowed redirect list, a key storage choice), ask for it.
- If the project has tests, offer to run them after the fixes.

## Step 5: Verify

After the approved fixes, re-scan only what changed (`scan <path> --changed`), or re-scan the files you touched. Then report:
- What was fixed, by ID
- What was skipped
- What's still open
- What the user must do outside the code: rotate keys, update deployed secrets, and decide about history cleanup

## Settings

```
python seccheck.py config path | show | init
python seccheck.py rules        # list the built-in rules
```

These keys live in `~/.kiro/secure-coder/config.json`. Any key you leave out uses the default.
- `min_severity`: the lowest severity to report
- `scanners`: turn single scanners on or off, e.g. `{"semgrep": false}`
- `semgrep_configs`: Semgrep rule packs, default `["p/default"]`. Others include `p/owasp-top-ten`, `p/python`, `p/javascript` and `p/secrets`
- `ignore_paths`: folder and file globs to skip
- `suppress`: accepted false positives, as a rule id (`PY-HASH`), `path:line` (`app.py:30`) or `path:rule` (`tests/*:SECRET-GENERIC`)
- `output_dir`, `formats`, `timeout_seconds`, `max_file_kb`

A single line can also be suppressed in the code with a `seccheck: ignore` comment. Comments like `nosec`, `nosemgrep` and `gitleaks:allow` work too. Only suggest these for findings the user has confirmed are false positives.
