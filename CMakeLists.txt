# PSKatana build script
# (C) 2026 PSKatana contributors - MIT licensed
#
# Configures and builds the game plus a bootable CD image with PSn00bSDK.
# The SDK and toolchain are expected in tools/psn00bsdk (see README).

cmake_minimum_required(VERSION 3.21)

# Default to the SDK checked into tools/ so a fresh clone builds with no
# environment setup beyond ./build.sh. An explicit -DCMAKE_TOOLCHAIN_FILE still
# wins, which is what CI and other machines will use.
if(NOT DEFINED CMAKE_TOOLCHAIN_FILE)
	set(
		CMAKE_TOOLCHAIN_FILE
		"${CMAKE_CURRENT_SOURCE_DIR}/tools/psn00bsdk/lib/libpsn00b/cmake/sdk.cmake"
	)
endif()

project(
	PSKatana
	LANGUAGES    C CXX ASM
	VERSION      0.1.0
	DESCRIPTION  "Sonic Adventure ported to the PlayStation"
	HOMEPAGE_URL "https://github.com/ooooorion/PSKatana"
)

if(NOT CMAKE_BUILD_TYPE)
	set(CMAKE_BUILD_TYPE Release)
endif()

# SDK and tool binaries (elf2x, mkpsxiso) live next to the toolchain in the
# prebuilt package. build.sh puts this directory on PATH as well.
set(PSKatana_SDK_TOOLS "${CMAKE_CURRENT_SOURCE_DIR}/tools/psn00bsdk/bin")
list(APPEND CMAKE_PROGRAM_PATH "${PSKatana_SDK_TOOLS}")

file(GLOB_RECURSE PSKATANA_SOURCES
	"${CMAKE_CURRENT_SOURCE_DIR}/src/*.c"
)

psn00bsdk_add_executable(pskatana GPREL ${PSKATANA_SOURCES})

target_include_directories(pskatana PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")

target_compile_options(pskatana PRIVATE
	-Wall
	-Wno-unused-parameter
	-Wno-unused-variable
	-fno-strict-aliasing
)

# A bootable disc: SYSTEM.CNF points the BIOS at the executable.
psn00bsdk_add_cd_image(
	pskatana_iso
	pskatana
	"${CMAKE_CURRENT_SOURCE_DIR}/iso.xml"
	DEPENDS pskatana "${CMAKE_CURRENT_SOURCE_DIR}/system.cnf"
)
