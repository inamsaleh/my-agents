#!/usr/bin/env python3
"""seccheck - security scan wrapper used by the Kiro "secure-coder" power.

Standard library only. Runs whichever scanners are installed and merges their
results into one report with numbered findings (F1, F2, ...):

  builtin     pattern rules shipped in this file (always available)
  semgrep     code flaws in ~30 languages          pip install semgrep
  bandit      Python security issues                pip install bandit
  gitleaks    hard-coded secrets (files or history) winget/brew install gitleaks
  pip-audit   vulnerable Python dependencies        pip install pip-audit
  npm-audit   vulnerable npm dependencies           comes with Node.js

  python seccheck.py scan <path> [--changed [REF]] [--history] [--fail-on high]
  python seccheck.py doctor | rules | config show|path|init

The last thing printed to stdout is one JSON object. Secrets are always
redacted in output and reports. seccheck never modifies scanned files.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

VERSION = "1.0.0"
SEVERITIES = ["info", "low", "medium", "high", "critical"]
RANK = {s: i for i, s in enumerate(SEVERITIES)}

DEFAULT_CONFIG: dict = {
    "output_dir": None,                 # null = current folder
    "formats": ["md", "json"],
    "min_severity": "low",
    "scanners": {"builtin": True, "semgrep": True, "bandit": True, "gitleaks": True,
                 "pip_audit": True, "npm_audit": True},
    "semgrep_configs": ["p/default"],
    "ignore_paths": [".git", "node_modules", "venv", ".venv", "env", "__pycache__", "dist", "build",
                     "target", "vendor", ".next", ".nuxt", "coverage", ".tox", ".mypy_cache",
                     ".pytest_cache", "*.min.js", "*.map", "security-report-*"],
    # rule ids, "path:line", or "path:rule" (globs allowed). Defaults hide Bandit's "import subprocess/pickle" notices.
    "suppress": ["B403-*", "B404-*"],
    "timeout_seconds": 600,
    "max_file_kb": 1024,
}

ENV_CONFIG = "KIRO_SECURE_CODER_CONFIG"
USER_CONFIG = Path.home() / ".kiro" / "secure-coder" / "config.json"

INSTALL = {
    "semgrep": "pip install semgrep",
    "bandit": "pip install bandit",
    "gitleaks": "winget install Gitleaks.Gitleaks  |  brew install gitleaks  |  https://github.com/gitleaks/gitleaks/releases",
    "pip_audit": "pip install pip-audit",
    "npm_audit": "install Node.js (npm audit is built in)",
}

CWE_NAMES = {
    22: "Path traversal", 78: "OS command injection", 79: "Cross-site scripting (XSS)", 89: "SQL injection",
    94: "Code injection", 95: "Eval injection", 98: "File inclusion", 120: "Buffer overflow",
    242: "Dangerous function", 250: "Running with unneeded privileges", 295: "Improper certificate validation",
    327: "Broken or risky crypto", 328: "Weak hash", 338: "Weak random numbers", 347: "Improper signature check",
    352: "CSRF", 377: "Insecure temporary file", 489: "Debug code left enabled", 502: "Unsafe deserialization",
    532: "Sensitive data in logs", 538: "Sensitive file exposed", 611: "XML external entities (XXE)",
    798: "Hard-coded credentials", 918: "Server-side request forgery", 922: "Insecure storage of sensitive data",
    942: "Overly permissive CORS", 1035: "Vulnerable third-party component", 1321: "Prototype pollution",
}


class SecError(Exception):
    pass


# ------------------------------------------------------------------ config

def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(explicit: str | None):
    path = Path(explicit or os.environ.get(ENV_CONFIG) or USER_CONFIG).expanduser()
    if path.is_file():
        try:
            return deep_merge(DEFAULT_CONFIG, json.loads(path.read_text(encoding="utf-8"))), path, True
        except json.JSONDecodeError as e:
            raise SecError(f"config file {path} is not valid JSON: {e}")
    if explicit:
        raise SecError(f"config file not found: {path}")
    return copy.deepcopy(DEFAULT_CONFIG), path, False


# ------------------------------------------------------------------ builtin rules

PY = (".py",)
JS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte")
JAVA = (".java", ".kt")
PHP = (".php",)
C = (".c", ".h", ".cpp", ".cc", ".hpp")
CS = (".cs",)
GO = (".go",)
ANY = ("*",)
DOCKER = ("dockerfile",)

TOKEN_CTX = r"(?i)(token|passw|secret|api_?key|session|nonce|salt|otp|reset|csrf)"
SQL_CTX = r"(?i)\b(select|insert|update|delete|where|from|into|values)\b"
PLACEHOLDER = (r"(?i)(example|placeholder|changeme|change_me|your[_-]|xxx+|\$\{|<[^>]+>|\*\*\*|dummy|sample|"
               r"redacted|getenv|environ|process\.env|env\(|config\[|settings\.|\{\{)")


class Rule:
    def __init__(self, rid, langs, severity, cwe, title, pattern, fix, requires=None, exclude=None, secret=False):
        self.id, self.langs, self.severity, self.cwe, self.title, self.fix = rid, langs, severity, cwe, title, fix
        self.rx = re.compile(pattern)
        self.requires = re.compile(requires) if requires else None
        self.exclude = re.compile(exclude) if exclude else None
        self.secret = secret

    def applies(self, ext: str, name: str) -> bool:
        if "*" in self.langs:
            return True
        if "dockerfile" in self.langs and (name == "dockerfile" or name.startswith("dockerfile.") or ext == ".dockerfile"):
            return True
        return ext in self.langs


R = Rule
RULES = [
    # Python
    R("PY-EVAL", PY, "high", 95, "eval/exec on dynamic input", r"(?<![\w.])(eval|exec)\s*\(",
      "Avoid eval/exec. Parse data with json.loads or ast.literal_eval, or map allowed names to functions."),
    R("PY-PICKLE", PY, "high", 502, "Unsafe deserialization (pickle)", r"\b(c?[Pp]ickle|dill|shelve|marshal)\.loads?\s*\(",
      "Never unpickle data you don't fully control. Use JSON, or sign the data and verify the signature first."),
    R("PY-YAML", PY, "medium", 502, "yaml.load without SafeLoader", r"\byaml\.(load|load_all)\s*\(",
      "Use yaml.safe_load(), or pass Loader=yaml.SafeLoader.", exclude=r"Safe"),
    R("PY-SHELL", PY, "high", 78, "Shell command with shell=True", r"subprocess\.\w+\(.*shell\s*=\s*True",
      "Pass the command as a list and drop shell=True, e.g. subprocess.run(['ls', path])."),
    R("PY-OSSYSTEM", PY, "medium", 78, "os.system / os.popen runs a shell", r"\bos\.(system|popen)\s*\(",
      "Use subprocess.run([...]) with a list of arguments and no shell."),
    R("PY-SQL", PY, "high", 89, "SQL built with string formatting",
      r"\.(execute|executemany|executescript|raw|text)\s*\(\s*(f[\"']|(\"[^\"]*\"|'[^']*')\s*(%|\+|\.format))",
      "Use parameters: cursor.execute('SELECT ... WHERE id = %s', (user_id,)) or the ORM's query API.",
      requires=SQL_CTX),
    R("PY-TLS", PY, "medium", 295, "TLS certificate check disabled", r"verify\s*=\s*False|_create_unverified_context|CERT_NONE",
      "Keep certificate verification on. For a private CA, pass verify='/path/ca.pem'."),
    R("PY-DEBUG", PY, "low", 489, "Debug mode enabled", r"\.run\(.*debug\s*=\s*True|^\s*DEBUG\s*=\s*True",
      "Read debug from an environment variable and default it to off in production."),
    R("PY-HASH", PY, "low", 328, "Weak hash (MD5/SHA-1)", r"hashlib\.(md5|sha1)\s*\(|hashlib\.new\(\s*[\"'](md5|sha1)",
      "For passwords use bcrypt/argon2/scrypt; for integrity use SHA-256. Fine for non-security checksums.",
      exclude=r"usedforsecurity\s*=\s*False"),
    R("PY-RANDOM", PY, "medium", 338, "Predictable random used for a secret", r"\brandom\.(random|randint|choice|choices|randrange|getrandbits)\(",
      "Use the secrets module: secrets.token_urlsafe(32), secrets.choice(...).", requires=TOKEN_CTX),
    R("PY-MKTEMP", PY, "medium", 377, "tempfile.mktemp is race-prone", r"tempfile\.mktemp\s*\(",
      "Use tempfile.NamedTemporaryFile() or tempfile.mkstemp()."),
    R("PY-AUTOESCAPE", PY, "medium", 79, "Template autoescaping turned off", r"autoescape\s*=\s*False",
      "Keep autoescape=True (or select_autoescape()) for HTML templates."),
    R("PY-MARKSAFE", PY, "medium", 79, "mark_safe / Markup on possibly untrusted data", r"\b(mark_safe|Markup)\s*\(",
      "Escape user data first (django.utils.html.format_html / markupsafe.escape)."),
    R("PY-BIND-ALL", PY, "low", 200, "Server bound to all interfaces", r"host\s*=\s*[\"']0\.0\.0\.0[\"']",
      "Bind to 127.0.0.1 unless the service must be reachable from other machines."),

    # JavaScript / TypeScript
    R("JS-EVAL", JS, "high", 95, "eval / new Function on dynamic input", r"(?<![\w.])eval\s*\(|new\s+Function\s*\(",
      "Don't evaluate strings as code. Use JSON.parse for data, or a lookup table of allowed actions."),
    R("JS-INNERHTML", JS, "medium", 79, "Assigning HTML from a variable", r"\.(innerHTML|outerHTML)\s*\+?=(?!=)\s*(?![\"'`]\s*;?\s*$)",
      "Use textContent, or sanitize with DOMPurify.sanitize() before inserting HTML."),
    R("JS-DANGEROUS-HTML", JS, "medium", 79, "dangerouslySetInnerHTML", r"dangerouslySetInnerHTML",
      "Render text normally, or sanitize the HTML with DOMPurify first."),
    R("JS-DOCWRITE", JS, "medium", 79, "document.write", r"document\.write(ln)?\s*\(",
      "Build DOM nodes with createElement/textContent instead."),
    R("JS-EXEC", JS, "high", 78, "Shell command built from a string",
      r"\b(exec|execSync)\s*\(\s*(`[^`]*\$\{|(\"[^\"]*\"|'[^']*')\s*\+)|spawn\w*\(.*shell\s*:\s*true",
      "Use execFile/spawn with an argument array and no shell."),
    R("JS-SQL", JS, "high", 89, "SQL built with string interpolation",
      r"\.(query|execute|raw|run|all|get)\s*\(\s*(`[^`]*\$\{|(\"[^\"]*\"|'[^']*')\s*\+)",
      "Use placeholders: db.query('SELECT ... WHERE id = $1', [id]).", requires=SQL_CTX),
    R("JS-TLS", JS, "medium", 295, "TLS certificate check disabled",
      r"rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*[\"']?0",
      "Keep certificate checks on. For a private CA, pass it with the ca option."),
    R("JS-RANDOM", JS, "medium", 338, "Math.random used for a secret", r"Math\.random\s*\(",
      "Use crypto.randomBytes / crypto.randomUUID() (Node) or crypto.getRandomValues() (browser).", requires=TOKEN_CTX),
    R("JS-CORS", JS, "low", 942, "CORS allows any origin",
      r"origin\s*:\s*[\"']\*[\"']|Access-Control-Allow-Origin[\"']?\s*[,:]\s*[\"']\*",
      "List the allowed origins explicitly, especially if cookies or auth headers are used."),
    R("JS-JWT-NONE", JS, "high", 347, "JWT accepts the 'none' algorithm", r"algorithms\s*:\s*\[[^\]]*[\"']none[\"']",
      "Allow only the algorithm you sign with, e.g. algorithms: ['HS256']."),
    R("JS-JWT-DECODE", JS, "medium", 347, "jwt.decode does not verify the signature", r"\bjwt\.decode\s*\(",
      "Use jwt.verify(token, key, { algorithms: [...] }) for anything you trust."),
    R("JS-HASH", JS, "low", 328, "Weak hash (MD5/SHA-1)", r"createHash\(\s*[\"'](md5|sha1)[\"']",
      "Use bcrypt/argon2 for passwords, SHA-256 for integrity."),
    R("JS-LOCALSTORAGE", JS, "low", 922, "Auth token stored in localStorage",
      r"localStorage\.setItem\(\s*[\"'][^\"']*(token|jwt|session|auth)",
      "Prefer an HttpOnly, Secure, SameSite cookie so scripts (and XSS) can't read it."),
    R("JS-REDIRECT", JS, "medium", 601, "Redirect to a URL from the request", r"res\.redirect\(\s*req\.(query|body|params)",
      "Only redirect to relative paths or an allow-list of hosts."),
    R("JS-PATH", JS, "medium", 22, "File path from the request", r"(readFile|createReadStream|sendFile|unlink)\w*\(.*req\.(query|body|params)",
      "Resolve the path and check it stays inside the allowed folder (path.resolve + startsWith)."),

    # Java / Kotlin
    R("JAVA-SQL", JAVA, "high", 89, "SQL built with string concatenation",
      r"(executeQuery|executeUpdate|execute|prepareStatement|createQuery|createNativeQuery)\s*\(\s*\"[^\"]*\"\s*\+",
      "Use PreparedStatement with ? placeholders and setString/setInt.", requires=SQL_CTX),
    R("JAVA-EXEC", JAVA, "medium", 78, "Runtime.exec", r"Runtime\.getRuntime\(\)\.exec\s*\(",
      "Use ProcessBuilder with a fixed command and separate arguments; never pass user input to a shell."),
    R("JAVA-DESER", JAVA, "medium", 502, "Java object deserialization", r"new\s+ObjectInputStream\s*\(|\.readObject\s*\(\s*\)",
      "Avoid native deserialization of untrusted data; use JSON, or an ObjectInputFilter allow-list."),
    R("JAVA-RANDOM", JAVA, "medium", 338, "java.util.Random used for a secret", r"new\s+Random\s*\(",
      "Use java.security.SecureRandom.", requires=TOKEN_CTX),
    R("JAVA-HASH", JAVA, "low", 328, "Weak hash (MD5/SHA-1)", r"MessageDigest\.getInstance\(\s*\"(MD5|SHA-?1)\"",
      "Use SHA-256 for integrity, bcrypt/argon2/PBKDF2 for passwords."),
    R("JAVA-TRUSTALL", JAVA, "high", 295, "Trust manager accepts every certificate",
      r"checkServerTrusted\([^)]*\)\s*(throws[^{]*)?\{\s*\}|ALLOW_ALL_HOSTNAME_VERIFIER|setHostnameVerifier\(.*->\s*true",
      "Remove the custom trust manager; use the default, or load your private CA into a TrustStore."),
    R("JAVA-XXE", JAVA, "low", 611, "XML parser: check external entities are disabled",
      r"(DocumentBuilderFactory|SAXParserFactory|XMLInputFactory)\.newInstance\(\)",
      "Set FEATURE_SECURE_PROCESSING and disallow-doctype-decl before parsing untrusted XML."),

    # PHP
    R("PHP-EXEC", PHP, "high", 78, "Shell command with a variable", r"\b(system|exec|shell_exec|passthru|popen|proc_open)\s*\(.*\$",
      "Avoid shell calls; if needed, wrap each argument in escapeshellarg()."),
    R("PHP-EVAL", PHP, "high", 95, "eval", r"(?<![\w>])eval\s*\(", "Remove eval; use explicit logic."),
    R("PHP-SQL", PHP, "high", 89, "SQL with request data", r"(mysqli?_query|->query|->exec)\s*\(.*\$_(GET|POST|REQUEST|COOKIE)",
      "Use PDO prepared statements with bound parameters."),
    R("PHP-XSS", PHP, "high", 79, "Echoing request data", r"\b(echo|print)\b.*\$_(GET|POST|REQUEST|COOKIE)",
      "Escape output with htmlspecialchars($v, ENT_QUOTES, 'UTF-8')."),
    R("PHP-UNSERIALIZE", PHP, "high", 502, "unserialize on request data", r"unserialize\s*\(\s*\$_",
      "Use json_decode instead."),
    R("PHP-INCLUDE", PHP, "critical", 98, "File include from request data", r"\b(include|require)(_once)?\b.*\$_(GET|POST|REQUEST|COOKIE)",
      "Map allowed page names to fixed file paths."),

    # C / C++
    R("C-GETS", C, "high", 242, "gets() can always overflow", r"(?<![\w.])gets\s*\(", "Use fgets(buf, sizeof buf, stdin)."),
    R("C-UNSAFE-STR", C, "medium", 120, "Unbounded string copy", r"(?<![\w.])(strcpy|strcat|sprintf|vsprintf)\s*\(",
      "Use snprintf / strncpy with the buffer size (or strlcpy where available)."),

    # C#
    R("CS-SQL", CS, "high", 89, "SQL built with string concatenation", r"SqlCommand\(\s*(\$\"|\"[^\"]*\"\s*\+)",
      "Use SqlParameter: cmd.Parameters.AddWithValue(\"@id\", id).", requires=SQL_CTX),
    R("CS-BINFMT", CS, "high", 502, "BinaryFormatter deserialization", r"\bBinaryFormatter\b",
      "BinaryFormatter is unsafe and obsolete; use System.Text.Json."),

    # Go
    R("GO-SQL", GO, "high", 89, "SQL built with fmt.Sprintf", r"\.(Query|QueryRow|Exec|QueryContext|ExecContext)\(\s*(ctx,\s*)?fmt\.Sprintf\(",
      "Use placeholders: db.Query(\"... WHERE id = $1\", id)."),
    R("GO-TLS", GO, "medium", 295, "TLS certificate check disabled", r"InsecureSkipVerify\s*:\s*true",
      "Remove InsecureSkipVerify; add your CA to RootCAs if needed."),

    # Dockerfile
    R("DOCKER-ROOT", DOCKER, "low", 250, "Container runs as root", r"^\s*USER\s+(root|0)\s*$",
      "Create an unprivileged user and switch to it with USER app."),
    R("DOCKER-SECRET", DOCKER, "high", 798, "Secret baked into the image", r"^\s*(ENV|ARG)\s+\w*(PASSWORD|SECRET|TOKEN|API_?KEY)\w*[= ]\S+",
      "Pass secrets at runtime (docker secrets, env from the orchestrator), not in the Dockerfile.", exclude=PLACEHOLDER),

    # Secrets (any text file)
    R("SECRET-AWS", ANY, "critical", 798, "AWS access key", r"\b(AKIA|ASIA)[0-9A-Z]{16}\b",
      "Revoke the key in AWS IAM now, then load credentials from the environment or an AWS profile.", secret=True),
    R("SECRET-PRIVATE-KEY", ANY, "critical", 798, "Private key in source", r"-----BEGIN (RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----",
      "Remove the key, rotate it, and load it from a secret store or a file outside the repo.", secret=True),
    R("SECRET-GITHUB", ANY, "critical", 798, "GitHub token", r"\bgh[pousr]_[A-Za-z0-9]{36,}\b",
      "Revoke the token on GitHub and read it from an environment variable.", secret=True),
    R("SECRET-STRIPE", ANY, "critical", 798, "Stripe live secret key", r"\b[sr]k_live_[0-9a-zA-Z]{20,}\b",
      "Roll the key in the Stripe dashboard and load it from the environment.", secret=True),
    R("SECRET-SLACK", ANY, "high", 798, "Slack token", r"\bxox[baprs]-[A-Za-z0-9-]{10,}",
      "Revoke the token and load it from the environment.", secret=True),
    R("SECRET-GOOGLE", ANY, "high", 798, "Google API key", r"\bAIza[0-9A-Za-z_\-]{35}\b",
      "Restrict or rotate the key in Google Cloud, and keep it out of source.", secret=True),
    R("SECRET-OPENAI", ANY, "high", 798, "OpenAI/Anthropic-style API key", r"\bsk-(proj-|ant-)?[A-Za-z0-9_\-]{32,}",
      "Rotate the key and read it from an environment variable.", secret=True),
    R("SECRET-DB-URL", ANY, "high", 798, "Database URL with a password",
      r"\b(postgres(ql)?|mysql|mariadb|mongodb(\+srv)?|redis|amqp|mssql)://[^:\s/\"']+:(?P<val>[^@\s\"']{3,})@",
      "Move the connection string to an environment variable or secret store and rotate the password.",
      exclude=PLACEHOLDER, secret=True),
    R("SECRET-GENERIC", ANY, "high", 798, "Hard-coded password or API key",
      r"(?i)[\"']?\b[\w-]*?(password|passwd|pwd|secret|secret_key|api[_-]?key|apikey|access[_-]?token|auth[_-]?token|client[_-]?secret|private[_-]?key)\b[\"']?\s*[:=]\s*[\"'](?P<val>[^\"'\s]{6,})[\"']",
      "Read it from an environment variable or secret manager, and rotate the value if it was ever committed.",
      exclude=PLACEHOLDER, secret=True),
]

INLINE_IGNORE = re.compile(r"seccheck:\s*ignore|nosec\b|nosemgrep|gitleaks:allow")
COMMENT_START = re.compile(r"^\s*(#|//|/\*|\*|--|<!--|;)")
SKIP_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".tar", ".7z", ".exe", ".dll",
            ".so", ".dylib", ".class", ".jar", ".pyc", ".woff", ".woff2", ".ttf", ".mp4", ".mp3", ".mov", ".lock",
            ".svg", ".bin", ".db", ".sqlite"}


# ------------------------------------------------------------------ helpers

def rel(root: Path, p: str | Path) -> str:
    pp = Path(p)
    if not pp.is_absolute():
        pp = (root / pp)
    try:
        return pp.resolve().relative_to(root).as_posix()
    except ValueError:
        return pp.as_posix()


def is_ignored(relpath: str, patterns: list[str]) -> bool:
    parts = relpath.split("/")
    return any(fnmatch.fnmatch(part, pat) for pat in patterns for part in parts) or \
        any(fnmatch.fnmatch(relpath, pat) for pat in patterns)


def walk(root: Path, patterns: list[str]) -> list[str]:
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        d = Path(dirpath)
        dirnames[:] = [n for n in dirnames if not is_ignored(rel(root, d / n), patterns)]
        for n in filenames:
            r = rel(root, d / n)
            if not is_ignored(r, patterns):
                out.append(r)
    return sorted(out)


def find_tool(name: str) -> str | None:
    """shutil.which, plus the folders pip --user, venvs and winget install into (often not on PATH)."""
    found = shutil.which(name)
    if found:
        return found
    dirs = [Path(sys.executable).parent / "Scripts", Path(sys.executable).parent, Path.home() / ".local" / "bin"]
    for scheme in (f"{os.name}_user", "posix_user", "nt_user"):
        try:
            dirs.append(Path(sysconfig.get_path("scripts", scheme)))
        except KeyError:
            pass
    if os.environ.get("LOCALAPPDATA"):
        winget = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet"
        dirs.append(winget / "Links")
        dirs += sorted((winget / "Packages").glob(f"*{name}*"))
    for d in dirs:
        hit = shutil.which(name, path=str(d))
        if hit:
            return hit
    return None


def run(cmd: list[str], cwd: Path | None, timeout: int) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}
    # Tools like semgrep start helper programs from their own folder, so make sure it is on PATH.
    env["PATH"] = str(Path(cmd[0]).parent) + os.pathsep + env.get("PATH", "")
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise SecError(f"{Path(cmd[0]).name} timed out after {timeout}s")
    except OSError as e:
        raise SecError(f"could not run {cmd[0]}: {e}")


def git(root: Path, *args: str) -> str | None:
    exe = shutil.which("git")
    if not exe:
        return None
    p = subprocess.run([exe, "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.stdout if p.returncode == 0 else None


def read_line(root: Path, relpath: str, line: int | None) -> str:
    if not line:
        return ""
    try:
        with open(root / relpath, encoding="utf-8", errors="replace") as f:
            for i, text in enumerate(f, 1):
                if i == line:
                    return text.rstrip("\n")[:240]
    except OSError:
        pass
    return ""


def redact(text: str, secret: str) -> str:
    if not secret:
        return text
    return text.replace(secret, secret[:4] + "****[redacted]")


def finding(tool, rule, severity, cwe, title, file, line, message, fix, snippet="") -> dict:
    return {"tools": [tool], "rule": rule, "severity": severity if severity in RANK else "medium",
            "cwe": cwe, "title": title, "file": file, "line": line, "message": message,
            "fix": fix, "snippet": snippet.strip()[:240]}


def missing(name: str) -> dict:
    return {"status": "not installed", "install": INSTALL.get(name)}


def cwe_num(v) -> int | None:
    if isinstance(v, int):
        return v
    if isinstance(v, dict):
        v = v.get("id")
    if isinstance(v, list):
        v = v[0] if v else None
    m = re.search(r"(\d+)", str(v or ""))
    return int(m.group(1)) if m else None


# ------------------------------------------------------------------ scanners

def scan_builtin(cfg, root, files, ctx):
    out = []
    for r_ in files:
        p = root / r_
        ext, name = p.suffix.lower(), p.name.lower()
        if ext in SKIP_EXT:
            continue
        rules = [x for x in RULES if x.applies(ext, name)]
        try:
            if p.stat().st_size > cfg["max_file_kb"] * 1024:
                continue
            data = p.read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:4096]:
            continue
        for i, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if len(line) > 2000 or INLINE_IGNORE.search(line):
                continue
            comment = bool(COMMENT_START.match(line))
            for rule in rules:
                if comment and not rule.secret:
                    continue
                m = rule.rx.search(line)
                if not m or (rule.requires and not rule.requires.search(line)) or \
                        (rule.exclude and rule.exclude.search(line)):
                    continue
                snippet = line
                if rule.secret:
                    val = m.groupdict().get("val") or m.group(0)
                    snippet = redact(line, val)
                out.append(finding("builtin", rule.id, rule.severity, rule.cwe, rule.title, r_, i,
                                   rule.title + ".", rule.fix, snippet))
    # .env files tracked by git
    tracked = git(root, "ls-files")
    if tracked:
        for t in tracked.splitlines():
            n = t.rsplit("/", 1)[-1]
            if re.fullmatch(r"\.env(\..+)?", n) and not re.search(r"(example|sample|template|dist)$", n):
                out.append(finding("builtin", "ENV-FILE", "medium", 538, "Environment file committed to git", t, None,
                                   f"{t} is tracked by git, so anything in it is in the repo history.",
                                   "git rm --cached the file, add it to .gitignore, commit a .env.example "
                                   "with placeholder values, and rotate any real secrets it held."))
    return out, {"status": "ran", "rules": len(RULES)}


def scan_semgrep(cfg, root, files, ctx):
    exe = find_tool("semgrep")
    if not exe:
        return [], missing("semgrep")
    cmd = [exe, "scan", "--json", "--metrics", "off", "--quiet", "--disable-version-check"]
    for c in cfg["semgrep_configs"]:
        cmd += ["--config", c]
    for pat in cfg["ignore_paths"]:
        cmd += ["--exclude", pat]
    cmd.append(str(root))
    p = run(cmd, root, cfg["timeout_seconds"])
    try:
        data = json.loads(p.stdout)
    except json.JSONDecodeError:
        raise SecError("semgrep failed: " + (p.stderr.strip().splitlines() or ["no output"])[-1][:300])
    sev = {"ERROR": "high", "WARNING": "medium", "INFO": "low", "CRITICAL": "critical", "HIGH": "high",
           "MEDIUM": "medium", "LOW": "low"}
    out = []
    for r_ in data.get("results", []):
        ex, meta = r_.get("extra", {}), r_.get("extra", {}).get("metadata", {})
        f = rel(root, r_["path"])
        line = r_.get("start", {}).get("line")
        title = meta.get("shortlink") and r_["check_id"].split(".")[-1].replace("-", " ") or r_["check_id"]
        out.append(finding("semgrep", r_["check_id"], sev.get(str(ex.get("severity")).upper(), "medium"),
                           cwe_num(meta.get("cwe")), title.capitalize(), f, line,
                           (ex.get("message") or "").strip(), meta.get("fix") or ex.get("fix") or
                           "See the rule documentation: " + str(meta.get("source") or meta.get("shortlink") or ""),
                           read_line(root, f, line)))
    errs = len(data.get("errors", []))
    return out, {"status": "ran", "configs": cfg["semgrep_configs"], **({"parse_errors": errs} if errs else {})}


def scan_bandit(cfg, root, files, ctx):
    exe = find_tool("bandit")
    if not exe:
        return [], missing("bandit")
    py = [f for f in files if f.endswith(".py")]
    if not py:
        return [], {"status": "skipped", "detail": "no Python files"}
    sev = {"HIGH": "high", "MEDIUM": "medium", "LOW": "low"}
    out = []
    for i in range(0, len(py), 150):
        p = run([exe, "-f", "json", "-q", *py[i:i + 150]], root, cfg["timeout_seconds"])
        try:
            data = json.loads(p.stdout)
        except json.JSONDecodeError:
            raise SecError("bandit failed: " + (p.stderr.strip().splitlines() or ["no output"])[-1][:300])
        for r_ in data.get("results", []):
            f = rel(root, r_["filename"])
            s = sev.get(r_.get("issue_severity"), "medium")
            if r_.get("issue_confidence") == "LOW" and s != "high":
                s = "low"
            out.append(finding("bandit", f"{r_['test_id']}-{r_['test_name']}", s, cwe_num(r_.get("issue_cwe")),
                               r_["test_name"].replace("_", " ").capitalize(), f, r_.get("line_number"),
                               r_.get("issue_text", ""), "See " + r_.get("more_info", "the Bandit docs"),
                               read_line(root, f, r_.get("line_number"))))
    return out, {"status": "ran", "files": len(py)}


def scan_gitleaks(cfg, root, files, ctx):
    exe = find_tool("gitleaks")
    if not exe:
        return [], missing("gitleaks")
    fd, report = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    common = ["--report-format", "json", "--report-path", report, "--no-banner", "--redact", "--exit-code", "0",
              "--log-level", "error"]
    history = ctx["history"] and git(root, "rev-parse", "--git-dir") is not None
    try:
        p = run([exe, "git" if history else "dir", str(root), *common], root, cfg["timeout_seconds"])
        if p.returncode != 0 and "unknown command" in (p.stderr + p.stdout).lower():
            p = run([exe, "detect", "--source", str(root), *([] if history else ["--no-git"]), *common],
                    root, cfg["timeout_seconds"])
        if p.returncode != 0:
            raise SecError("gitleaks failed: " + (p.stderr.strip().splitlines() or ["no output"])[-1][:300])
        try:
            data = json.loads(Path(report).read_text(encoding="utf-8") or "[]")
        except json.JSONDecodeError:
            data = []
    finally:
        try:
            os.unlink(report)
        except OSError:
            pass
    out = []
    for r_ in data or []:
        f = rel(root, r_.get("File", ""))
        if is_ignored(f, cfg["ignore_paths"]):
            continue
        commit = r_.get("Commit")
        where = f" (in commit {commit[:8]})" if commit else ""
        out.append(finding("gitleaks", "gitleaks-" + r_.get("RuleID", "secret"), "high", 798,
                           r_.get("Description") or "Secret", f, r_.get("StartLine"),
                           f"Possible secret found{where}.",
                           "Rotate the secret, remove it from the code, and load it from the environment or a "
                           "secret manager." + (" It's in git history, so rotation is required even after "
                                               "deleting it." if commit else ""),
                           (r_.get("Match") or "")[:200]))
    return out, {"status": "ran", "mode": "git history" if history else "files"}


def scan_pip_audit(cfg, root, files, ctx):
    exe = find_tool("pip-audit")
    reqs = [f for f in files if re.fullmatch(r"(.*/)?requirements[^/]*\.txt", f)]
    if not reqs:
        return [], {"status": "skipped", "detail": "no requirements*.txt files"}
    if not exe:
        return [], missing("pip_audit")
    out = []
    for req in reqs:
        lines = (root / req).read_text(encoding="utf-8", errors="replace").splitlines()
        deps = [l for l in (x.split("#")[0].strip() for x in lines) if l and not l.startswith("-")]
        cmd = [exe, "-r", str(root / req), "-f", "json", "--progress-spinner", "off"]
        if deps and all("==" in d for d in deps):
            cmd += ["--no-deps", "--disable-pip"]
        p = run(cmd, root, cfg["timeout_seconds"])
        try:
            data = json.loads(p.stdout)
        except json.JSONDecodeError:
            raise SecError(f"pip-audit failed on {req}: " + (p.stderr.strip().splitlines() or ["no output"])[-1][:300])
        for dep in (data.get("dependencies", []) if isinstance(data, dict) else data):
            for v in dep.get("vulns", []):
                norm = re.sub(r"[-_.]+", "-", dep["name"]).lower()
                ln = next((i for i, l in enumerate(lines, 1)
                           if re.sub(r"[-_.]+", "-", l.strip()).lower().startswith(norm)), None)
                fixv = ", ".join(v.get("fix_versions") or []) or "no fixed version yet"
                ids = ", ".join([v.get("id", "")] + (v.get("aliases") or []))
                out.append(finding("pip-audit", v.get("id", "vuln"), "high", 1035,
                                   f"Vulnerable dependency {dep['name']} {dep.get('version', '')}", req, ln,
                                   f"{ids}: {(v.get('description') or '').strip()[:400]}",
                                   f"Upgrade {dep['name']} to {fixv}.", lines[ln - 1] if ln else ""))
    return out, {"status": "ran", "files": reqs}


def scan_npm_audit(cfg, root, files, ctx):
    locks = [f for f in files if f.rsplit("/", 1)[-1] in ("package-lock.json", "npm-shrinkwrap.json")]
    if not locks:
        return [], {"status": "skipped", "detail": "no package-lock.json"}
    exe = find_tool("npm")
    if not exe:
        return [], missing("npm_audit")
    sev = {"critical": "critical", "high": "high", "moderate": "medium", "low": "low", "info": "info"}
    out = []
    for lock in locks:
        folder = (root / lock).parent
        p = run([exe, "audit", "--json"], folder, cfg["timeout_seconds"])
        try:
            data = json.loads(p.stdout)
        except json.JSONDecodeError:
            raise SecError(f"npm audit failed in {rel(root, folder)}: " +
                           (p.stderr.strip().splitlines() or ["no output"])[-1][:300])
        if "error" in data:
            raise SecError(f"npm audit: {data['error'].get('summary', data['error'])}")
        for name, v in (data.get("vulnerabilities") or {}).items():
            advis = [x for x in v.get("via", []) if isinstance(x, dict)]
            if not advis:
                continue    # only reported because a dependency is vulnerable; that one is listed itself
            a = advis[0]
            fa = v.get("fixAvailable")
            fix = (f"Run npm audit fix" + (" --force (major version change: " + f"{fa.get('name')}@{fa.get('version')})"
                                           if isinstance(fa, dict) and fa.get("isSemVerMajor") else "")
                   if fa else "No fix published yet; consider replacing the package.")
            out.append(finding("npm-audit", str(a.get("source") or a.get("url") or name), sev.get(v.get("severity"), "medium"),
                               cwe_num(a.get("cwe")) or 1035, f"Vulnerable dependency {name} {v.get('range', '')}",
                               lock, None, f"{a.get('title', '')} ({a.get('url', '')})", fix))
    return out, {"status": "ran", "files": locks}


SCANNERS = {"builtin": scan_builtin, "semgrep": scan_semgrep, "bandit": scan_bandit, "gitleaks": scan_gitleaks,
            "pip_audit": scan_pip_audit, "npm_audit": scan_npm_audit}


# ------------------------------------------------------------------ merge, filter, report

SECRET_RULES = [r for r in RULES if r.secret]
QUOTED = re.compile(r"([\"'])([^\"'\s]{6,})\1")


def scrub(text: str, credential: bool) -> str:
    """Redact secrets from any scanner's text. For credential findings, also mask every quoted value."""
    if not text:
        return text
    for r in SECRET_RULES:
        for m in r.rx.finditer(text):
            text = redact(text, m.groupdict().get("val") or m.group(0))
    if credential:
        text = QUOTED.sub(lambda m: m.group(1) + m.group(2)[:3] + "****[redacted]" + m.group(1)
                          if "[redacted]" not in m.group(2) else m.group(0), text)
    return text


def suppressed(f: dict, patterns: list[str]) -> bool:
    keys = [f["rule"], f"{f['file']}:{f['line']}", f"{f['file']}:{f['rule']}"]
    return any(fnmatch.fnmatch(k, p) for p in patterns for k in keys)


def merge(findings: list[dict]) -> list[dict]:
    """One finding per file + line (one fix to approve). The most severe issue leads; the rest go in 'also'."""
    merged: dict = {}
    for f in sorted(findings, key=lambda x: -RANK[x["severity"]]):
        key = (f["file"], f["line"]) if f["line"] else (f["file"], f["rule"], f["title"])
        cur = merged.get(key)
        if not cur:
            merged[key] = {**f, "also": []}
            continue
        cur["tools"] = sorted(set(cur["tools"]) | set(f["tools"]))
        if f["title"].lower() != cur["title"].lower() and f["title"] not in [a["title"] for a in cur["also"]]:
            cur["also"].append({"title": f["title"], "severity": f["severity"], "cwe": f["cwe"], "tool": f["tools"][0]})
        if not cur["cwe"]:
            cur["cwe"] = f["cwe"]
        if "[redacted]" in f["snippet"] or "REDACTED" in f["snippet"]:
            cur["snippet"] = f["snippet"]
    return list(merged.values())


def scan(cfg: dict, target: str, changed: str | None, history: bool, only: list[str] | None, min_sev: str | None) -> dict:
    root = Path(target).expanduser().resolve()
    if not root.exists():
        raise SecError(f"path not found: {root}")
    single = None
    if root.is_file():
        single, root = root.name, root.parent
    files = [single] if single else walk(root, cfg["ignore_paths"])
    scope = "file" if single else "full"
    if changed:
        if git(root, "rev-parse", "--git-dir") is None:
            raise SecError("--changed needs a git repository")
        diff = git(root, "diff", "--name-only", "--relative", changed)
        if diff is None:
            raise SecError(f"git could not diff against {changed!r}")
        untracked = git(root, "ls-files", "--others", "--exclude-standard") or ""
        wanted = {x.strip() for x in (diff + "\n" + untracked).splitlines() if x.strip()}
        files = [f for f in files if f in wanted]
        scope = f"changed since {changed}"
    ctx = {"history": history}
    results, status = [], {}
    for name, fn in SCANNERS.items():
        if not cfg["scanners"].get(name, True) or (only and name not in only):
            status[name] = {"status": "disabled"}
            continue
        if not files:
            status[name] = {"status": "skipped", "detail": "no files to scan"}
            continue
        try:
            found, st = fn(cfg, root, files, ctx)
            results += found
            status[name] = {**st, "findings": len(found)} if st["status"] == "ran" else st
        except SecError as e:
            status[name] = {"status": "error", "detail": str(e)}
    fileset = set(files)
    if changed or single:
        results = [f for f in results if f["file"] in fileset]
    floor = RANK[min_sev or cfg["min_severity"]]
    results = [f for f in merge(results) if RANK[f["severity"]] >= floor and not suppressed(f, cfg["suppress"])]
    results.sort(key=lambda f: (-RANK[f["severity"]], f["file"], f["line"] or 0))
    for i, f in enumerate(results, 1):
        f["id"] = f"F{i}"
        cred = f["cwe"] == 798 or any(a["cwe"] == 798 for a in f.get("also", []))
        f["snippet"], f["message"] = scrub(f["snippet"], cred), scrub(f["message"], cred)
        f["cwe_name"] = CWE_NAMES.get(f["cwe"]) if f["cwe"] else None
    counts = {s: sum(1 for f in results if f["severity"] == s) for s in reversed(SEVERITIES)}
    return {"tool": f"seccheck {VERSION}", "generated": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "target": str(root / single) if single else str(root), "scope": scope, "files_scanned": len(files),
            "counts": counts, "scanners": status, "findings": results,
            "note": "Automated findings include false positives. Review each one in context before changing code."}


def to_markdown(rep: dict) -> str:
    c = rep["counts"]
    total = sum(c.values())
    lines = [f"# Security report: {rep['target']}", "",
             f"*{rep['tool']}, {rep['generated']}. Scope: {rep['scope']}, {rep['files_scanned']} files.*", "",
             f"**{total} finding(s): " + ", ".join(f"{n} {s}" for s, n in c.items() if n) + "**" if total
             else "**No findings.**", "", "## Scanners", "", "| Scanner | Result |", "|---|---|"]
    for name, st in rep["scanners"].items():
        detail = st.get("detail") or st.get("install") or (f"{st['findings']} finding(s)" if "findings" in st else "")
        lines.append(f"| {name} | {st['status']}{': ' + detail if detail else ''} |")
    if rep["findings"]:
        lines += ["", "## Findings", "", "| ID | Severity | Issue | Location | CWE |", "|---|---|---|---|---|"]
        for f in rep["findings"]:
            loc = f"{f['file']}:{f['line']}" if f["line"] else f["file"]
            lines.append(f"| {f['id']} | {f['severity']} | {f['title']} | `{loc}` | {('CWE-' + str(f['cwe'])) if f['cwe'] else ''} |")
        for f in rep["findings"]:
            loc = f"{f['file']}:{f['line']}" if f["line"] else f["file"]
            lines += ["", f"### {f['id']} · {f['severity'].upper()} · {f['title']}", "",
                      f"- **Where:** `{loc}`", f"- **Found by:** {', '.join(f['tools'])} (`{f['rule']}`)"]
            if f.get("also"):
                lines.append("- **Same line, also flagged:** " + "; ".join(
                    f"{a['title']} ({a['severity']}, {a['tool']})" for a in f["also"]))
            if f["cwe"]:
                lines.append(f"- **CWE:** [CWE-{f['cwe']}](https://cwe.mitre.org/data/definitions/{f['cwe']}.html)"
                             + (f" {f['cwe_name']}" if f["cwe_name"] else ""))
            if f["message"]:
                lines.append(f"- **Details:** {f['message']}")
            lines.append(f"- **Fix:** {f['fix']}")
            if f["snippet"]:
                lines += ["", "```", f["snippet"].replace("```", "'''"), "```"]
    lines += ["", f"*{rep['note']}*", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ commands

def cmd_scan(cfg, args, *_):
    rep = scan(cfg, args.path, args.changed, args.history, args.only, args.min_severity)
    files = {}
    if not args.no_report:
        folder = Path(args.output_dir or cfg.get("output_dir") or ".").expanduser().resolve()
        folder.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^A-Za-z0-9]+", "-", Path(rep["target"]).name).strip("-").lower() or "project"
        stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M")
        fmts = args.format or cfg["formats"]
        if "md" in fmts:
            p = folder / f"security-report-{name}-{stamp}.md"
            p.write_text(to_markdown(rep), encoding="utf-8")
            files["markdown"] = str(p)
        if "json" in fmts:
            p = folder / f"security-report-{name}-{stamp}.json"
            p.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
            files["json"] = str(p)
    if args.print:
        print(to_markdown(rep))
    res = {"ok": True, "files": files, "target": rep["target"], "scope": rep["scope"],
           "files_scanned": rep["files_scanned"], "counts": rep["counts"],
           "scanners": {k: v["status"] + (f" ({v['detail']})" if v.get("detail") else "")
                        for k, v in rep["scanners"].items()},
           "findings": [{**{k: f[k] for k in ("id", "severity", "title", "file", "line", "cwe", "rule", "tools")}, "also": [a["title"] for a in f["also"]]}
                        for f in rep["findings"][:100]]}
    if len(rep["findings"]) > 100:
        res["more_findings"] = len(rep["findings"]) - 100
    if args.fail_on:
        res["threshold_exceeded"] = any(RANK[f["severity"]] >= RANK[args.fail_on] for f in rep["findings"])
    return res


def cmd_doctor(cfg, args, cfg_path, cfg_exists):
    tools = {"semgrep": ["semgrep", "--version"], "bandit": ["bandit", "--version"], "gitleaks": ["gitleaks", "version"],
             "pip_audit": ["pip-audit", "--version"], "npm_audit": ["npm", "--version"], "git": ["git", "--version"]}
    out = {"builtin": {"status": "ok", "rules": len(RULES)}}
    for name, cmd in tools.items():
        exe = find_tool(cmd[0])
        if not exe:
            out[name] = missing(name) if name in INSTALL else {"status": "not installed"}
            continue
        try:
            p = run([exe, *cmd[1:]], None, 60)
            ver = ((p.stdout or p.stderr).strip().splitlines() or ["?"])[0][:80]
            out[name] = {"status": "ok", "version": ver}
        except SecError as e:
            out[name] = {"status": "error", "detail": str(e)}
    return {"ok": True, "version": VERSION, "python": sys.version.split()[0], "config_file": str(cfg_path),
            "config_file_exists": cfg_exists, "scanners": out}


def cmd_rules(cfg, args, *_):
    return {"ok": True, "rules": [{"id": r.id, "severity": r.severity, "cwe": r.cwe, "title": r.title,
                                   "applies_to": list(r.langs)} for r in RULES]}


def cmd_config(cfg, args, cfg_path, cfg_exists):
    if args.action == "path":
        return {"ok": True, "config_file": str(cfg_path), "config_file_exists": cfg_exists}
    if args.action == "show":
        return {"ok": True, "config_file": str(cfg_path), "config_file_exists": cfg_exists, "config": cfg}
    if cfg_path.exists() and not args.force:
        return {"ok": True, "config_file": str(cfg_path), "created": False,
                "note": "config already exists; use --force to replace it with defaults"}
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "config_file": str(cfg_path), "created": True}


def build_parser():
    p = argparse.ArgumentParser(prog="seccheck", description="Security scan wrapper for the Kiro secure-coder power.")
    p.add_argument("--config", help=f"config file (default: ${ENV_CONFIG} or {USER_CONFIG})")
    p.add_argument("--version", action="version", version=f"seccheck {VERSION}")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("scan", help="scan a folder or file")
    s.add_argument("path", nargs="?", default=".")
    s.add_argument("--changed", nargs="?", const="HEAD", metavar="REF",
                   help="only files changed since REF (default HEAD) plus untracked files")
    s.add_argument("--history", action="store_true", help="gitleaks: scan the whole git history for secrets")
    s.add_argument("--only", nargs="+", choices=list(SCANNERS))
    s.add_argument("--min-severity", choices=SEVERITIES)
    s.add_argument("--fail-on", choices=SEVERITIES, help="exit 2 if any finding is at or above this severity")
    s.add_argument("--output-dir")
    s.add_argument("--format", nargs="+", choices=["md", "json"])
    s.add_argument("--no-report", action="store_true", help="don't write report files")
    s.add_argument("--print", action="store_true", help="also print the Markdown report")
    s.set_defaults(fn=cmd_scan)
    sub.add_parser("doctor", help="show which scanners are installed").set_defaults(fn=cmd_doctor)
    sub.add_parser("rules", help="list the built-in rules").set_defaults(fn=cmd_rules)
    c = sub.add_parser("config", help="show or create the config file")
    c.add_argument("action", choices=["show", "path", "init"])
    c.add_argument("--force", action="store_true")
    c.set_defaults(fn=cmd_config)
    return p


def main(argv=None) -> int:
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        cfg, path, exists = load_config(args.config)
        res = args.fn(cfg, args, path, exists)
    except SecError as e:
        res = {"ok": False, "error": str(e)}
    except KeyboardInterrupt:
        res = {"ok": False, "error": "interrupted"}
    print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    if not res.get("ok"):
        return 1
    return 2 if res.get("threshold_exceeded") else 0


if __name__ == "__main__":
    sys.exit(main())
