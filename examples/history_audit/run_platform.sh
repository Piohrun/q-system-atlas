#!/bin/sh
# Stage one named Git archive and run the same auditor without external network access.
# ATLAS is that archive, REPO the local Git corpus, PARSER the verified parser directory.
# CLI is the prebuilt tree-sitter executable compatible with both userlands.
set -eu
platform=$1
corpus=$2
shift 2
: "${ATLAS:?}" "${ATLAS_COMMIT:?}" "${REPO:?}" "${PARSER:?}" "${CLI:?}" "${SCRATCH:?}"
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
mkdir -p "$SCRATCH"
scratch=$(realpath "$SCRATCH")
workdir=$(mktemp -d "$scratch/$platform-$corpus.XXXXXXXX")
cli=$(realpath "$CLI")
parser=$(realpath "$PARSER")
source_dir=$(realpath "$ATLAS")
repo=$(realpath "$REPO")
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C TZ=UTC
case "$platform" in
fedora)
  mkdir "$workdir/bin" "$workdir/tmp"
  ln -s "$cli" "$workdir/bin/tree-sitter"
  QATLAS_PARSER_DIR="$parser" PATH="$workdir/bin:$PATH" TMPDIR="$workdir/tmp" \
    unshare -Urn python3 "$here/qualify_derived.py" run --atlas "$source_dir" \
    --atlas-commit "$ATLAS_COMMIT" --repo "$repo" --corpus "$corpus" "$@"
  ;;
el9)
  : "${PODMAN:=podman}" "${IMAGE:?pin local image ID}"
  mkdir "$workdir/bin" "$workdir/tmp"
  ln -s /usr/bin/python3.9 "$workdir/bin/python3"
  ln -s /usr/bin/git "$workdir/bin/git"
  ln -s /staged/cli "$workdir/bin/tree-sitter"
  "$PODMAN" run --rm --pull=never --network=none --read-only --cap-drop=all --security-opt label=disable \
    --userns=keep-id --user "$(id -u):$(id -g)" --pids-limit=256 --memory=1g --cpus=2 \
    -e PATH=/tools -e QATLAS_PARSER_DIR=/staged/parser -e TMPDIR=/scratch \
    -e PYTHONDONTWRITEBYTECODE -e LC_ALL -e TZ \
    -v "$workdir/bin:/tools:ro" -v "$cli:/staged/cli:ro" -v "$parser:/staged/parser:ro" \
    -v "$repo:/repo:ro" -v "$source_dir:/atlas:ro" -v "$here/qualify_derived.py:/driver.py:ro" \
    -v "$workdir/tmp:/scratch:rw" --entrypoint /usr/bin/python3.9 "$IMAGE" /driver.py run \
    --atlas /atlas --atlas-commit "$ATLAS_COMMIT" --repo /repo --corpus "$corpus" "$@"
  ;;
*) echo 'platform must be fedora or el9' >&2; exit 2;;
esac
