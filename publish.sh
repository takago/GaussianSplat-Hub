#!/usr/bin/env bash
# Publish a reviewed source-only preview; never force-push or touch live data.
set -Eeuo pipefail
repo=takago/GaussianSplat-Hub
tag=v0.5.1-preview1
base=1b78bb0a86582ac170a1ffc5e805c55d34b7eac6
state=test-logs/release-$tag.state
python=${PYTHON:-python3}
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
mode=${1:-help}
case "$mode" in help|--help|-h) cat <<'HELP'
bash publish.sh --check-origin
bash publish.sh prepare [--allow-missing-spz]
bash publish.sh publish --maintenance-verified --accept-preview-limitations
prepare: local source/test checks; never pushes. Use --allow-missing-spz only
         for the source preview if the official encoder is not installed.
publish: acknowledge operator-reported Hub maintenance checks and remaining limitations;
         fast-forward main and create a new preview tag atomically, then a
         GitHub pre-release. See docs/RELEASE-CHECK.md for manual checks.
HELP
exit 0;; esac
shift
case "$mode" in
  --check-origin) [[ $# == 0 ]] || fail 'Unexpected arguments';;
  prepare) [[ $# == 0 || ($# == 1 && $1 == --allow-missing-spz) ]] || fail 'Unexpected arguments';;
  publish) [[ $# == 2 && $1 == --maintenance-verified && $2 == --accept-preview-limitations ]] || fail 'Confirm Hub maintenance checks and preview limitations';;
  *) fail 'Unknown mode';;
esac
[[ $(git rev-parse --show-toplevel 2>/dev/null) == "$(pwd -P)" ]] || fail 'Run from repository root'
check_origin(){
  "$python" - <<'PY'
import re, subprocess, sys
pattern=r'(?:(?:git@)?(?:github\.com|ssh\.github\.com):|(?:ssh|https|git)://(?:git@)?(?:github\.com|ssh\.github\.com)(?::\d+)?/)takago/GaussianSplat-Hub(?:\.git)?/?'
for args in [('remote','get-url','--all','origin'),('remote','get-url','--push','--all','origin')]:
    r=subprocess.run(['git',*args],capture_output=True,text=True)
    urls=r.stdout.splitlines()
    if r.returncode or len(urls)!=1 or not re.fullmatch(pattern,urls[0],re.I):
        sys.exit('Origin fetch/push identity mismatch; no push performed')
print('Origin fetch/push identity: PASS')
PY
}
check_remote(){
  check_origin
  local refs pushed
  refs=$(git ls-remote origin refs/heads/main "refs/tags/$tag")
  pushed=$(git ls-remote "$(git remote get-url --push origin)" refs/heads/main "refs/tags/$tag")
  [[ "$refs" == "$pushed" ]] || fail 'Fetch/push refs differ'
  remote_main=$(awk '$2=="refs/heads/main"{print $1}' <<< "$refs")
  [[ $remote_main =~ ^[0-9a-f]{40}$ ]] || fail 'Remote main missing'
  remote_tag=$(awk -v tag="refs/tags/$tag" '$2==tag{print $1}' <<< "$refs")
  echo "Remote main: $remote_main"
  [[ -z $remote_tag ]] || echo "Remote preview tag already exists: $remote_tag"
}
if [[ $mode == --check-origin ]]; then check_remote; exit 0; fi
check_tree(){
  [[ -z $(git status --porcelain) ]] || fail 'Commit/review source changes first'
  for x in rebase-apply rebase-merge MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD; do [[ ! -e $(git rev-parse --git-path "$x") ]] || fail 'Finish pending Git operation'; done
  "$python" tools/check-release.py tree
  "$python" tools/check-release.py version
  # Verify published baseline before mutating remote refs, not during offline preparation.
}
check_tree
head=$(git rev-parse HEAD)
if [[ $mode == prepare ]]; then
  mkdir -p test-logs; rm -f "$state" "$state.tmp"
  "$python" tools/check-release.py encoder "$@"
  (cd web-viewer && npm ci --ignore-scripts --no-audit --no-fund && npm test) | tee test-logs/release-web-tests.log
  "$python" web-viewer/install.py
  "$python" -m pytest -q tests web-viewer/tests/test_serve.py --junitxml=test-logs/release-tests.xml | tee test-logs/release-python-tests.log
  "$python" tools/check-release.py tests "$@"
  check_tree
  [[ $(git rev-parse HEAD) == "$head" ]] || fail 'HEAD changed during prepare'
  printf '%s\n' "$head" > "$state.tmp"; mv "$state.tmp" "$state"
  echo "Prepared locally; nothing pushed. Commit: $head"
  echo 'Complete docs/RELEASE-CHECK.md before publishing.'; exit 0
fi
[[ $tag != *-dev* ]] || fail 'Development build: publication disabled until a reviewed preview version is prepared'
[[ -f $state && $(cat "$state") == "$head" ]] || fail 'Run prepare for current HEAD first'
command -v gh >/dev/null || fail 'GitHub CLI required'
check_remote
[[ -z $remote_tag ]] || fail 'Preview tag exists; inspect remote manually, no overwrite'
[[ $(git rev-parse 'v0.5.0-preview1^{commit}') == "$base" ]] || fail 'Unexpected v0.5.0-preview1 tag'
git merge-base --is-ancestor "$base" "$head" || fail 'HEAD does not descend from published v0.5.0-preview1'
git fetch --no-tags origin main
[[ $(git rev-parse FETCH_HEAD) == "$remote_main" ]] || fail 'Remote changed during check; retry after review'
git merge-base --is-ancestor "$remote_main" "$head" || fail 'Remote main has changes not included in HEAD; reconcile manually'
[[ $(gh api "repos/$repo" --jq '[.full_name, (.id|tostring)] | join(" ")') == "$repo 1512792319" ]] || fail 'Repository identity mismatch'
if gh release view "$tag" --repo "$repo" >/dev/null 2>&1; then fail 'Release exists; no overwrite'; fi
if git show-ref --verify --quiet "refs/tags/$tag"; then fail 'Local tag exists; inspect before proceeding'; fi
check_tree
[[ $(git rev-parse HEAD) == "$head" ]] || fail 'HEAD changed'
git tag -a "$tag" "$head" -m "GaussianSplat-Hub $tag"
if ! git push --atomic origin "${head}:refs/heads/main" "refs/tags/$tag:refs/tags/$tag"; then fail 'Push failed or status unknown; inspect remote; local tag retained'; fi
if ! gh release create "$tag" --repo "$repo" --verify-tag --prerelease --title "GaussianSplat-Hub $tag" --notes-file RELEASE_NOTES.md; then fail 'Main/tag pushed; inspect release status and create manually if absent'; fi
printf 'Published preview: https://github.com/%s/releases/tag/%s\n' "$repo" "$tag"
