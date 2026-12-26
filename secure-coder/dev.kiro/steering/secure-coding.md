# Secure coding rules

Apply these rules whenever you write or change code, not only during reviews. When a rule shapes your code, say so in one line (for example, "used a parameterized query to prevent SQL injection").

## Input and output
- Treat everything from outside the process as untrusted: request data, headers, cookies, files, environment, CLI arguments, database rows written by users, and LLM output.
- Validate input at the boundary with an allow-list of type, length, format and range. Reject bad input instead of trying to clean it up.
- Encode output for where it goes: HTML-escape for pages, a template engine with autoescaping on, `textContent` rather than `innerHTML`. Sanitize with DOMPurify only when HTML is truly required.

## Injection
- SQL: always use parameters or ORM query builders. Never build queries with string formatting. Table or column names from users must come from a fixed allow-list.
- Commands: avoid the shell. Pass an argument list (`subprocess.run([...])`, `execFile`, `ProcessBuilder`) and never `shell=True`. Never put user input in a command string.
- Code: no `eval`, `exec`, `new Function`, or dynamic `require`/`import` of user-controlled names.
- Deserialization: no `pickle`, Java native serialization, `BinaryFormatter` or `unserialize` on untrusted data. Use JSON. Load YAML with `safe_load`.
- Paths: resolve the path and check it stays inside the allowed folder. Reject `..` and absolute paths from users.
- XML: disable external entities and DTDs.
- URLs fetched by the server (SSRF): allow-list the hosts, and block private and metadata addresses.

## Secrets
- Never hard-code passwords, API keys, tokens or private keys, even in examples or tests. Read them from environment variables or a secret manager. Commit a `.env.example` with placeholders, and keep `.env` in `.gitignore`.
- Never log secrets, tokens, full card numbers or passwords.
- If you find a committed secret, say that it must be rotated. Removing it from the code isn't enough.

## Authentication and sessions
- Hash passwords with argon2id, bcrypt or scrypt. Never use MD5, SHA-1 or unsalted SHA-256.
- Generate tokens, IDs and reset codes with a CSPRNG: `secrets` in Python, `crypto.randomBytes`/`randomUUID` in Node, `SecureRandom` in Java.
- Cookies: `HttpOnly`, `Secure`, `SameSite=Lax` or `Strict`. Don't store auth tokens in localStorage.
- JWT: verify the signature and pin the algorithm. Never accept `none`. Check expiry and audience.
- Check authorization on the server for every request, at the object level ("may this user see record 42?"), not only "is the user logged in".
- Add CSRF protection to cookie-authenticated state-changing requests. Add rate limiting on login and reset.

## Crypto and transport
- Keep TLS certificate verification on. Never use `verify=False`, `rejectUnauthorized: false` or `InsecureSkipVerify`.
- Use vetted libraries and modern algorithms: AES-GCM or ChaCha20-Poly1305, SHA-256 or better, Ed25519 or ECDSA P-256. Don't invent crypto.

## Errors, logging and config
- Show users generic error messages. Log the details on the server, without secrets or personal data.
- Turn off debug mode and stack traces in production, and read the setting from the environment.
- Use least privilege: run containers as a non-root user, give DB accounts only the rights they need, and bind to `127.0.0.1` unless the service must be public.
- Use a specific CORS allow-list, never `*` together with credentials.
- Set security headers on web apps: Content-Security-Policy, `X-Content-Type-Options: nosniff`, `frame-ancestors`/`X-Frame-Options`, Referrer-Policy.

## Dependencies
- Prefer well-maintained packages. Pin versions with a lockfile. Check new dependencies for known vulnerabilities (`seccheck.py scan --only pip_audit npm_audit`).
- Don't add a dependency for something the standard library already does safely.
