# v0.5.1-dev1 verification checklist

Baseline: published v0.5.0-preview1 (`1b78bb0a86582ac170a1ffc5e805c55d34b7eac6`). This is a development build, not a published release. The numeric repository ID remains 1512792319. Do not rename Docker projects/volumes or the GitHub repository again.

## Local verification

Use a separate clean committed checkout with Python 3.12/3.13, Node.js 22+ and pinned dependencies. Docker runtime requires no host venv/Node. From repository root:

```sh
python -m pip install -r requirements-dev.txt
PYTHON=python bash publish.sh prepare --allow-missing-spz
```

Omit the flag when the pinned official SPZ encoder is installed. Exactly the four previously allowed encoder tests may skip only if it is absent. Preparation verifies the source allowlist, version consistency, npm locked install and tests, Viewer build, and Python regression suite. It records the exact tested HEAD. No GitHub write or live Docker change occurs. `publish.sh publish` explicitly refuses a `-dev` version; a reviewed preview version and matching release metadata must be prepared after acceptance.

## Real-host acceptance before preview

- Baseline operator-reported Docker operation and all three engines must be rechecked after the change. Use [maintenance acceptance steps](MAINTENANCE.md#acceptance--実機合格条件) and [isolated restore](BACKUP-RESTORE.md#隔離復元試験docker-実機上で管理者が行う).
- Verify the real Docker Compose config-hash syntax and runtime ownership checks on the installed Compose version. Test successful individual updates, failure recovery, and interruption on a disposable environment before michael production maintenance.
- Confirm other containers' IDs and the catalogue project, port, volume, key and assets remain unchanged. Test GPU generation and GaussianArt LLM configuration where configured. Test signature verification and old/new Viewer compatibility.
- Capture test logs and actual versions, GPU dependencies and image identities; no secrets or production data in Git. Do not claim actual GPU, TLS, or restore tests on the basis of mocks.

After all acceptance gates, advance version metadata to a reviewed preview tag, update this checklist and the publisher's expected tag, repeat prepare, and review the publication command. The existing publisher checks origin identity, ancestry and exact tested HEAD, does not force push, and does not overwrite releases or tags. Never use it to publish an unreviewed development build.
