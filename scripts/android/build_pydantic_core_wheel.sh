#!/usr/bin/env bash
# Build pydantic-core for Android, for the embedded APK (Infinity M18).
#
# Neither PyPI nor Chaquopy's package index has an Android wheel for
# pydantic-core, so it is compiled from the PyPI source release with the
# Android NDK and linked against Chaquopy's own Python 3.13. Both downloads
# are pinned by SHA-256. Nothing built here is committed.
#
#   ANDROID_NDK_HOME=/path/to/ndk scripts/android/build_pydantic_core_wheel.sh OUT_DIR [ABI]
#
# ABI is arm64-v8a (phones, the default) or x86_64 (emulators).
# Needs: cargo with the matching Rust Android target, curl, unzip, python3.
set -euo pipefail

out="${1:?usage: $0 OUT_DIR [arm64-v8a|x86_64]}"
abi="${2:-arm64-v8a}"
: "${ANDROID_NDK_HOME:?set ANDROID_NDK_HOME to the NDK directory}"
version="2.50.5"
sdist_sha="1e740886083ff95530d694e6a3f09ed914bcf92a496d16acd307c6c3484fc36d"
sdist_url="https://files.pythonhosted.org/packages/fb/63/0ceb815a7762576027ce388544c573d440574f95afb1302a2496b96db548/pydantic_core-${version}.tar.gz"
target="3.13.16-0"
case "$abi" in
  arm64-v8a)
    rust_target="aarch64-linux-android"
    target_sha="fae8cfd4d3910b6f978b22279fe820c0c6ba49d0ea20f7b106aa6130f1c8f355" ;;
  x86_64)
    rust_target="x86_64-linux-android"
    target_sha="77a6a3325aff0a171c36c11c8c3b2204a53783a3d42c29cff10a5ddecee5bfb6" ;;
  *) echo "unsupported ABI: $abi" >&2; exit 2 ;;
esac
tag="cp313-cp313-android_24_${abi//-/_}"
maven="${MAVEN_MIRROR:-https://repo.maven.apache.org/maven2}"
here="$(cd "$(dirname "$0")" && pwd)"

wheel="pydantic_core-${version}-0-${tag}.whl"
if [ -f "$out/$wheel" ]; then
  echo "already built: $out/$wheel"
  exit 0
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
fetch() { # url sha256 file
  curl -fsSL --retry 4 --retry-delay 5 -o "$3" "$1"
  echo "$2  $3" | sha256sum -c --quiet -
}
fetch "$sdist_url" "$sdist_sha" "$work/src.tar.gz"
fetch "$maven/com/chaquo/python/target/$target/target-$target-$abi.zip" "$target_sha" "$work/target.zip"
tar -xzf "$work/src.tar.gz" -C "$work"
unzip -q "$work/target.zip" "jniLibs/$abi/*" -d "$work/py"

src="$work/pydantic_core-$version"
cat > "$work/pyo3.cfg" <<CFG
implementation=CPython
version=3.13
shared=true
abi3=false
lib_name=python3.13
lib_dir=$work/py/jniLibs/$abi
pointer_width=64
build_flags=
suppress_build_script_link_lines=false
CFG

toolchain="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin"
export PYO3_CONFIG_FILE="$work/pyo3.cfg"
linker_var="CARGO_TARGET_$(echo "$rust_target" | tr 'a-z-' 'A-Z_')_LINKER"
export "$linker_var=$toolchain/${rust_target}24-clang"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$work/target}"
cargo build --release --lib --locked --target "$rust_target" --manifest-path "$src/Cargo.toml"

mkdir -p "$out"
python3 "$here/make_wheel.py" "$src" "$CARGO_TARGET_DIR/$rust_target/release/lib_pydantic_core.so" "$out" "$tag"
