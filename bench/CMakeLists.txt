cmake_minimum_required(VERSION 3.16)
project(handkit_bench CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

# UmeFrame reference checkout (read-only); built into OUR build tree through add_subdirectory with the
# Linux-only/driver bits off. FHT_ONNXRUNTIME_DIR and FHT_NCNN_DIR are passed on the command line.
set(UME_SRC "${CMAKE_CURRENT_SOURCE_DIR}/../.cache/umeframe" CACHE PATH "UmeFrame checkout (tools/setup_bench.sh)")
set(FHT_BUILD_STEAMVR_DRIVER OFF CACHE BOOL "" FORCE)
set(FHT_BUILD_TESTS OFF CACHE BOOL "" FORCE)
add_subdirectory(${UME_SRC} ume EXCLUDE_FROM_ALL)
if(NOT TARGET fht_models)
  message(FATAL_ERROR "UmeFrame's model backends are off: set -DFHT_ONNXRUNTIME_DIR (and -DFHT_NCNN_DIR)")
endif()

find_package(ZLIB REQUIRED)
# backend_factory.cpp is compiled by trackerd's target upstream, so we compile it here the same way (FHT_WITH_ORT).
add_executable(fht_replay fht_replay.cpp ${UME_SRC}/src/backends/backend_factory.cpp)
target_include_directories(fht_replay PRIVATE ${UME_SRC}/src ${UME_SRC}/include)
target_compile_definitions(fht_replay PRIVATE FHT_WITH_ORT)
target_link_libraries(fht_replay PRIVATE fht_models fht_daemon_core fht_core ZLIB::ZLIB pthread)
get_filename_component(ORT_LIB_DIR "${ORT_LIB}" DIRECTORY)
set_target_properties(fht_replay PROPERTIES BUILD_RPATH "${ORT_LIB_DIR}" INSTALL_RPATH "${ORT_LIB_DIR}")
