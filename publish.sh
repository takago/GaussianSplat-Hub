#!/usr/bin/env bash
# Initial source release. No service/data mutation, no force push.
set -Eeuo pipefail
if [[ ${1:-help} != --check-origin ]]; then
  echo "v0.2.0-dev4: publisher is disabled until the next release checklist" >&2
  exit 1
fi
repo=takago/GaussianSplat-Server
tag=v0.1.0
state=test-logs/release-v0.1.0.state
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
mode=${1:-help}
case "$mode" in help|--help|-h) cat <<'HELP'
bash publish.sh --check-origin
bash publish.sh prepare
bash publish.sh publish --linux-verified --docker-unverified
prepare: native Linux tests, including pinned official encoder; no push.
publish: initial source release to an empty repository, after manual checks.
Docker is explicitly deferred; read docs/RELEASE-CHECK.md.
HELP
exit 0;; esac
shift
case "$mode" in
prepare|--check-origin) [[ $# == 0 ]] || fail 'Unexpected arguments';;
publish) [[ $# == 2 && $1 == --linux-verified && $2 == --docker-unverified ]] || fail 'Complete native checks and acknowledge Docker deferral';;
*) fail 'Unknown mode';;
esac
[[ $(git rev-parse --show-toplevel 2>/dev/null) == "$(pwd -P)" ]] || fail 'Run from repository root'
check_origin(){
python3 - <<'PY'
import re, subprocess, sys
pattern=r'(?:(?:git@)?(?:github\.com|ssh\.github\.com):|(?:ssh|https|git)://(?:git@)?(?:github\.com|ssh\.github\.com)(?::\d+)?/)takago/GaussianSplat-Server(?:\.git)?/?'
for args in [('remote','get-url','--all','origin'),('remote','get-url','--push','--all','origin')]:
    r=subprocess.run(['git',*args],capture_output=True,text=True)
    urls=r.stdout.splitlines()
    if r.returncode or len(urls)!=1 or not re.fullmatch(pattern,urls[0],re.I):
        sys.exit('Origin fetch/push identity mismatch; no push performed')
print('Origin fetch/push identity: PASS')
PY
}
if [[ $mode == --check-origin ]]; then
  check_origin
  git ls-remote origin >/dev/null
  git ls-remote "$(git remote get-url --push origin)" >/dev/null
  echo 'Origin connectivity: PASS'; exit 0
fi
check_tree(){
 [[ $(git branch --show-current) == main ]] || fail 'Use main branch'
 [[ -z $(git status --porcelain) ]] || fail 'Commit/review source changes first'
 for x in rebase-apply rebase-merge MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD; do [[ ! -e $(git rev-parse --git-path "$x") ]] || fail 'Finish pending Git operation'; done
 python3 - <<'PY'
import subprocess, sys
from pathlib import Path
# Exact initial release source allowlist; no environment, data or credentials.
expected=set('''.dockerignore
.env.example
.gitignore
Dockerfile
LICENSE
Makefile
README.ja.md
README.md
RELEASE_NOTES.md
THIRD-PARTY-NOTICES.md
compose.yaml
docs/API.md
docs/DEVELOPMENT.md
docs/RELEASE-CHECK.md
docs/SECURITY.md
publish.sh
requirements-convert.txt
requirements-dev.txt
requirements.txt
server/__init__.py
server/config.py
server/convert.py
server/formats.py
server/main.py
server/signing.py
server/web/index.html
tests/test_server.py
tools/init-env.sh
tools/verify-download.py'''.splitlines())
actual=set(subprocess.check_output(['git','ls-files','-z']).decode().rstrip('\0').split('\0'))
if actual!=expected:sys.exit('Unexpected or missing tracked files: '+repr(sorted(actual^expected)))
for name in actual:
    if Path(name).is_symlink():sys.exit('Unexpected symlink: '+name)
print('Source allowlist: PASS')
PY
}
check_tree
head=$(git rev-parse HEAD)
if [[ $mode == prepare ]]; then
  mkdir -p test-logs; rm -f "$state"
  python3 - <<'PY'
from importlib.metadata import distribution
import json
meta=json.loads(distribution('spz').read_text('direct_url.json') or '{}')
if meta.get('vcs_info',{}).get('commit_id')!='467602e5fb483717f1b83a7cc3b63a11d1f1b6ab':
    raise SystemExit('Install the pinned official SPZ via requirements-convert.txt first')
print('Official SPZ source revision: PASS')
PY
  python3 -m pytest -q --junitxml=test-logs/release-tests.xml
  python3 - <<'PY'
import xml.etree.ElementTree as E
r=E.parse('test-logs/release-tests.xml').getroot()
cases=list(r.iter('testcase'))
if len(cases)<22 or any(c.find(x) is not None for c in cases for x in ('skipped','failure','error')):raise SystemExit('Release requires all 22+ cases executed successfully')
print(f'Release tests: {len(cases)} passed, no skips')
PY
  check_tree
  [[ $(git rev-parse HEAD) == "$head" ]] || fail 'HEAD changed during prepare'
  printf '%s\n' "$head" > "$state.tmp"; mv "$state.tmp" "$state"
  echo "Prepared locally; nothing pushed. Commit: $head"
  echo 'Complete docs/RELEASE-CHECK.md before publishing.'; exit 0
fi
check_origin
[[ -f $state && $(cat "$state") == "$head" ]] || fail 'Run prepare for current HEAD first'
command -v gh >/dev/null || fail 'GitHub CLI required'
[[ $(gh api "repos/$repo" --jq .full_name) == "$repo" ]] || fail 'Repository identity mismatch'
if gh release view "$tag" --repo "$repo" >/dev/null 2>&1; then fail 'Release exists; no overwrite'; fi
if git show-ref --verify --quiet "refs/tags/$tag"; then fail 'Local tag exists; inspect before proceeding'; fi
refs=$(git ls-remote origin); [[ -z $refs ]] || fail 'Initial release requires empty remote; reconcile manually'
refs=$(git ls-remote "$(git remote get-url --push origin)"); [[ -z $refs ]] || fail 'Push endpoint is not empty'
check_tree
[[ $(git rev-parse HEAD) == "$head" ]] || fail 'HEAD changed'
git tag -a "$tag" "$head" -m "GaussianSplat-Server $tag"
if ! git push --atomic origin "${head}:refs/heads/main" "refs/tags/$tag:refs/tags/$tag"; then fail 'Push failed or status unknown; inspect remote, local tag retained'; fi
if ! gh release create "$tag" --repo "$repo" --verify-tag --title "$tag" --notes-file RELEASE_NOTES.md; then fail 'Main/tag pushed; inspect release status and create manually if absent'; fi
printf 'Published: https://github.com/%s/releases/tag/%s\n' "$repo" "$tag"
