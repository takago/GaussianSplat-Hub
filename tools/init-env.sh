#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -e .env ]]; then echo '.env already exists; not overwritten'; exit 0; fi
umask 077
(set -C; printf 'GS_API_KEY=%s\nGS_BIND=127.0.0.1\nGS_PORT=8000\nGS_SIGNING=auto\nGS_PUBLIC_READ=0\n' "$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')" > .env)
echo 'Created .env (private). Default listening address: 127.0.0.1.'
