#!/usr/bin/env bash
# Build one flavor, then verify the exported ref, bundle and binary agree.
# RELEASE_OUTPUT and RELEASE_WORK select owned artifact/scratch directories.
# Builds share build-dir: invoke flavors sequentially. This script never installs.
set -euo pipefail

# Native manifest inspection only: no compilation, export, or installation.
manifest_branch() {
  local branch
  branch="$(flatpak-builder --show-manifest "$1" | python3 -c '
import json, sys
from pathlib import Path
manifest = json.load(sys.stdin)
if manifest.get("id") != "io.github.specarchitect.speckitten":
    raise SystemExit("FATAL: unexpected manifest application ID")
branch = manifest.get("branch")
if not isinstance(branch, str) or not branch:
    raise SystemExit("FATAL: invalid manifest branch")
flavor, code = sys.argv[1], Path(sys.argv[2])
modules = [m for m in manifest.get("modules", []) if m.get("name") == "lumo-desktop"]
if len(modules) != 1:
    raise SystemExit("FATAL: expected one application module")
module = modules[0]
patches = [s.get("path") for s in module.get("sources", []) if s.get("type") == "patch"]
expected = ["disable-updater.patch", "single-instance-dbus.patch", "about-build.patch", "secret-portal.patch",
            "sdk-command-path.patch", "external-chrome.patch"]
if flavor == "extended":
    series = sorted(p.relative_to(code).as_posix() for p in (code / "extended").glob("*.patch"))
    selected = ["extended/" + name for name in (
        "0001-cargo-feature-extended.patch", "0002-ext-module.patch", "0003-ext-menu.patch",
        "0004-ext-bridges.patch", "0005-build-entries.patch", "0006-ext-permissions.patch",
        "0007-rust-integration.patch", "0008-ext-secondary-window.patch", "0009-ext-label-gates.patch",
        "0010-connector-refresh.patch")]
    if series != selected:
        raise SystemExit("FATAL: expected the explicit ten-patch extended series")
    expected += selected
expected += ["speckitten-identity.patch"]
if patches != expected:
    raise SystemExit("FATAL: manifest patch selection does not match flavor")
command = "cargo build --release --offline "
if flavor == "extended":
    command += "--features extended "
command += "--manifest-path src-tauri/Cargo.toml"
commands = module.get("build-commands", [])
if [c for c in commands if "cargo " in c] != [command]:
    raise SystemExit("FATAL: manifest feature selection does not match flavor")
if flavor == "vanilla" and any("extended" in c for c in commands):
    raise SystemExit("FATAL: extended command in vanilla manifest")
print(branch)
' "$3" "$4")" || return 1
  [ "$branch" = "$2" ] || { echo "FATAL: manifest branch '$branch' does not match requested flavor ref '$2'." >&2; return 1; }
  printf '%s\n' "$branch"
}

verify_updater_config() {
  python3 - "$1" <<'PY'
import json, sys
with open(sys.argv[1]) as stream:
    updater = json.load(stream)["plugins"]["updater"]
if updater.get("endpoints") != [] or not updater.get("pubkey"):
    raise SystemExit("FATAL: packaged updater must retain its public key and empty endpoints")
PY
}

verify_no_upstream_endpoint() {
  if grep -aFq 'https://lumo.protondownload.com/desktop/' "$1"; then
    echo 'FATAL: upstream update endpoint remains in the packaged binary' >&2
    return 1
  fi
}

verify_exported_binary() {
  local expected exported
  expected=$(sha256sum "$3" | cut -d' ' -f1)
  exported=$(ostree --repo="$1" cat "$2" /files/bin/lumo-desktop | sha256sum | cut -d' ' -f1) || return 1
  [ "$expected" = "$exported" ] || { echo 'FATAL: exported binary differs from the tested build' >&2; return 1; }
}

usage() {
  echo 'usage: release-build.sh [--vanilla|--extended] (default: extended; positional aliases supported)'
}

select_flavor() {
  [ "$#" -le 1 ] || { usage >&2; return 1; }
  SHOW_HELP=0
  case "${1---extended}" in
    --help) SHOW_HELP=1; return 0;;
    --vanilla|vanilla) FLAVOR=vanilla; EXPECTED_XFBR=main; MANIFEST=io.github.specarchitect.speckitten.vanilla.yml;;
    --extended|extended) FLAVOR=extended; EXPECTED_XFBR=extended; MANIFEST=io.github.specarchitect.speckitten.yml;;
    *) usage >&2; return 1;;
  esac
}

verify_checkout() {
  [ "$(git -C "$1" rev-parse --show-toplevel)" = "$1" ] || { echo 'FATAL: wrong codebase Git owner' >&2; return 1; }
  SOURCE_BRANCH=$(git -C "$1" branch --show-current)
  case "$SOURCE_BRANCH" in
    main) BUILD_SUFFIX=;;
    dev) BUILD_SUFFIX=-dev;;
    '')
      [ "${GITHUB_ACTIONS:-}" = true ] && [ "${GITHUB_REF_TYPE:-}" = tag ] &&
        [ "${GITHUB_REF:-}" = "refs/tags/${TAG:-}" ] && [ -n "${GITHUB_RUN_ID:-}" ] || {
          echo "FATAL: detached HEAD requires a verified hosted release tag; expected 'main' or 'dev'." >&2; return 1;
        }
      python3 "$1/scripts/release-publish.py" check || return 1
      SOURCE_BRANCH=main; BUILD_SUFFIX=;;
    *) echo "FATAL: codebase is on '$SOURCE_BRANCH', expected 'main' or 'dev'." >&2; return 1;;
  esac
}

if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then return 0; fi

FLAVOR=extended
select_flavor "$@"
if [ "$SHOW_HELP" = 1 ]; then usage; exit 0; fi

CODEBASE="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
ART="${RELEASE_OUTPUT:?Set RELEASE_OUTPUT to the owned artifact directory}"
WORK="${RELEASE_WORK:?Set RELEASE_WORK to the owned scratch directory}"
REPO="${RELEASE_REPO:-$ART/repo-$FLAVOR}"

METAINFO="build-dir/files/share/metainfo/io.github.specarchitect.speckitten.metainfo.xml"

# EXTENDED-only markers (feature code). VANILLA must FAIL if any of these are
# present — vanilla must exclude the entire extended patch series.
EXT_REQUIRED_MARKERS=(
  "lumo-ext-ui"
  "border-radius: 0 !important"
  "ghost-chat-toggle"
  "scrollbar-width: thin"
)
EXT_FORBIDDEN_IN_VANILLA=(
  "lumo-ext-ui"
  "border-radius: 0 !important"
)
COMMON_FORBIDDEN=(
  "overflow-x: auto !important"   # Forced composer scrollbar regression.
)

cd "$CODEBASE"
verify_checkout "$CODEBASE"
XFBR="$(manifest_branch "$MANIFEST" "$EXPECTED_XFBR" "$FLAVOR" "$CODEBASE")"
REF="app/io.github.specarchitect.speckitten/x86_64/$XFBR"
VERSION=$(python3 -c 'import xml.etree.ElementTree as E; print(E.parse("io.github.specarchitect.speckitten.metainfo.xml").find("releases/release").attrib["version"])')
PROJECT_VERSION=$(cat VERSION)
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$PROJECT_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo 'FATAL: invalid upstream/project version' >&2; exit 1; }
BUNDLE="$ART/specKitten-${VERSION}-${FLAVOR}-${PROJECT_VERSION}${BUILD_SUFFIX}.flatpak"
LOG="${RELEASE_LOG:-$ART/build-${FLAVOR}${BUILD_SUFFIX}.log}"
RECORD="${RELEASE_RECORD:-$ART/release-${FLAVOR}${BUILD_SUFFIX}.json}"
# Reject invalid inputs before creating logs/staging or replacing artifacts.
mkdir -p "$ART" "$WORK" "$(dirname "$LOG")" "$(dirname "$RECORD")"
VERIFY="$(mktemp -d "$WORK/release-verify-$FLAVOR.XXXXXX")"
trap 'rm -rf -- "$VERIFY"' EXIT

START=$(date -u +%s)
echo "[1/6] flatpak-builder starting ($FLAVOR, $(date -u '+%H:%M:%S UTC'))"
flatpak-builder --user --force-clean --keep-build-dirs --repo="$REPO" build-dir "$MANIFEST" \
  > "$LOG" 2>&1 \
  || { echo "FATAL: build failed — last 20 lines:"; tail -20 "$LOG"; exit 1; }

echo "[2/6] ref-advance gate (ref: $REF)"
REFDATE=$(ostree --repo="$REPO" log "$REF" 2>/dev/null | awk '/^Date:/{print $2, $3; exit}')
[ -n "$REFDATE" ] || { echo "FATAL: ref $REF does not exist"; exit 1; }
REFEPOCH=$(date -u -d "$REFDATE" +%s)
if [ "$REFEPOCH" -lt "$START" ]; then
  echo "FATAL: ref $REF did not advance (head $REFDATE predates build start)."
  echo "       Check where the build landed: ostree --repo=$REPO refs --list | grep io.github.specarchitect.speckitten"
  echo "       Do NOT hand-export — fix the cause (usually a manifest branch mismatch) and rebuild."
  exit 1
fi
COMMIT=$(ostree --repo="$REPO" rev-parse "$REF")
echo "      ref advanced to ${COMMIT:0:9} ($REFDATE)"

echo "[3/6] bundling"
[ "$(grep -oPm1 '(?<=<release version=")[^"]+' "$METAINFO")" = "$VERSION" ] || { echo 'FATAL: built upstream version mismatch' >&2; exit 1; }
rm -f "$BUNDLE"
flatpak build-bundle "$REPO" "$BUNDLE" io.github.specarchitect.speckitten "$XFBR"

# The release compile already checks Rust. Run upstream's no-emit TypeScript
# check against the very same reconstructed module and its offline node_modules.
MODULE=
for candidate in .flatpak-builder/build/lumo-desktop-*; do
  [ -f "$candidate/src-tauri/target/release/lumo-desktop" ] || continue
  if cmp -s "$candidate/src-tauri/target/release/lumo-desktop" build-dir/files/bin/lumo-desktop; then
    MODULE="$(realpath "$candidate")"
    break
  fi
done
[ -n "$MODULE" ] || { echo 'FATAL: no retained module matches the built binary'; exit 1; }
verify_updater_config "$MODULE/src-tauri/tauri.conf.json"
flatpak-builder --run build-dir "$MANIFEST" /usr/bin/env \
  PATH=/usr/lib/sdk/node24/bin:/usr/bin:/bin npm --prefix "$MODULE" run typecheck \
  >> "$LOG" 2>&1 || { tail -20 "$LOG"; exit 1; }

echo "[4/6] artifact-layer marker gates (binary from build-dir files/)"
BIN=$(find build-dir/files/bin -name lumo-desktop | head -1)
[ -f "$BIN" ] || { echo "FATAL: no lumo-desktop binary in build tree"; exit 1; }
verify_no_upstream_endpoint "$BIN"
verify_exported_binary "$REPO" "$COMMIT" "$BIN"
ostree --repo="$VERIFY/repo" init --mode=archive
flatpak build-import-bundle "$VERIFY/repo" "$BUNDLE"
[ "$(ostree --repo="$VERIFY/repo" rev-parse "$REF")" = "$COMMIT" ] || { echo 'FATAL: bundle commit differs from exported ref'; exit 1; }
verify_exported_binary "$VERIFY/repo" "$COMMIT" "$BIN"

MARKER_FAIL=0
if [ "$FLAVOR" = extended ]; then
  for m in "${EXT_REQUIRED_MARKERS[@]}"; do
    if ! grep -aq -- "$m" "$BIN"; then echo "FATAL: required marker MISSING: $m"; MARKER_FAIL=1; fi
  done
else
  for m in "${EXT_FORBIDDEN_IN_VANILLA[@]}"; do
    if grep -aq -- "$m" "$BIN"; then echo "FATAL: VANILLA PARITY VIOLATION — feature marker present: $m"; MARKER_FAIL=1; else echo "      parity OK: absent ($m)"; fi
  done
fi
for m in "${COMMON_FORBIDDEN[@]}"; do
  if grep -aq -- "$m" "$BIN"; then echo "FATAL: forbidden regression marker present: $m"; MARKER_FAIL=1; fi
done
[ "$MARKER_FAIL" = 0 ] || { echo "marker gates FAILED"; exit 1; }
echo "      markers OK"

echo '[5/6] bundle freshness and checksum (no installation)'
[ -s "$BUNDLE" ] && [ "$(stat -c %Y "$BUNDLE")" -ge "$START" ] || { echo 'FATAL: bundle is absent or stale' >&2; exit 1; }
(cd "$ART" && sha256sum "$(basename "$BUNDLE")" > "$(basename "$BUNDLE").sha256" && sha256sum -c "$(basename "$BUNDLE").sha256")
python3 - "$CODEBASE" "$FLAVOR" "$REF" "$COMMIT" "$BIN" "$BUNDLE" "$VERSION" "$MANIFEST" "$START" "$SOURCE_BRANCH" "$RECORD" <<'PY'
from pathlib import Path
import hashlib, json, os, subprocess, sys
root, flavor, ref, commit, binary, bundle, upstream, manifest, started, source_branch, record = sys.argv[1:]
root = Path(root)
suffix = '-dev' if source_branch == 'dev' else ''
digest = lambda path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
result = {"flavor": flavor, "source_branch": source_branch, "ref": ref, "commit": commit, "binary_sha256": digest(binary),
           "bundle": Path(bundle).name, "bundle_sha256": digest(bundle),
            "project_version": (root / "VERSION").read_text().strip(),
           "upstream_version": upstream, "manifest": manifest, "build_started": int(started),
            "checksum": Path(bundle + '.sha256').name,
           "fresh_bundle": True, "marker_gates": "passed",
          "typecheck": "passed", "updater_config": "empty endpoints, public key retained",
          "upstream_endpoint_absent": True, "build_export_bundle_binary_parity": True}
result.update(source_commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip(),
              source_tag=os.environ.get('TAG', ''), workflow_run_id=os.environ.get('GITHUB_RUN_ID', ''))
Path(record).write_text(json.dumps(result, indent=2) + "\n")
PY
echo "[6/6] DONE: $BUNDLE"
