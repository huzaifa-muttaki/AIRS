"""
The language adapter registry (app/analysis/deployment/adapters.py) —
the Part 8 extension point. Confirms Python/Node/Java/static-HTML are
wired correctly and, critically, that an unsupported language returns
None rather than guessing a command — every caller treats that as
NOT_ASSESSED.
"""

from app.analysis.deployment.adapters import (
    JavaAdapter,
    NodeAdapter,
    PythonAdapter,
    StaticWebAdapter,
    get_adapter,
    supported_languages,
)
from app.models.enums import ComponentRole, ProjectType
from app.models.project_component import ProjectComponent


def _component(**overrides) -> ProjectComponent:
    defaults = dict(
        role=ComponentRole.UNKNOWN,
        root_path="",
        primary_language=None,
        detected_languages=[],
        framework=None,
        project_type=ProjectType.UNKNOWN,
        entry_point=None,
        dependency_manifest=None,
        test_framework=None,
        build_system=None,
        package_manager=None,
    )
    defaults.update(overrides)
    return ProjectComponent(**defaults)


def test_python_node_java_and_html_are_currently_supported():
    assert supported_languages() == ["HTML", "Java", "JavaScript", "Python", "TypeScript"]


def test_get_adapter_returns_python_adapter():
    assert isinstance(get_adapter("Python"), PythonAdapter)


def test_get_adapter_returns_node_adapter_for_js_and_ts():
    assert isinstance(get_adapter("JavaScript"), NodeAdapter)
    assert isinstance(get_adapter("TypeScript"), NodeAdapter)
    # Same instance behavior for both — one adapter genuinely serves both.
    assert get_adapter("JavaScript") is get_adapter("TypeScript")


def test_get_adapter_returns_java_adapter():
    assert isinstance(get_adapter("Java"), JavaAdapter)


def test_get_adapter_returns_static_web_adapter_for_html():
    assert isinstance(get_adapter("HTML"), StaticWebAdapter)


def test_get_adapter_returns_none_for_unsupported_languages():
    """This is the load-bearing assertion for Part 2's honesty rule —
    every check executor's "adapter is None -> NOT_ASSESSED" branch
    depends on this never silently returning a guessed adapter."""
    assert get_adapter("Go") is None
    assert get_adapter("Rust") is None
    assert get_adapter("Ruby") is None
    assert get_adapter(None) is None


def test_python_adapter_install_command_returns_none_for_unrecognized_manifest():
    adapter = PythonAdapter()
    assert adapter.install_command(_component(dependency_manifest="Pipfile")) is None


def test_python_adapter_test_command_returns_none_for_unrecognized_framework():
    adapter = PythonAdapter()
    assert adapter.test_command(_component(test_framework="nose"), None) is None


def test_python_adapter_typecheck_command_is_always_none():
    adapter = PythonAdapter()
    assert adapter.typecheck_command(_component(primary_language="Python"), None) is None


def test_node_adapter_install_command_returns_none_without_package_json():
    adapter = NodeAdapter()
    assert adapter.install_command(_component(dependency_manifest=None)) is None


def test_node_adapter_build_command_none_without_build_script(tmp_path):
    (tmp_path / "package.json").write_text('{"scripts": {"start": "node index.js"}}')
    adapter = NodeAdapter()
    assert adapter.build_commands(_component(), tmp_path) is None


def test_node_adapter_typecheck_command_none_for_javascript(tmp_path):
    (tmp_path / "tsconfig.json").write_text("{}")
    adapter = NodeAdapter()
    assert adapter.typecheck_command(_component(primary_language="JavaScript"), tmp_path) is None


def test_node_adapter_typecheck_command_none_without_tsconfig(tmp_path):
    adapter = NodeAdapter()
    assert adapter.typecheck_command(_component(primary_language="TypeScript"), tmp_path) is None


def test_node_adapter_typecheck_command_present_with_tsconfig(tmp_path):
    (tmp_path / "tsconfig.json").write_text("{}")
    adapter = NodeAdapter()
    command = adapter.typecheck_command(_component(primary_language="TypeScript"), tmp_path)
    assert command == ["npx", "--no-install", "tsc", "--noEmit"]


# ---------------------------------------------------------------- M3-B: TS Node start command


def test_node_start_command_prefers_start_script(tmp_path):
    (tmp_path / "package.json").write_text('{"scripts": {"start": "node dist/index.js"}}')
    adapter = NodeAdapter()
    cmd = adapter.start_command(_component(primary_language="TypeScript", package_manager="npm"), tmp_path)
    assert cmd == ["npm", "run", "start"]


def test_node_start_command_none_for_ts_entry_without_runner_or_script(tmp_path):
    """M3-B: never `node src/index.ts` — Node 20 can't run it. No start
    script, no tsx/ts-node → NOT_ASSESSED, not a fabricated FAIL."""
    (tmp_path / "package.json").write_text('{"dependencies": {"express": "^4"}}')
    adapter = NodeAdapter()
    c = _component(primary_language="TypeScript", entry_point="src/index.ts", package_manager="npm")
    assert adapter.start_command(c, tmp_path) is None


def test_node_start_command_allows_ts_entry_when_tsx_is_a_dependency(tmp_path):
    (tmp_path / "package.json").write_text('{"devDependencies": {"tsx": "^4"}}')
    adapter = NodeAdapter()
    c = _component(primary_language="TypeScript", entry_point="src/index.ts", package_manager="npm")
    assert adapter.start_command(c, tmp_path) == ["node", "src/index.ts"]


def test_node_start_command_allows_js_entry_normally(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    adapter = NodeAdapter()
    c = _component(primary_language="JavaScript", entry_point="server.js", package_manager="npm")
    assert adapter.start_command(c, tmp_path) == ["node", "server.js"]


def test_java_adapter_install_command_is_always_none():
    adapter = JavaAdapter()
    assert adapter.install_command(_component(build_system="maven")) is None
    assert adapter.install_command(_component(build_system="gradle")) is None


def test_java_adapter_prefers_project_wrapper_over_system_tool(tmp_path):
    (tmp_path / "mvnw").write_text("#!/bin/sh\n")
    adapter = JavaAdapter()
    commands = adapter.build_commands(_component(build_system="maven"), tmp_path)
    assert commands == [["./mvnw", "package", "-DskipTests", "-B"]]


def test_java_adapter_falls_back_to_system_tool_without_wrapper(tmp_path):
    adapter = JavaAdapter()
    commands = adapter.build_commands(_component(build_system="maven"), tmp_path)
    assert commands == [["mvn", "package", "-DskipTests", "-B"]]


def test_java_adapter_gradle_without_wrapper_returns_none_not_system_gradle(tmp_path):
    """The shared Java sandbox image is Maven-based and has no system
    `gradle` installed (confirmed directly against the image) — a
    Gradle project with no committed wrapper must get None from both
    build_commands and test_command, so the executor reports honest
    NOT_ASSESSED rather than a fabricated FAIL from a "command not
    found" that has nothing to do with the project's own build."""
    adapter = JavaAdapter()
    assert adapter.build_commands(_component(build_system="gradle"), tmp_path) is None
    assert adapter.test_command(_component(build_system="gradle"), tmp_path) is None


def test_java_adapter_gradle_with_wrapper_uses_it(tmp_path):
    (tmp_path / "gradlew").write_text("#!/bin/sh\n")
    adapter = JavaAdapter()
    build_commands = adapter.build_commands(_component(build_system="gradle"), tmp_path)
    assert build_commands == [["./gradlew", "build", "-x", "test", "--no-daemon"]]
    test_command = adapter.test_command(_component(build_system="gradle"), tmp_path)
    assert test_command == ["./gradlew", "test", "--no-daemon"]


def test_java_adapter_typecheck_command_is_always_none():
    adapter = JavaAdapter()
    assert adapter.typecheck_command(_component(primary_language="Java"), None) is None


def test_static_web_adapter_returns_none_for_every_method(tmp_path):
    adapter = StaticWebAdapter()
    component = _component(primary_language="HTML")
    assert adapter.install_command(component) is None
    assert adapter.build_commands(component, tmp_path) is None
    assert adapter.typecheck_command(component, tmp_path) is None
    assert adapter.test_command(component, tmp_path) is None
