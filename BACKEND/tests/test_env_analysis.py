"""
M3-F — environment-variable evidence (.env.example vs. source references).
Hermetic, static. AIRS must never read a variable's value.
"""

from pathlib import Path

from app.analysis.deployment.env_analysis import analyze_environment
from app.analysis.deployment.checks import configuration as configuration_check
from app.analysis.deployment.contracts import PlannedCheck
from app.models.enums import CheckCategory, CheckStatus
from app.models.project_profile import ProjectProfile


def _w(tmp_path, name, content):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)


def test_documented_and_referenced(tmp_path):
    _w(tmp_path, ".env.example", "DATABASE_URL=postgres://localhost/dev\nSECRET_KEY=changeme\n")
    _w(tmp_path, "app.py", "import os\nDB = os.environ['DATABASE_URL']\nKEY = os.getenv('SECRET_KEY')\n")
    ev = analyze_environment(tmp_path)
    assert ev.documented == ["DATABASE_URL", "SECRET_KEY"]
    assert ev.referenced_undocumented == []
    assert ev.example_file == ".env.example"


def test_referenced_but_not_documented(tmp_path):
    _w(tmp_path, ".env.example", "DATABASE_URL=x\n")
    _w(tmp_path, "app.py", "import os\nos.environ['DATABASE_URL']\nos.environ.get('STRIPE_SECRET')\n")
    ev = analyze_environment(tmp_path)
    assert ev.documented == ["DATABASE_URL"]
    assert ev.referenced_undocumented == ["STRIPE_SECRET"]


def test_declared_but_not_referenced(tmp_path):
    _w(tmp_path, ".env.example", "UNUSED_FLAG=1\nDATABASE_URL=x\n")
    _w(tmp_path, "app.py", "import os\nos.environ['DATABASE_URL']\n")
    ev = analyze_environment(tmp_path)
    assert ev.declared_only == ["UNUSED_FLAG"]


def test_never_reads_values(tmp_path):
    _w(tmp_path, ".env.example", "SECRET_KEY=super-secret-value-1234\n")
    _w(tmp_path, "app.py", "import os\nos.getenv('SECRET_KEY')\n")
    ev = analyze_environment(tmp_path)
    # the value must not appear anywhere in the evidence
    blob = repr(ev)
    assert "super-secret-value-1234" not in blob
    assert ev.documented == ["SECRET_KEY"]


def test_js_and_java_reference_patterns(tmp_path):
    _w(tmp_path, ".env.example", "API_URL=x\nJAVA_OPT=y\n")
    _w(tmp_path, "web/src/api.ts", "const u = import.meta.env.API_URL\nconst v = process.env.API_URL\n")
    _w(tmp_path, "svc/App.java", 'String o = System.getenv("JAVA_OPT");\n')
    ev = analyze_environment(tmp_path)
    assert set(ev.documented) == {"API_URL", "JAVA_OPT"}


def test_framework_provided_names_not_flagged_as_undocumented(tmp_path):
    _w(tmp_path, "app.js", "const p = process.env.PORT\nconst e = process.env.NODE_ENV\n")
    ev = analyze_environment(tmp_path)
    assert ev.referenced_undocumented == []  # PORT / NODE_ENV are framework-provided


def test_no_env_example_and_no_refs_is_empty(tmp_path):
    _w(tmp_path, "app.py", "print('hello')\n")
    ev = analyze_environment(tmp_path)
    assert not ev.example_present
    assert ev.documented == [] and ev.referenced_undocumented == []


# --------------------------------------------------------------- check integration


def _profile(**kw):
    d = dict(
        project_id="p1", primary_language="Python", detected_languages=["Python"], framework=None,
        project_type=None, entry_point=None, dependency_manifest=None, test_framework=None,
        build_system=None, package_manager=None, docker_detected=False, deployment_config_detected=False,
        environment_variables_detected=False, detector_version="v1",
    )
    d.update(kw)
    return ProjectProfile(**d)


def _plan():
    return PlannedCheck(
        check_id="configuration.environment", category=CheckCategory.CONFIGURATION,
        applicable=True, reason="x", blocking=False, advisory=True,
    )


def test_check_surfaces_undocumented_refs_but_stays_advisory(tmp_path):
    _w(tmp_path, ".env.example", "DATABASE_URL=x\n")
    _w(tmp_path, "app.py", "import os\nos.environ['DATABASE_URL']\nos.getenv('SENTRY_DSN')\n")
    r = configuration_check.run(_plan(), _profile(), tmp_path)
    assert r.status == CheckStatus.NOT_ASSESSED
    assert r.advisory is True and r.blocking is False
    assert "SENTRY_DSN" in r.summary
    assert r.evidence["referencedNotDocumented"] == ["SENTRY_DSN"]
    assert "does not affect the deployment verdict" in r.summary


def test_check_not_applicable_when_no_env_surface_at_all(tmp_path):
    _w(tmp_path, "app.py", "print('hi')\n")
    r = configuration_check.run(_plan(), _profile(), tmp_path)
    assert r.status == CheckStatus.NOT_APPLICABLE


def test_check_legacy_two_arg_call_still_works():
    r = configuration_check.run(_plan(), _profile(environment_variables_detected=True))
    assert r.status == CheckStatus.NOT_ASSESSED
    assert r.evidence == {"configurationDocumented": True}
