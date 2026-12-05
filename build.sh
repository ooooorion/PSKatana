#!/bin/sh
# PSKatana build script.
#
# Requires: CMake 3.21+, Ninja, and PSn00bSDK 0.24 in tools/psn00bsdk.
# Produces build/pskatana.exe (PS-X EXE) and build/pskatana.bin + .cue (disc).
#
# Environment:
#   CMAKE_CMD   override the cmake driver (default: cmake)
#   BUILD_TYPE  Release or Debug (default: Release)
#   BUILD_DIR   where to build (default: build); use another directory when an
#               emulator has the disc image open and build/ cannot be cleaned

set -eu

cd "$(dirname "$0")"

SDK="$(pwd)/tools/psn00bsdk"
BUILD_DIR="${BUILD_DIR:-build}"

if [ ! -d "$SDK" ]; then
	echo "PSn00bSDK not found at $SDK" >&2
	echo "See README.md, section 'Building', step 1." >&2
	exit 1
fi

# The toolchain, elf2x and mkpsxiso all live in the SDK package's bin/.
PATH="$SDK/bin:$PATH"
export PATH

if ! command -v ninja >/dev/null 2>&1; then
	echo "ninja not found on PATH" >&2
	exit 1
fi

configure() {
	# shellcheck disable=SC2086
	$1 -S . -B "$BUILD_DIR" -G Ninja \
		-DCMAKE_BUILD_TYPE="${BUILD_TYPE:-Release}" \
		-DCMAKE_TOOLCHAIN_FILE="$SDK/lib/libpsn00b/cmake/sdk.cmake" \
		-DPSN00BSDK_TC="$SDK"
}

CMAKE_CMD="${CMAKE_CMD:-cmake}"

# An MSYS2-hosted cmake translates paths through its own root and cannot see
# this tree, so prefer the Python package's native build when that is what is
# on PATH. (On a normal Windows or Linux box `cmake` is native and is used.)
case "$(command -v cmake 2>/dev/null)" in
	/usr/bin/*|/opt/*)
		if python -c "import cmake" >/dev/null 2>&1; then
			CMAKE_CMD="python -m cmake"
		fi
		;;
esac

if ! configure "$CMAKE_CMD"; then
	# An MSYS2-hosted cmake translates paths through its own root and cannot
	# see this tree. If the Python cmake package is installed it is a native
	# build and works; fall back to it rather than failing outright.
	if python -c "import cmake" >/dev/null 2>&1; then
		echo "retrying with python -m cmake" >&2
		rm -rf "$BUILD_DIR"
		CMAKE_CMD="python -m cmake"
		configure "$CMAKE_CMD"
	else
		exit 1
	fi
fi

# shellcheck disable=SC2086
$CMAKE_CMD --build "$BUILD_DIR"

echo
echo "Built:"
echo "  $BUILD_DIR/pskatana.exe   (PS-X EXE, boot directly)"
echo "  $BUILD_DIR/pskatana.bin   + $BUILD_DIR/pskatana.cue (disc image)"
