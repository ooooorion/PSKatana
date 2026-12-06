# PSKatana build script
# (C) 2026 PSKatana contributors - MIT licensed
#
# Configures and builds the game, the converted stage assets, and a bootable CD
# image with PSn00bSDK. The SDK and toolchain are expected in tools/psn00bsdk
# (see README).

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
	VERSION      1.0.0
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

# --- converted assets -------------------------------------------------------
#
# The stage is not authored in C. tools/pkat turns source geometry and art into
# .gmd/.col/.tim and packs them into one archive the game reads from the disc
# in a single CD read. --verify re-parses everything it wrote, which is the
# only check these converters get.

find_program(PSKatana_PYTHON NAMES python python3 python.exe)
if(NOT PSKatana_PYTHON)
	message(FATAL_ERROR "Python 3 is required to build the stage assets")
endif()

set(PSKatana_ASSET_DIR "${CMAKE_BINARY_DIR}/data")
set(PSKatana_ARCHIVE   "${PSKatana_ASSET_DIR}/pskatana.pka")

# The real stage comes from the user's own Dreamcast disc, extracted to .tmp/
# by tools/dcst (see docs/DISC_EXTRACTION.md). Those files are never committed,
# so a clone without them still builds: the pipeline then generates the
# procedural test level instead. Set PSKatana_STAGE to OFF to force that.
option(PSKatana_STAGE "Convert Emerald Coast when the extracted data is present" ON)

set(PSKatana_STAGE_MODULE "${CMAKE_CURRENT_SOURCE_DIR}/.tmp/STG01.PRS.raw")
set(PSKatana_STAGE_ARGS   )
# The act's land names textures from all three of the stage's PVMs: ocean,
# rock and structure pages live in BEACH02 and BEACH03 as well as BEACH01.
file(GLOB PSKatana_STAGE_PVMS "${CMAKE_CURRENT_SOURCE_DIR}/.tmp/BEACH0[0-9].PRS.raw")

# The set pieces are placed by the act's set files and drawn with the stage's
# object texlist, whose pages are OBJ_BEACH.PRS -- not any of the three PVMs
# the land uses. Without them the stage still converts, land only.
set(PSKatana_STAGE_PROPS_PVM "${CMAKE_CURRENT_SOURCE_DIR}/.tmp/OBJ_BEACH.PRS.raw")
# Act 1's set and only act 1's: SET0100S is act 0's, whose placements are in a
# different part of the stage entirely (its z spans -150..1916 against act 1's
# land at -2 897..-627, and none of its 788 objects stands on act 1's ground).
# Act 1's own set has 989 placements, 915 of which stand on the converted land.
set(PSKatana_STAGE_SETS "${CMAKE_CURRENT_SOURCE_DIR}/.tmp/SET0101S.BIN")

if(PSKatana_STAGE AND EXISTS "${PSKatana_STAGE_MODULE}" AND PSKatana_STAGE_PVMS)
	list(APPEND PSKatana_STAGE_ARGS --module "${PSKatana_STAGE_MODULE}")
	foreach(PVM IN LISTS PSKatana_STAGE_PVMS)
		list(APPEND PSKatana_STAGE_ARGS --pvm "${PVM}")
	endforeach()
	message(STATUS "Stage: Emerald Coast from ${PSKatana_STAGE_MODULE}")
	# The act's land is 16 361 triangles, of which the archive can hold a
	# fraction. 3 600 keeps the ground solid well past the start, which the thin
	# 2 400 slice did not: act 1 begins on its land's edge, so a player who slid
	# a step backwards fell out of the world.
	list(APPEND PSKatana_STAGE_ARGS --triangles 3400)
	# The archive is one buffer, so the land's subdivision and the act's set
	# pieces compete for the same 448 KiB. A bigger set-piece budget was measured
	# and dropped: at 1 600 triangles it places 19 objects, none of them in the
	# spawn frame (all 54 to 73 degrees off the camera's view axis) and 8 of them
	# across land the slice does not ship. The archive's last 16 KiB is better
	# spent on the split, which is what keeps the sand's tiling exact.
	message(STATUS "Textures: ${PSKatana_STAGE_PVMS}")
	if(EXISTS "${PSKatana_STAGE_PROPS_PVM}" AND PSKatana_STAGE_SETS)
		list(APPEND PSKatana_STAGE_ARGS
			--props-pvm "${PSKatana_STAGE_PROPS_PVM}")
		foreach(SET IN LISTS PSKatana_STAGE_SETS)
			list(APPEND PSKatana_STAGE_ARGS --set "${SET}")
		endforeach()
		# The waterfall is the one kind out of the 42 with no model whose object
		# was identified for certain: `m128_fall1` is its water, and two of its six
		# placements stand on ground this slice ships, 2 460 units out along the
		# cliff. `--props-far` has to reach them, and `--props-map` puts them ahead
		# of the nearer duplicates the budget would otherwise spend itself on.
		list(APPEND PSKatana_STAGE_ARGS --props 900 --props-far 2500
			--props-map "O TAKI=0x0CA8E15C")
		message(STATUS "Set pieces: ${PSKatana_STAGE_SETS}")
	else()
		message(STATUS "Set pieces: none (no OBJ_BEACH.PRS or SET0*S.BIN in .tmp/)")
	endif()

	# Where the act starts: the game's own start table (src/stage/stage.c's
	# sonic_starts, which stage_place_player reads), act 1's entry. It is not a
	# camera zone -- CAM0100S belongs to act 0 and sits in act 0's frame.
	message(STATUS "Act start: the game's start table, act 1")

	# The player's mesh. The Sonic The Fighters model in models/championshipsonic
	# gives the standing character (1 298 triangles) and its own spin ball (960),
	# which a roll draws; tools/pkat/character.py keeps the alternative face and
	# hand poses out and gives the flat-colour materials one shared palette page.
	# Its pages go into the stage's .ptx, so the frame is still one texture
	# upload.
	set(PSKatana_CHARACTER
		"${CMAKE_CURRENT_SOURCE_DIR}/models/championshipsonic/Sonic.obj")
	if(EXISTS "${PSKatana_CHARACTER}")
		list(APPEND PSKatana_STAGE_ARGS --character "${PSKatana_CHARACTER}")
		message(STATUS "Character: ${PSKatana_CHARACTER}")
	else()
		message(STATUS "Character: none (no models/championshipsonic/Sonic.obj)")
	endif()
else()
	message(STATUS "Stage: procedural test level (no extracted data in .tmp/)")
endif()

file(GLOB PSKatana_PIPELINE
	"${CMAKE_CURRENT_SOURCE_DIR}/tools/pkat/*.py"
)

add_custom_command(
	OUTPUT  "${PSKatana_ARCHIVE}"
	COMMAND "${CMAKE_COMMAND}" -E make_directory "${PSKatana_ASSET_DIR}"
	COMMAND "${PSKatana_PYTHON}" -m pkat.build --out "${PSKatana_ASSET_DIR}"
	        --verify ${PSKatana_STAGE_ARGS}
	WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/tools"
	DEPENDS ${PSKatana_PIPELINE}
	COMMENT "Converting stage assets"
	VERBATIM
)

add_custom_target(pskatana_assets ALL DEPENDS "${PSKatana_ARCHIVE}")

# --- disc -------------------------------------------------------------------

# A bootable disc: SYSTEM.CNF points the BIOS at the executable, and the asset
# archive rides along.
psn00bsdk_add_cd_image(
	pskatana_iso
	pskatana
	"${CMAKE_CURRENT_SOURCE_DIR}/iso.xml"
	DEPENDS pskatana pskatana_assets "${CMAKE_CURRENT_SOURCE_DIR}/system.cnf"
)
