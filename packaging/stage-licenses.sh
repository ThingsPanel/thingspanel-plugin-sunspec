#!/bin/sh
# Package original notice/license materials only. Called inside the Docker build
# stage after COPY . .; also testable with a local Go toolchain without an image.
set -eu
umask 022
[ "$#" -eq 3 ] || { echo "usage: $0 SOURCE_DIR GOROOT NEW_LICENSE_DIR" >&2; exit 2; }
src=$1
goroot=$2
out=$3
# Never merge over an existing directory or erase user data.
[ ! -e "$out" ] || { echo "license output already exists" >&2; exit 2; }
# Verify checked-in original source notices/models before producing package.
# The license scope JSON itself is not in this list (it records this script).
(cd "$src" && if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -c packaging/license-source.sha256
else
    shasum -a 256 -c packaging/license-source.sha256
fi)
mkdir -p "$out"
# Preserve legacy /licenses/<file> paths from signed 1.0.0.
cp -R "$src/licenses/." "$out/"
mkdir -p "$out/first-party" "$out/sunspec-models" "$out/go-toolchain"
cp "$src/LICENSE" "$src/LICENSE_SCOPE.md" "$src/LICENSE_SCOPE.json" "$src/PROVENANCE.md" "$src/packaging/license-source.sha256" "$out/first-party/"
# Preserve genuine first-party notices if present; the current repository has no root NOTICE.
for name in NOTICE NOTICE.md NOTICE.txt; do
    if [ -f "$src/$name" ]; then cp "$src/$name" "$out/first-party/"; fi
done
# Includes all original dependency texts and exact checksummed inventory.
cp -R "$src/third_party" "$out/third-party"
cp "$src/models/LICENSE" "$src/models/UPSTREAM.txt" "$src/models/SHA256SUMS" "$out/sunspec-models/"
# Original embedded model JSONs carry applicable point/schema attribution.
# Retain the byte-identical existing files as provenance alongside their license.
cp "$src/models"/model_*.json "$out/sunspec-models/"
for name in NOTICE NOTICE.md NOTICE.txt; do
    if [ -f "$src/models/$name" ]; then cp "$src/models/$name" "$out/sunspec-models/"; fi
done
# Copy the *actual builder Go release's* standard library license/patent text,
# not an assumed license from a different toolchain. No source code is copied.
cp "$goroot/LICENSE" "$goroot/PATENTS" "$out/go-toolchain/"
# Standard-library bundled dependencies (distinct from Go module graph).
if [ -d "$goroot/src/vendor" ]; then
    (cd "$goroot/src" && find vendor -type f \( -name LICENSE -o -name LICENSE.txt -o -name NOTICE -o -name NOTICE.md -o -name NOTICE.txt -o -name PATENTS -o -name COPYING \) | LC_ALL=C sort) |
    while IFS= read -r rel; do
        mkdir -p "$out/go-toolchain/$(dirname "$rel")"
        cp "$goroot/src/$rel" "$out/go-toolchain/$rel"
    done
fi
if [ -f "$goroot/src/crypto/internal/boring/LICENSE" ]; then
    mkdir -p "$out/go-toolchain/crypto/internal/boring"
    cp "$goroot/src/crypto/internal/boring/LICENSE" "$out/go-toolchain/crypto/internal/boring/"
fi
# Nonroot runtime UID 65534 has read/traverse permissions without needing writable files.
# Reject symlinks: no external path may be copied into the package.
if [ -n "$(find "$out" -type l -print)" ]; then echo "unexpected license symlink" >&2; exit 1; fi
find "$out" -type d -exec chmod 0755 {} +
find "$out" -type f -exec chmod 0644 {} +
