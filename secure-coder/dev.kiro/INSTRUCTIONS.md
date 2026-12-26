# Secure Coder

This power helps you write secure code and find and fix vulnerabilities in existing code.

## What it covers

- **Writing code:** the `secure-coding.md` steering file holds the rules to follow for every change. They cover injection, secrets, auth, crypto, config and dependencies, based on the OWASP Top 10 and CWE Top 25.
- **Reviewing code:** the `security-review` skill runs `seccheck.py`. The script merges built-in pattern rules (Python, JS/TS, Java, PHP, C/C++, C#, Go, Dockerfiles and secrets in any file) with Semgrep, Bandit, Gitleaks, pip-audit and npm audit when they're installed. Findings are numbered (F1, F2, ...) and secrets are always redacted.
- **Fixing:** one finding at a time, and only after the user approves that specific change.

## Where to start

- "Review this project for security issues" → `security-review` skill, full scan
- "Check my changes before I commit" → `seccheck.py scan . --changed`
- "Write a login endpoint" → follow the steering rules and say which ones you applied

## Requirements

Python 3.8 or later. The external scanners are optional. Run `seccheck.py doctor` to see which ones are installed and how to install the rest. Settings live in `~/.kiro/secure-coder/config.json`, or in the file named by `KIRO_SECURE_CODER_CONFIG`.
