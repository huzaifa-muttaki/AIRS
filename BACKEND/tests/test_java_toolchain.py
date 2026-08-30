"""
M3-C — Java toolchain / source-version detection and the advisory
`build.runtime_toolchain` check. Pure/hermetic: the parser runs on
fixture build files, the check reads a monkeypatched sandbox image tag.
"""

from datetime import datetime, timezone

import pytest

from app.analysis.deployment import java_version as jv
from app.analysis.deployment.checks import toolchain as toolchain_check
from app.analysis.deployment.contracts import PlannedCheck
from app.models.enums import CheckCategory, CheckStatus, ComponentRole
from app.models.project_component import ProjectComponent


# --------------------------------------------------------------- parser


def test_pom_release_property():
    ev = jv.parse_pom_java_version("<properties><maven.compiler.release>17</maven.compiler.release></properties>")
    assert ev.major == 17 and ev.raw == "17"


def test_pom_java_version_property_springboot_style():
    ev = jv.parse_pom_java_version("<properties><java.version>21</java.version></properties>")
    assert ev.major == 21


def test_pom_source_target_1_8():
    ev = jv.parse_pom_java_version(
        "<properties><maven.compiler.source>1.8</maven.compiler.source>"
        "<maven.compiler.target>1.8</maven.compiler.target></properties>"
    )
    assert ev.major == 8 and ev.raw == "1.8"


def test_pom_compiler_plugin_release():
    ev = jv.parse_pom_java_version(
        "<build><plugins><plugin><artifactId>maven-compiler-plugin</artifactId>"
        "<configuration><release>11</release></configuration></plugin></plugins></build>"
    )
    assert ev.major == 11


def test_pom_no_version_returns_none():
    assert jv.parse_pom_java_version("<project><groupId>x</groupId></project>") is None


def test_gradle_toolchain_language_version():
    ev = jv.parse_gradle_java_version("java { toolchain { languageVersion = JavaLanguageVersion.of(21) } }")
    assert ev.major == 21


def test_gradle_source_compatibility_javaversion_enum():
    ev = jv.parse_gradle_java_version("sourceCompatibility = JavaVersion.VERSION_17")
    assert ev.major == 17


def test_gradle_kotlin_dsl_jvmtoolchain():
    ev = jv.parse_gradle_java_version("kotlin { jvmToolchain(11) }")
    assert ev.major == 11


def test_gradle_no_version_returns_none():
    assert jv.parse_gradle_java_version("plugins { id 'java' }") is None


def test_sandbox_java_major_from_image_tag():
    assert jv.sandbox_java_major("maven:3.9-eclipse-temurin-21") == 21
    assert jv.sandbox_java_major("eclipse-temurin:17-jdk") == 17
    assert jv.sandbox_java_major("amazoncorretto:11") == 11
    assert jv.sandbox_java_major("some-weird-image:latest") is None


def test_parse_java_runtime_version():
    assert jv.parse_java_runtime_version('openjdk version "21.0.3" 2024-04-16') == 21
    assert jv.parse_java_runtime_version('openjdk version "1.8.0_402"') == 8


# --------------------------------------------------------------- check


def _plan(applicable=True):
    return PlannedCheck(
        check_id="build.runtime_toolchain",
        category=CheckCategory.BUILD,
        applicable=applicable,
        reason="test",
        blocking=False,
        advisory=True,
    )


def _component(**kw):
    d = dict(role=ComponentRole.BACKEND, root_path="", primary_language="Java", detected_languages=["Java"],
             framework="Spring Boot", project_type=None, entry_point=None, dependency_manifest="pom.xml",
             test_framework=None, build_system="maven", package_manager=None)
    d.update(kw)
    return ProjectComponent(**d)


def test_toolchain_not_applicable_for_non_java():
    r = toolchain_check.run(_plan(applicable=False), _component(primary_language="Python"), None)
    assert r.status == CheckStatus.NOT_APPLICABLE


def test_toolchain_compatible_is_advisory_pass(tmp_path, monkeypatch):
    (tmp_path / "pom.xml").write_text("<properties><java.version>17</java.version></properties>")
    monkeypatch.setattr(toolchain_check.settings, "deployment_validation_java_image", "maven:3.9-eclipse-temurin-21")
    r = toolchain_check.run(_plan(), _component(), tmp_path)
    assert r.status == CheckStatus.PASS
    assert r.advisory is True
    assert r.evidence["declaredMajor"] == 17 and r.evidence["sandboxMajor"] == 21


def test_toolchain_shortfall_is_fail_but_advisory(tmp_path, monkeypatch):
    (tmp_path / "pom.xml").write_text("<properties><maven.compiler.release>21</maven.compiler.release></properties>")
    monkeypatch.setattr(toolchain_check.settings, "deployment_validation_java_image", "maven:3.9-eclipse-temurin-17")
    r = toolchain_check.run(_plan(), _component(), tmp_path)
    assert r.status == CheckStatus.FAIL
    assert r.advisory is True  # never moves the verdict
    assert "Required Java version is unavailable" in r.summary
    assert "does not downgrade" in r.summary


def test_toolchain_unspecified_version_is_not_assessed_not_guessed(tmp_path, monkeypatch):
    (tmp_path / "pom.xml").write_text("<project><groupId>x</groupId><artifactId>a</artifactId></project>")
    monkeypatch.setattr(toolchain_check.settings, "deployment_validation_java_image", "maven:3.9-eclipse-temurin-21")
    r = toolchain_check.run(_plan(), _component(), tmp_path)
    assert r.status == CheckStatus.NOT_ASSESSED
    assert "not explicitly specified" in r.summary
    assert r.evidence["subStatus"] == "not_specified"


def test_toolchain_gradle_build_file(tmp_path, monkeypatch):
    (tmp_path / "build.gradle").write_text("java {\n toolchain {\n languageVersion = JavaLanguageVersion.of(21)\n }\n}\n")
    monkeypatch.setattr(toolchain_check.settings, "deployment_validation_java_image", "maven:3.9-eclipse-temurin-21")
    r = toolchain_check.run(_plan(), _component(build_system="gradle", dependency_manifest="build.gradle"), tmp_path)
    assert r.status == CheckStatus.PASS
    assert r.evidence["declaredMajor"] == 21
