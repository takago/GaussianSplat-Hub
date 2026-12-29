import importlib.util
from pathlib import Path
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location('release_env', Path(__file__).resolve().parents[1]/'tools/release-env.py')
env = importlib.util.module_from_spec(spec)
spec.loader.exec_module(env)


def test_all_missing_host_tools_reported(monkeypatch):
    monkeypatch.setattr(env.shutil, 'which', lambda cmd: None)
    errors = env.host_problems()
    assert any('pkg-config' in e for e in errors)
    assert any('dotnet' in e for e in errors)
    assert any('node' in e for e in errors)
    assert any('openssl' in e for e in errors)
    assert any('C++ compiler' in e for e in errors)


def test_missing_development_packages_and_versions(monkeypatch):
    monkeypatch.setattr(env.shutil, 'which', lambda cmd: cmd)
    monkeypatch.setattr(env, 'run', lambda args: {'node': 'v18.0.0', 'dotnet': '9.0.1 [sdk]'}.get(args[0]))
    errors = env.host_problems()
    assert all(any(lib in e for e in errors) for lib in ('libcurl','libzstd','zlib'))
    assert any('Node.js >= 22' in e for e in errors)
    assert any('.NET 10 SDK' in e for e in errors)


def test_host_pass(monkeypatch):
    monkeypatch.setattr(env.shutil, 'which', lambda cmd: cmd)
    monkeypatch.setattr(env, 'run', lambda args: {'node':'v22.0.0','dotnet':'10.0.100 [sdk]'}.get(args[0], ''))
    assert env.host_problems() == []


def test_missing_python_dependencies_reported_together(monkeypatch):
    def fake(mod):
        if mod in ('spz', 'mcp'):
            raise ImportError(mod)
        return SimpleNamespace()
    monkeypatch.setattr(env.importlib, 'import_module', fake)
    monkeypatch.setattr(env, 'run', lambda args: None)
    from generators.idol import models
    def bad_pin():
        raise RuntimeError('pin mismatch')
    monkeypatch.setattr(models, 'check_spz_revision', bad_pin)
    errors = env.python_problems()
    assert all(any(x in e for e in errors) for x in ('spz','mcp','pip check','pin mismatch'))
