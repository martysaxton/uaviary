# AirSim's physics and PX4 link without Unreal. See main.cpp.
cmake_minimum_required(VERSION 3.18)
project(uaviary_headless CXX)

set(AIRSIM_ROOT "" CACHE PATH "Cosys-AirSim checkout")
if(NOT EXISTS "${AIRSIM_ROOT}/AirLib/include/common/Common.hpp")
    message(FATAL_ERROR "Set AIRSIM_ROOT to a Cosys-AirSim checkout")
endif()

# The same language level and defines as upstream's own programs: C++17 where they are built
# with CMake (cmake-modules/CommonSetup.cmake), C++20 in the Windows solution (HelloDrone.vcxproj).
if(MSVC)
    set(CMAKE_CXX_STANDARD 20)
else()
    set(CMAKE_CXX_STANDARD 17)
endif()
set(CMAKE_CXX_STANDARD_REQUIRED ON)
find_package(Threads REQUIRED)

# Where upstream's scripts leave the libraries: build.sh in one folder, build.cmd in three.
set(LIBRARIES "${AIRSIM_ROOT}/build_release/output/lib"
              "${AIRSIM_ROOT}/AirLib/lib/x64/Release"
              "${AIRSIM_ROOT}/AirLib/deps/MavLinkCom/lib/x64/Release"
              "${AIRSIM_ROOT}/AirLib/deps/rpclib/lib/x64/Release")
foreach(name AirLib MavLinkCom rpc)
    find_library(${name}_LIBRARY NAMES ${name} PATHS ${LIBRARIES} NO_DEFAULT_PATH REQUIRED)
endforeach()

add_executable(uaviary-headless main.cpp)
target_compile_definitions(uaviary-headless PRIVATE MSGPACK_PP_VARIADICS_MSVC=0 $<$<CXX_COMPILER_ID:Clang,AppleClang>:__CLANG__>)
target_include_directories(uaviary-headless PRIVATE
    "${AIRSIM_ROOT}/AirLib/include"
    "${AIRSIM_ROOT}/AirLib/deps/eigen3"
    "${AIRSIM_ROOT}/MavLinkCom/include"
    "${AIRSIM_ROOT}/external/rpclib/rpclib-2.3.1/include")
if(MSVC)
    target_compile_options(uaviary-headless PRIVATE /bigobj)    # AirLib's headers make more sections than the default allows
endif()
# AirLib needs MavLinkCom and rpclib, so they come after it.
target_link_libraries(uaviary-headless PRIVATE ${AirLib_LIBRARY} ${MavLinkCom_LIBRARY} ${rpc_LIBRARY} Threads::Threads)
