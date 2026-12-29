#!/usr/bin/env bash
# Shell/curl example; use a trusted HTTPS origin or a private SSH tunnel.
set -euo pipefail
base=${GS_HUB_URL:-http://127.0.0.1:27750}
: "${GS_API_KEY:?Set GS_API_KEY privately}"
[[ "$base" =~ ^https?://[a-zA-Z0-9.:-]+/?$ ]] || { echo 'Invalid Hub origin' >&2; exit 2; }
base=${base%/}
# Read authentication header from stdin; not a process command-line argument.
request(){ printf 'Authorization: Bearer %s\n' "$GS_API_KEY" | curl -q --silent --show-error --fail --max-time 120 --noproxy '*' --header @- "$@"; }
uid(){ [[ "$1" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]]; }
kind(){ [[ "$1" == objects || "$1" == scenes ]]; }
case "${1:-}" in
  info|services|generators) request "$base/v1/$1";;
  list) kind "$2"; request -G --data-urlencode "q=${3:-}" --data-urlencode 'limit=20' "$base/v1/$2";;
  get) kind "$2"; uid "$3"; request "$base/v1/$2/$3";;
  refresh) uid "$2"; request -H 'Content-Type: application/json' -d '{}' "$base/v1/services/$2/test";;
  job) uid "$2"; request "$base/v1/jobs/$2";;
  text) uid "$2"; [[ "$5" == prompt || "$5" == text ]]; request --data-urlencode "service_id=$2" --data-urlencode "model=$3" --data-urlencode "name=$4" --data-urlencode "${5:-prompt}=$6" "$base/v1/jobs";;
  image) uid "$2"; [[ -f "$5" && "$5" != *";"* && "$5" != *","* ]]; request --form-string "service_id=$2" --form-string "model=$3" --form-string "name=$4" -F "image=@$5" "$base/v1/jobs";;
  download)
    # Requires jq. Compare identity and hash before promoting a file. JWS not checked here.
    kind "$2"; uid "$3"; dest=$4; tmp=$(mktemp -- "${dest}.part.XXXXXXXX"); trap 'rm -f -- "$tmp"' EXIT
    manifest=$(request "$base/v1/$2/$3")
    jq -e --arg id "$3" --arg kind "${2%s}" '.manifest.id == $id and .manifest.kind == $kind' <<< "$manifest" >/dev/null
    digest=$(jq -er '.manifest.files.content.sha256 | select(test("^[0-9a-f]{64}$"))' <<< "$manifest")
    size=$(jq -er '.manifest.files.content.bytes | select(type=="number" and .>0 and .<=268435456 and floor==.)' <<< "$manifest")
    request --max-filesize "$size" -o "$tmp" "$base/v1/$2/$3/content"
    [[ $(stat -c %s "$tmp") == "$size" && $(sha256sum "$tmp" | cut -d' ' -f1) == "$digest" ]]
    ln -T -- "$tmp" "$dest"  # refuse overwriting
    printf 'Verified SHA-256 and size (not JWS): %s\n' "$dest";;
  *) echo 'Usage: hub.sh info|services|generators|list KIND [QUERY]|get KIND ID|refresh ID|job ID|text SERVICE MODEL NAME prompt|text VALUE|image SERVICE MODEL NAME FILE|download KIND ID DEST' >&2; exit 2;;
esac
