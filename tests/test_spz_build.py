"""Regression guards for the pinned SPZ Docker link workaround."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_spz_build_uses_shared_zstd_in_all_managed_images():
    for rel in ('Dockerfile', 'generators/idol/Dockerfile', 'generators/unisharp/Dockerfile'):
        text = (ROOT / rel).read_text()
        assert 'COPY tools/cmake/zstd /opt/gs-cmake/zstd' in text
        line = next(line for line in text.splitlines() if line.startswith('RUN CMAKE_ARGS='))
        assert '-Dzstd_DIR=/opt/gs-cmake/zstd' in line
        assert '-DSPZ_BUILD_TOOLS=OFF' in line
        assert 'requirements-convert.txt' in line or '/tmp/spz.txt' in line
        assert 'libzstd-dev' in text and 'libzstd1' in text
        assert 'python -c "import spz"' in text


def test_spz_adapter_exposes_only_shared_target_and_maintains_pin():
    text = (ROOT / 'tools/cmake/zstd/zstdConfig.cmake').read_text()
    assert 'add_library(zstd::libzstd_shared SHARED IMPORTED)' in text
    assert 'add_library(zstd::libzstd_static' not in text
    assert 'set(CMAKE_FIND_LIBRARY_SUFFIXES ".so")' in text
    assert 'set(CMAKE_FIND_LIBRARY_SUFFIXES "${_gs_saved_suffixes}")' in text
    assert '467602e5fb483717f1b83a7cc3b63a11d1f1b6ab' in (ROOT / 'requirements-convert.txt').read_text()
