"""
Milestone 2 — dependency detection, resolution and OSV vulnerability
scanning. Hermetic: OSV and the Java sandbox resolver are injected fakes,
the parsers run against real fixture files. A real unmocked OSV call is
done by the E2E harness, not here.
"""

from __future__ import annotations

from pathlib import Path

from contextlib import contextmanager

from app.analysis.dependencies import parsers
from app.analysis.dependencies.aggregator import DependencyAggregator
from app.analysis.dependencies.resolvers import resolve_java
from app.analysis.dependencies.base import (
    DependencyAnalysisOutcome,
    DependencyEcosystem,
    Vulnerability,
)
from app.analysis.dependencies.osv import OsvScanResult, _to_severity, _cvss_base_score
from app.models.enums import FindingCategory, Severity


# --------------------------------------------------------------- fakes


def _osv_clean(_packages):
    return OsvScanResult("ok", [], "clean")


def _osv_unavailable(_packages):
    return OsvScanResult("unavailable", [], "OSV.dev could not be reached (ConnectTimeout).")


def _osv_with(*vulns):
    def _f(packages):
        return OsvScanResult("ok", list(vulns), "match")

    return _f


def _vuln(pkg, sev="high", vid="GHSA-xxxx"):
    return Vulnerability(pkg, "1.0.0", DependencyEcosystem.PYPI, vid, ["CVE-2024-0001"], sev, "CVSS:3.1/…", "bad thing", "https://osv.dev/x")


class _Comp:
    def __init__(self, lang, root="", build_system=None, cid="c1", role=None):
        self.primary_language = lang
        self.root_path = root
        self.build_system = build_system
        self.id = cid
        self.role = role
        self.dependency_manifest = None


class _Profile:
    def __init__(self, *components):
        self.components = list(components)


def _w(tmp_path, name, content):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    return p


# --------------------------------------------------------------- 1-6 Python


def test_requirements_txt_only_exact_pins():
    pkgs, err = parsers.parse_requirements_txt(
        "requests==2.31.0\nflask>=2.0\n# c\n\nurllib3 == 2.0.7  # x\n-e ./local\ndjango[argon2]==5.0\n", "requirements.txt"
    )
    assert err is None
    assert {(p.name, p.version) for p in pkgs} == {("requests", "2.31.0"), ("urllib3", "2.0.7"), ("django", "5.0")}


def test_python_requirements_scan_with_vulnerable_dep(tmp_path):
    _w(tmp_path, "requirements.txt", "badpkg==1.0.0\ngoodpkg==2.0.0\n")
    agg = DependencyAggregator(osv=_osv_with(_vuln("badpkg", "critical", "GHSA-crit")))
    result = agg.scan(tmp_path, _Profile(_Comp("Python")))

    eco = result.ecosystems[0]
    assert eco.ecosystem is DependencyEcosystem.PYPI
    assert eco.outcome is DependencyAnalysisOutcome.ANALYZED
    assert eco.package_count == 2
    assert len(eco.vulnerabilities) == 1
    f = result.findings[0]
    assert f.category == FindingCategory.DEPENDENCY
    assert f.severity == Severity.CRITICAL
    assert f.rule_id == "GHSA-crit"
    assert f.file_path == "requirements.txt"


def test_pyproject_toml_dependency_analysis(tmp_path):
    _w(tmp_path, "pyproject.toml", '[project]\nname="x"\ndependencies = ["requests==2.31.0", "flask>=2"]\n')
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("Python")))
    eco = result.ecosystems[0]
    assert eco.outcome is DependencyAnalysisOutcome.ANALYZED
    assert eco.package_count == 1  # only the exact pin
    assert eco.lockfile_used is False


def test_poetry_lock_is_preferred_over_pyproject(tmp_path):
    _w(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\nrequests = "^2.31"\n')
    _w(tmp_path, "poetry.lock", '[[package]]\nname = "requests"\nversion = "2.31.0"\n\n[[package]]\nname = "idna"\nversion = "3.6"\n')
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("Python")))
    eco = result.ecosystems[0]
    assert eco.lockfile_used is True
    assert eco.source_file == "poetry.lock"
    assert eco.package_count == 2


def test_pipfile_lock_analysis(tmp_path):
    _w(tmp_path, "Pipfile.lock", '{"default": {"flask": {"version": "==3.0.0"}}, "develop": {"pytest": {"version": "==8.0.0"}}}')
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("Python")))
    assert result.ecosystems[0].package_count == 2
    assert result.ecosystems[0].lockfile_used is True


def test_python_scanner_unavailable_is_unavailable_never_pass(tmp_path):
    _w(tmp_path, "requirements.txt", "somepkg==1.0.0\n")
    result = DependencyAggregator(osv=_osv_unavailable).scan(tmp_path, _Profile(_Comp("Python")))
    eco = result.ecosystems[0]
    assert eco.outcome is DependencyAnalysisOutcome.UNAVAILABLE
    assert "could not be reached" in eco.detail
    assert result.findings == []


def test_malformed_python_lockfile_is_error(tmp_path):
    _w(tmp_path, "Pipfile.lock", "{ not json")
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("Python")))
    assert result.ecosystems[0].outcome is DependencyAnalysisOutcome.ERROR


def test_no_python_manifest_is_not_detected(tmp_path):
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("Python")))
    assert result.ecosystems[0].outcome is DependencyAnalysisOutcome.NOT_DETECTED


def test_bare_manifest_resolving_to_nothing_is_insufficient_evidence(tmp_path):
    # A non-lockfile manifest AIRS could not resolve to concrete pins is
    # INSUFFICIENT_EVIDENCE, never a silent pass.
    _w(tmp_path, "requirements.txt", "# nothing pinned\nflask>=2.0\n")
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("Python")))
    assert result.ecosystems[0].outcome is DependencyAnalysisOutcome.INSUFFICIENT_EVIDENCE


# --------------------------------------------------------------- 7-11 npm


def test_package_lock_json_v3_resolved_tree(tmp_path):
    _w(
        tmp_path,
        "package-lock.json",
        '{"lockfileVersion": 3, "packages": {"": {"name": "app"}, "node_modules/lodash": {"version": "4.17.19"}, '
        '"node_modules/left-pad": {"version": "1.3.0"}}}',
    )
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("JavaScript")))
    eco = result.ecosystems[0]
    assert eco.ecosystem is DependencyEcosystem.NPM
    assert eco.outcome is DependencyAnalysisOutcome.ANALYZED
    assert eco.lockfile_used is True
    assert eco.package_count == 2


def test_bare_package_json_with_only_ranges_is_insufficient_evidence(tmp_path):
    _w(tmp_path, "package.json", '{"name": "app", "dependencies": {"react": "^18.2.0", "lodash": "~4.17.0"}}')
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("JavaScript")))
    eco = result.ecosystems[0]
    assert eco.outcome is DependencyAnalysisOutcome.INSUFFICIENT_EVIDENCE
    assert "lockfile" in eco.detail


def test_npm_vulnerable_dep_produces_finding(tmp_path):
    _w(tmp_path, "package-lock.json", '{"lockfileVersion": 3, "packages": {"node_modules/lodash": {"version": "4.17.4"}}}')
    v = Vulnerability("lodash", "4.17.4", DependencyEcosystem.NPM, "GHSA-jf85", ["CVE-2019-10744"], "high", "HIGH", "Prototype Pollution", "https://github.com/advisories/GHSA-jf85")
    result = DependencyAggregator(osv=_osv_with(v)).scan(tmp_path, _Profile(_Comp("JavaScript")))
    f = result.findings[0]
    assert f.severity == Severity.HIGH
    assert f.rule_id == "GHSA-jf85"
    assert f.raw_severity == "HIGH"


def test_yarn_lock_classic_parsing():
    text = '# yarn lockfile v1\n\n\n"lodash@^4.17.0":\n  version "4.17.21"\n  resolved "…"\n\nleft-pad@1.3.0:\n  version "1.3.0"\n'
    pkgs, err = parsers.parse_yarn_lock(text, "yarn.lock")
    assert err is None
    assert {(p.name, p.version) for p in pkgs} == {("lodash", "4.17.21"), ("left-pad", "1.3.0")}


def test_pnpm_lock_v6_parsing():
    text = "lockfileVersion: '6.0'\n\npackages:\n\n  /lodash@4.17.21:\n    resolution: {integrity: sha}\n  /@babel/core@7.24.0(supports-color@8):\n    resolution: {integrity: sha}\n"
    pkgs, err = parsers.parse_pnpm_lock_yaml(text, "pnpm-lock.yaml")
    assert err is None
    got = {(p.name, p.version) for p in pkgs}
    assert ("lodash", "4.17.21") in got
    assert ("@babel/core", "7.24.0") in got


def test_malformed_package_lock_is_error(tmp_path):
    _w(tmp_path, "package-lock.json", "{oops")
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("JavaScript")))
    assert result.ecosystems[0].outcome is DependencyAnalysisOutcome.ERROR


# --------------------------------------------------------------- 12-15 TypeScript


def test_typescript_project_uses_npm_ecosystem(tmp_path):
    _w(tmp_path, "package-lock.json", '{"lockfileVersion": 3, "packages": {"node_modules/typescript": {"version": "5.4.5"}}}')
    _w(tmp_path, "tsconfig.json", "{}")
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("TypeScript")))
    assert result.ecosystems[0].ecosystem is DependencyEcosystem.NPM
    assert result.ecosystems[0].outcome is DependencyAnalysisOutcome.ANALYZED


def test_typescript_scanner_unavailable(tmp_path):
    _w(tmp_path, "package-lock.json", '{"lockfileVersion": 3, "packages": {"node_modules/x": {"version": "1.0.0"}}}')
    result = DependencyAggregator(osv=_osv_unavailable).scan(tmp_path, _Profile(_Comp("TypeScript")))
    assert result.ecosystems[0].outcome is DependencyAnalysisOutcome.UNAVAILABLE


# --------------------------------------------------------------- 16-20 Java


def _fake_java_resolver(pkgs, outcome=DependencyAnalysisOutcome.ANALYZED.value, detail="resolved"):
    def _f(component_path, build_tool):
        return pkgs, outcome, detail

    return _f


def test_maven_dependency_analysis(tmp_path):
    _w(tmp_path, "pom.xml", "<project><groupId>x</groupId><artifactId>a</artifactId><version>1</version></project>")
    from app.analysis.dependencies.base import Package

    resolved = [Package("org.springframework:spring-core", "6.1.6", DependencyEcosystem.MAVEN)]
    agg = DependencyAggregator(java_resolver=_fake_java_resolver(resolved), osv=_osv_clean)
    result = agg.scan(tmp_path, _Profile(_Comp("Java", build_system="maven")))
    eco = result.ecosystems[0]
    assert eco.ecosystem is DependencyEcosystem.MAVEN
    assert eco.outcome is DependencyAnalysisOutcome.ANALYZED
    assert eco.package_count == 1
    assert eco.lockfile_used is True  # a resolved graph


def test_gradle_dependency_analysis(tmp_path):
    _w(tmp_path, "build.gradle", "plugins { id 'java' }")
    _w(tmp_path, "gradlew", "#!/bin/sh")
    from app.analysis.dependencies.base import Package

    agg = DependencyAggregator(
        java_resolver=_fake_java_resolver([Package("com.google.guava:guava", "33.0.0-jre", DependencyEcosystem.MAVEN)]),
        osv=_osv_clean,
    )
    result = agg.scan(tmp_path, _Profile(_Comp("Java", build_system="gradle")))
    assert result.ecosystems[0].outcome is DependencyAnalysisOutcome.ANALYZED


def test_java_vulnerable_dependency_fixture(tmp_path):
    _w(tmp_path, "pom.xml", "<project><groupId>x</groupId><artifactId>a</artifactId><version>1</version></project>")
    from app.analysis.dependencies.base import Package

    v = Vulnerability("org.yaml:snakeyaml", "1.30", DependencyEcosystem.MAVEN, "GHSA-mjmj", ["CVE-2022-1471"], "critical", "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H 9.8", "RCE via SnakeYaml", "https://…")
    agg = DependencyAggregator(
        java_resolver=_fake_java_resolver([Package("org.yaml:snakeyaml", "1.30", DependencyEcosystem.MAVEN)]),
        osv=_osv_with(v),
    )
    result = agg.scan(tmp_path, _Profile(_Comp("Java", build_system="maven")))
    f = result.findings[0]
    assert f.severity == Severity.CRITICAL
    assert f.rule_id == "GHSA-mjmj"
    assert f.title.startswith("org.yaml:snakeyaml==1.30")


def test_java_resolver_unavailable(tmp_path):
    _w(tmp_path, "pom.xml", "<project/>")
    agg = DependencyAggregator(
        java_resolver=_fake_java_resolver([], DependencyAnalysisOutcome.UNAVAILABLE.value, "mvn could not resolve"),
        osv=_osv_clean,
    )
    result = agg.scan(tmp_path, _Profile(_Comp("Java", build_system="maven")))
    assert result.ecosystems[0].outcome is DependencyAnalysisOutcome.UNAVAILABLE
    assert result.findings == []


def test_pom_xml_direct_parser_resolves_properties():
    text = (
        "<project><properties><spring.version>6.1.6</spring.version></properties>"
        "<dependencies>"
        "<dependency><groupId>org.springframework</groupId><artifactId>spring-core</artifactId><version>${spring.version}</version></dependency>"
        "<dependency><groupId>junit</groupId><artifactId>junit</artifactId><version>4.13.2</version><scope>test</scope></dependency>"
        "</dependencies></project>"
    )
    pkgs, err = parsers.parse_pom_xml(text, "pom.xml")
    assert err is None
    assert {(p.name, p.version) for p in pkgs} == {("org.springframework:spring-core", "6.1.6")}  # junit excluded (test scope)


def test_malformed_pom_is_error():
    pkgs, err = parsers.parse_pom_xml("<project><dependencies>", "pom.xml")
    assert err is not None and pkgs == []


def test_build_gradle_direct_parser():
    text = "dependencies {\n  implementation 'com.google.guava:guava:33.0.0-jre'\n  testImplementation 'junit:junit:4.13.2'\n}\n"
    pkgs, err = parsers.parse_build_gradle(text, "build.gradle")
    assert {(p.name, p.version) for p in pkgs} == {("com.google.guava:guava", "33.0.0-jre")}  # test dep excluded


# --------------------------------------------------------------- 26-30 evidence / severity


def test_zero_findings_after_a_real_scan_is_analyzed_not_pass_state(tmp_path):
    _w(tmp_path, "requirements.txt", "flask==3.0.3\n")
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("Python")))
    eco = result.ecosystems[0]
    assert eco.outcome is DependencyAnalysisOutcome.ANALYZED  # scanner ran
    assert eco.vulnerabilities == []  # and found nothing — distinct from "did not run"


def test_unsupported_ecosystem_is_skipped_not_faked(tmp_path):
    _w(tmp_path, "go.mod", "module x\n")
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path, _Profile(_Comp("Go")))
    # Go isn't a supported ecosystem this milestone -> one honest NOT_DETECTED row, never a pass
    assert result.ecosystems[0].outcome is DependencyAnalysisOutcome.NOT_DETECTED


def test_multi_component_each_gets_its_own_ecosystem_result(tmp_path):
    _w(tmp_path, "frontend/package-lock.json", '{"lockfileVersion": 3, "packages": {"node_modules/react": {"version": "18.2.0"}}}')
    _w(tmp_path, "backend/requirements.txt", "flask==3.0.3\n")
    result = DependencyAggregator(osv=_osv_clean).scan(
        tmp_path,
        _Profile(_Comp("JavaScript", root="frontend", cid="fe"), _Comp("Python", root="backend", cid="be")),
    )
    by_eco = {e.ecosystem: e for e in result.ecosystems}
    assert by_eco[DependencyEcosystem.NPM].component_id == "fe"
    assert by_eco[DependencyEcosystem.PYPI].component_id == "be"
    assert all(e.outcome is DependencyAnalysisOutcome.ANALYZED for e in result.ecosystems)


def test_one_component_unavailable_does_not_erase_another(tmp_path):
    _w(tmp_path, "frontend/package-lock.json", '{"lockfileVersion": 3, "packages": {"node_modules/react": {"version": "18.2.0"}}}')
    _w(tmp_path, "backend/requirements.txt", "flask==3.0.3\n")

    calls = {"n": 0}

    def _flaky_osv(packages):
        calls["n"] += 1
        return OsvScanResult("unavailable", [], "flaky") if calls["n"] == 1 else OsvScanResult("ok", [], "ok")

    result = DependencyAggregator(osv=_flaky_osv).scan(
        tmp_path,
        _Profile(_Comp("JavaScript", root="frontend", cid="fe"), _Comp("Python", root="backend", cid="be")),
    )
    outcomes = {e.ecosystem: e.outcome for e in result.ecosystems}
    assert DependencyAnalysisOutcome.UNAVAILABLE in outcomes.values()
    assert DependencyAnalysisOutcome.ANALYZED in outcomes.values()


def test_severity_normalization_cvss_and_ghsa():
    assert _to_severity(9.8, "") == "critical"
    assert _to_severity(7.5, "") == "high"
    assert _to_severity(5.3, "") == "medium"
    assert _to_severity(2.1, "") == "low"
    assert _to_severity(None, "MODERATE") == "medium"
    assert _to_severity(None, "CRITICAL") == "critical"
    assert _to_severity(None, "") == "medium"  # unknown -> medium, never fabricated high


def test_cvss_vector_scores_into_the_right_bucket():
    score = _cvss_base_score("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H")
    assert score is not None and score >= 9.0  # AV:N/AC:L/… all-high -> ~9.8


# --------------------------------------------------------------- Java resolver (regex, hermetic)


class _FakeRun:
    def __init__(self, stdout="", exit_code=0, timed_out=False):
        self.stdout = stdout
        self.stderr = ""
        self.exit_code = exit_code
        self.timed_out = timed_out


class _FakeWs:
    def __init__(self, list_stdout, file_text):
        self._list_stdout = list_stdout
        self._file_text = file_text

    def run(self, cmd, timeout_seconds=None):
        if cmd[:1] == ["mvn"]:
            return _FakeRun(self._list_stdout, 0)
        if cmd[:1] == ["sh"]:  # the `cat /tmp/airs-deps.txt` read
            return _FakeRun(self._file_text, 0)
        if cmd[:1] == ["./gradlew"]:
            return _FakeRun(self._list_stdout, 0)
        return _FakeRun("", 0)


def _ws_factory(list_stdout="", file_text=""):
    @contextmanager
    def _f(component_path):
        yield _FakeWs(list_stdout, file_text)

    return _f


def test_resolve_java_maven_parses_modern_dependency_plugin_output(tmp_path):
    # maven-dependency-plugin >= 3.7 appends " -- module <name> [auto]".
    file_text = (
        "\nThe following files have been resolved:\n"
        "   org.yaml:snakeyaml:jar:1.30:compile -- module org.yaml.snakeyaml [auto]\n"
        "   com.google.guava:guava:jar:33.0.0-jre:compile -- module com.google.common [auto]\n"
        "   junit:junit:jar:4.13.2:test -- module junit\n\n"
    )
    packages, outcome, detail = resolve_java(tmp_path, "maven", workspace_factory=_ws_factory("BUILD SUCCESS", file_text))
    assert outcome == "analyzed"
    names = {p.name for p in packages}
    assert names == {"org.yaml:snakeyaml", "com.google.guava:guava"}  # test scope excluded


def test_resolve_java_gradle_parses_dependency_tree(tmp_path):
    (tmp_path / "gradlew").write_text("#!/bin/sh\n")
    tree = (
        "runtimeClasspath - Runtime classpath of source set 'main'.\n"
        "+--- org.springframework.boot:spring-boot-starter:3.2.5\n"
        "|    +--- org.springframework:spring-core:6.1.6\n"
        "\\--- com.google.guava:guava:32.0.0-jre -> 33.0.0-jre\n"
    )
    packages, outcome, detail = resolve_java(tmp_path, "gradle", workspace_factory=_ws_factory(tree))
    assert outcome == "analyzed"
    got = {(p.name, p.version) for p in packages}
    assert ("org.springframework:spring-core", "6.1.6") in got
    assert ("com.google.guava:guava", "33.0.0-jre") in got  # resolved version after ->


def test_resolve_java_gradle_without_wrapper_is_unavailable(tmp_path):
    packages, outcome, detail = resolve_java(tmp_path, "gradle", workspace_factory=_ws_factory("x"))
    assert outcome == "unavailable"
    assert "gradlew" in detail


def test_resolve_java_sandbox_failure_is_unavailable_never_pass(tmp_path):
    @contextmanager
    def _boom(component_path):
        raise RuntimeError("docker daemon unreachable")
        yield

    packages, outcome, detail = resolve_java(tmp_path, "maven", workspace_factory=_boom)
    assert outcome == "unavailable"
    assert packages == []


def test_no_profile_legacy_path_still_works(tmp_path):
    _w(tmp_path, "requirements.txt", "flask==3.0.3\n")
    result = DependencyAggregator(osv=_osv_clean).scan(tmp_path)  # no profile
    assert result.ecosystems[0].outcome is DependencyAnalysisOutcome.ANALYZED
