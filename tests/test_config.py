import pytest
from pydantic import ValidationError
from openapi_merger.config import (
    ServiceConfig, SourcesConfig, InfoConfig,
    load_service_config, load_sources_config,
)


def test_service_config_minimal():
    cfg = ServiceConfig.model_validate({
        "port": 8080,
        "spec_path": "/openapi.json",
        "info": {"title": "Test API", "version": "1.0.0"},
    })
    assert cfg.port == 8080
    assert cfg.auth is None
    assert cfg.spec_path == "/openapi.json"


def test_service_config_with_auth():
    cfg = ServiceConfig.model_validate({
        "port": 8080,
        "spec_path": "/openapi.json",
        "info": {"title": "T", "version": "1"},
        "auth": {"username": "admin", "password": "secret"},
    })
    assert cfg.auth.username == "admin"
    assert cfg.auth.password == "secret"


def test_source_requires_schema_prefix():
    with pytest.raises(ValidationError, match="schema_prefix"):
        SourcesConfig.model_validate({
            "sources": [{"name": "svc", "url": "http://example.com/openapi.json"}]
        })


def test_source_valid_minimal():
    cfg = SourcesConfig.model_validate({
        "sources": [{
            "name": "svc",
            "url": "http://example.com/openapi.json",
            "schema_prefix": "Svc",
        }]
    })
    assert cfg.sources[0].schema_prefix == "Svc"
    assert cfg.sources[0].auth is None
    assert cfg.sources[0].route_transforms == []


def test_source_with_transforms():
    cfg = SourcesConfig.model_validate({
        "sources": [{
            "name": "svc",
            "url": "http://svc/openapi.json",
            "schema_prefix": "Svc",
            "route_transforms": [{"from": "/api", "to": "/api/svc"}],
        }]
    })
    t = cfg.sources[0].route_transforms[0]
    assert t.from_path == "/api"
    assert t.to == "/api/svc"


def test_load_service_config_file_not_found():
    with pytest.raises(FileNotFoundError):
        load_service_config("/nonexistent/path.yaml")


def test_load_sources_config_valid(tmp_path):
    f = tmp_path / "sources.yaml"
    f.write_text("sources:\n  - name: s\n    url: http://x/openapi.json\n    schema_prefix: S\n")
    cfg = load_sources_config(str(f))
    assert cfg.sources[0].name == "s"


def test_load_sources_config_invalid_yaml(tmp_path):
    f = tmp_path / "sources.yaml"
    f.write_text(": : bad yaml {[")
    with pytest.raises(Exception):
        load_sources_config(str(f))


def test_source_discard_paths_defaults_empty():
    cfg = SourcesConfig.model_validate({
        "sources": [{
            "name": "svc",
            "url": "http://svc/openapi.json",
            "schema_prefix": "Svc",
        }]
    })
    assert cfg.sources[0].discard_paths == []


def test_source_with_discard_paths():
    cfg = SourcesConfig.model_validate({
        "sources": [{
            "name": "svc",
            "url": "http://svc/openapi.json",
            "schema_prefix": "Svc",
            "discard_paths": ["/internal", "/health"],
        }]
    })
    assert cfg.sources[0].discard_paths == ["/internal", "/health"]


def test_service_config_default_merger_defaults_to_inhouse():
    svc = ServiceConfig(info=InfoConfig(title="T", version="V"))
    assert svc.default_merger == "inhouse"


def test_service_config_default_merger_accepts_known_keys():
    for key in ("inhouse", "redocly", "speakeasy", "openapi-merge"):
        svc = ServiceConfig(info=InfoConfig(title="T", version="V"), default_merger=key)
        assert svc.default_merger == key


def test_service_config_default_merger_rejects_unknown():
    with pytest.raises(ValueError):
        ServiceConfig(info=InfoConfig(title="T", version="V"), default_merger="bogus")


def test_service_config_operation_id_prefix_defaults_to_on_conflict():
    cfg = ServiceConfig.model_validate({"info": {"title": "T", "version": "1"}})
    assert cfg.operation_id_prefix == "on_conflict"


def test_service_config_operation_id_prefix_rejects_unknown_value():
    with pytest.raises(ValidationError):
        ServiceConfig.model_validate({"info": {"title": "T", "version": "1"}, "operation_id_prefix": "sometimes"})
