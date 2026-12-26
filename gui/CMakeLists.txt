cmake_minimum_required(VERSION 3.21)
project(migaki-gui VERSION 2.5.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)
set(CMAKE_AUTORCC ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

find_package(Qt6 REQUIRED COMPONENTS Core Gui Network Qml Quick QuickControls2 DBus Svg Test)

file(GLOB migaki_sources CONFIGURE_DEPENDS src/*.cpp src/*.h)
list(REMOVE_ITEM migaki_sources ${CMAKE_SOURCE_DIR}/src/main.cpp)
add_library(migaki_core STATIC ${migaki_sources})
target_include_directories(migaki_core PUBLIC src)
target_link_libraries(migaki_core PUBLIC
  Qt6::Core Qt6::Gui Qt6::Network Qt6::Qml Qt6::Quick Qt6::QuickControls2 Qt6::DBus Qt6::Svg)
target_compile_options(migaki_core PUBLIC -Wall -Wextra)

add_executable(migaki-gui src/main.cpp src/resources.qrc)
target_link_libraries(migaki-gui PRIVATE migaki_core)

enable_testing()
add_executable(migaki_mem_target tests/mem_target.cpp)
add_executable(migaki_tests tests/migaki_tests.cpp src/resources.qrc)
add_dependencies(migaki_tests migaki_mem_target)
target_link_libraries(migaki_tests PRIVATE migaki_core Qt6::Test)
target_compile_definitions(migaki_tests PRIVATE MIGAKI_MEM_TARGET_PATH="$<TARGET_FILE:migaki_mem_target>")
add_test(NAME migaki_tests COMMAND migaki_tests)
set_tests_properties(migaki_tests PROPERTIES ENVIRONMENT QT_QPA_PLATFORM=offscreen)
