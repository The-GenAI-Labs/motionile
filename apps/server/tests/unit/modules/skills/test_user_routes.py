from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from motionile.core.openapi import operation_id
from motionile.modules.auth import enforce_csrf
from motionile.modules.skills import skills_router

WRITE = True
EXPECTED = {
    ("GET", "/skills"): ("skills_list_skills", 200, False),
    ("POST", "/skills"): ("skills_create_skill", 201, WRITE),
    ("POST", "/skills/import"): ("skills_import_skill", 201, WRITE),
    ("POST", "/skills/validate"): ("skills_validate_skill_archive", 200, False),
    ("POST", "/skills/validate/draft"): ("skills_validate_skill_draft", 200, False),
    ("GET", "/skills/{skill_id}"): ("skills_get_skill", 200, False),
    ("PUT", "/skills/{skill_id}"): ("skills_update_skill", 202, WRITE),
    ("GET", "/skills/{skill_id}/versions"): ("skills_list_skill_versions", 200, False),
    ("GET", "/skills/{skill_id}/versions/{number}"): ("skills_get_skill_version", 200, False),
    ("POST", "/skills/{skill_id}/rollback"): ("skills_rollback_skill", 200, WRITE),
    ("POST", "/skills/{skill_id}/enable"): ("skills_enable_skill", 200, WRITE),
    ("POST", "/skills/{skill_id}/disable"): ("skills_disable_skill", 200, WRITE),
    ("DELETE", "/skills/{skill_id}"): ("skills_delete_skill", 204, WRITE),
    ("GET", "/skills/{skill_id}/export"): ("skills_export_skill", 200, False),
}


def dependency_calls(dependant: Dependant) -> list[object]:
    calls: list[object] = []
    for sub in dependant.dependencies:
        calls.append(sub.call)
        calls.extend(dependency_calls(sub))
    return calls


def routes() -> dict[tuple[str, str], APIRoute]:
    found: dict[tuple[str, str], APIRoute] = {}
    for route in skills_router.routes:
        assert isinstance(route, APIRoute)
        assert route.methods is not None
        for method in route.methods:
            found[(method, route.path)] = route
    return found


def test_the_user_routes_are_exactly_the_documented_set() -> None:
    assert set(routes()) == set(EXPECTED)
    assert skills_router.tags == ["skills"]
    assert skills_router.prefix == "/skills"


def test_every_route_declares_its_operation_status_summary_and_rate_limits() -> None:
    for key, route in routes().items():
        name, status_code, writes = EXPECTED[key]
        names = {getattr(call, "__name__", "") for call in dependency_calls(route.dependant)}
        assert operation_id(route) == name
        assert route.status_code == status_code
        assert route.summary
        assert enforce_csrf in dependency_calls(route.dependant)
        assert "rate_limit_api_default" in names
        assert ("rate_limit_skills_write" in names) is writes, key


def test_json_routes_declare_a_response_model_and_the_export_declares_a_zip() -> None:
    for key, route in routes().items():
        if key in (("DELETE", "/skills/{skill_id}"), ("GET", "/skills/{skill_id}/export")):
            assert route.response_model is None
        else:
            assert route.response_model is not None, key
    export = routes()[("GET", "/skills/{skill_id}/export")]
    assert "application/zip" in str(export.responses[200])
