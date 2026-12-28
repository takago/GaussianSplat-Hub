# Docker/Linux adapter for the pinned SPZ build. Expose only the system shared
# library: upstream prefers zstd::libzstd_static when both targets exist, but
# distro archives may not have been compiled with -fPIC.
if(NOT TARGET zstd::libzstd_shared)
  find_path(GS_ZSTD_INCLUDE_DIR NAMES zstd.h)
  set(_gs_saved_suffixes "${CMAKE_FIND_LIBRARY_SUFFIXES}")
  set(CMAKE_FIND_LIBRARY_SUFFIXES ".so")
  find_library(GS_ZSTD_SHARED_LIBRARY NAMES zstd)
  set(CMAKE_FIND_LIBRARY_SUFFIXES "${_gs_saved_suffixes}")
  unset(_gs_saved_suffixes)
  if(NOT GS_ZSTD_INCLUDE_DIR OR NOT GS_ZSTD_SHARED_LIBRARY)
    message(FATAL_ERROR "System shared zstd development files required (libzstd-dev)")
  endif()
  add_library(zstd::libzstd_shared SHARED IMPORTED)
  set_target_properties(zstd::libzstd_shared PROPERTIES
    IMPORTED_LOCATION "${GS_ZSTD_SHARED_LIBRARY}"
    INTERFACE_INCLUDE_DIRECTORIES "${GS_ZSTD_INCLUDE_DIR}")
endif()
set(zstd_FOUND TRUE)
