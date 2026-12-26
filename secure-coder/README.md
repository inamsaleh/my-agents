# secure-coder

A Kiro power for writing secure code and for finding and fixing vulnerabilities. **It asks before every fix.**

## What it does

- **Writes code securely by default.** It follows rules based on the OWASP Top 10 and CWE Top 25: parameterized queries, no shell injection, secrets kept in the environment, safe password hashing, TLS left on, least privilege, and so on.
- **Reviews code.** One command runs every scanner you have and merges the results into a numbered list (F1, F2, ...). The agent then reads the code to separate real issues from false positives.
- **Fixes code one change at a time.** For each finding it shows a before/after diff and asks `Apply this fix? (yes / no / skip / stop)`. Nothing changes until you say yes.

| Scanner | Finds | Install |
|---|---|---|
| built-in (always on) | ~60 rules: SQL/command/code injection, XSS, unsafe deserialization, weak crypto, TLS off, debug mode, secrets. Covers Python, JS/TS, Java, PHP, C/C++, C#, Go and Dockerfiles | nothing |
| Semgrep | Code flaws in ~30 languages, including data-flow (taint) rules | `pip install semgrep` |
| Bandit | Python security issues | `pip install bandit` |
| Gitleaks | Secrets in files or in the whole git history | `winget install Gitleaks.Gitleaks` / `brew install gitleaks` |
| pip-audit | Known CVEs in `requirements*.txt` | `pip install pip-audit` |
| npm audit | Known CVEs in `package-lock.json` | comes with Node.js |

Secrets are always redacted in output and reports. The scanner never modifies your files.

## Install

From the repo root:

```powershell
.\install.ps1 -Power secure-coder      # Windows
```

```bash
./install.sh secure-coder              # macOS / Linux
```

Then start it:

```bash
kiro-cli chat --agent secure-coder
```

## Use

- "Review this repo for security issues."
- "Check what I changed before I commit."
- "Scan the git history for leaked keys."
- "Write a Flask login route with password reset."
- "Are my npm dependencies safe?"

The scanner also runs on its own, for example in CI:

```bash
python secure-coder/skills/security-review/scripts/seccheck.py scan . --fail-on high
```

Exit code 2 means a high or critical finding.

## Configure

Settings are in `~/.kiro/secure-coder/config.json`. The installer creates it. See [config.example.json](config.example.json) for every key.

```json
{
  "min_severity": "medium",
  "semgrep_configs": ["p/default", "p/owasp-top-ten"],
  "ignore_paths": [".git", "node_modules", "tests/fixtures"],
  "suppress": ["PY-HASH", "scripts/legacy.py:42", "tests/*:SECRET-GENERIC"],
  "scanners": { "npm_audit": false }
}
```

To mark one line as a known false positive, add a `seccheck: ignore` comment on it.

## Permissions

The bundled agent file (`agents/secure-coder.json`) pre-approves only these commands:
- the `seccheck.py` scanner
- read-only git commands

Every file write is set to **ask**, so Kiro also asks you at the tool level, in addition to the agent's own "Apply this fix?" question.

## Limits

Static scanners miss logic flaws, such as broken access control or business-rule bugs, and they flag some safe code. The agent reviews findings in context, but its review doesn't replace a penetration test or an expert security audit for high-risk systems.
