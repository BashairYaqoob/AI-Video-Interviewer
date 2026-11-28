"""Checks the Gemini setup before running the prep:

    python scripts/diagnostics/check_gemini_key.py

1. which key variables are set (and whether a stray one is shadowing .env)
2. that generativelanguage.googleapis.com is reachable from this network
3. that the key works with the configured text model (one tiny request)
"""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src import config  # noqa: E402  (loads .env with override=True)

HOST = "generativelanguage.googleapis.com"


def masked(value: str) -> str:
    return f"set ({value[:4]}...{value[-4:]}, {len(value)} chars)" if value else "not set"


print("1. Keys")
print(f"   GEMINI_API_KEY: {masked(os.getenv('GEMINI_API_KEY', ''))}")
print(f"   GOOGLE_API_KEY: {masked(os.getenv('GOOGLE_API_KEY', ''))}")
if os.getenv("GEMINI_API_KEY") and os.getenv("GOOGLE_API_KEY") and os.getenv("GEMINI_API_KEY") != os.getenv("GOOGLE_API_KEY"):
    print("   ! Two DIFFERENT keys are set. The project uses GEMINI_API_KEY; remove GOOGLE_API_KEY from .env")
    print("     and from Windows: [Environment]::SetEnvironmentVariable('GOOGLE_API_KEY', $null, 'User')")
env_file = config.ROOT_DIR / ".env"
if env_file.exists() and any(l.strip().startswith("GOOGLE_API_KEY") and l.split("=", 1)[-1].strip()
                             for l in env_file.read_text(encoding="utf-8").splitlines()):
    print("   ! GOOGLE_API_KEY is set inside .env: delete that line.")
if not config.GEMINI_API_KEY:
    sys.exit("   x No key. Put GEMINI_API_KEY=... in .env")

print(f"\n2. Network: {HOST}:443")
try:
    socket.create_connection((HOST, 443), timeout=10).close()
    print("   ok, reachable")
except OSError as exc:
    sys.exit(f"   x cannot connect ({exc}). Check internet / VPN / firewall / proxy.")

print(f"\n3. Request with model {config.GEMINI_TEXT_MODEL!r}")
from google import genai  # noqa: E402

client = genai.Client(api_key=config.GEMINI_API_KEY)  # keep a reference: a discarded Client closes its connection
try:
    reply = client.models.generate_content(
        model=config.GEMINI_TEXT_MODEL, contents="Reply with exactly: GEMINI CONNECTION WORKS")
    print(f"   ok: {reply.text.strip()}")
except Exception as exc:  # show the real reason, not a traceback
    print(f"   x {type(exc).__name__}: {exc}")
    print("   400/403 = bad key | 404 = model name not available (set GEMINI_TEXT_MODEL in .env) |")
    print("   429 = quota/rate limit (wait a minute) | 'Server disconnected' = network dropped the connection")
    sys.exit(1)
