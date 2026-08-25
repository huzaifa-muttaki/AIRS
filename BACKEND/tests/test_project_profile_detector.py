"""
Deterministic fixtures for the Project Understanding detector
(app/analysis/profile/detector.py) — one per required project shape,
plus targeted edge cases from the testing checklist: missing manifests
stay null, Docker is only "relevant" when actually present, tests are
only reported when actually found, and unknown projects stay unknown
rather than being guessed into a category.
"""

from app.analysis.profile.detector import ProjectProfileDetector
from app.models.enums import DetectionConfidence, ProjectType


def _write(tmp_path, name: str, content: str = ""):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def test_python_cli_project(tmp_path):
    _write(tmp_path, "requirements.txt", "click==8.1.7\n")
    _write(
        tmp_path,
        "app.py",
        "import argparse\n\n"
        "def main():\n"
        "    parser = argparse.ArgumentParser()\n"
        "    parser.parse_args()\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n",
    )

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "Python"
    assert result.framework is None
    assert result.project_type == ProjectType.CLI_APPLICATION
    assert result.entry_point == "app.py"
    assert result.dependency_manifest == "requirements.txt"
    assert result.docker_detected is False
    assert result.test_framework is None  # no test files in this fixture


def test_python_fastapi_project(tmp_path):
    _write(tmp_path, "requirements.txt", "fastapi==0.111.0\nuvicorn==0.30.0\npytest==8.3.4\n")
    _write(tmp_path, "app/main.py", "from fastapi import FastAPI\n\napp = FastAPI()\n")
    _write(tmp_path, "tests/test_main.py", "import pytest\n\n\ndef test_root():\n    assert True\n")
    _write(tmp_path, "Dockerfile", "FROM python:3.12-slim\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "Python"
    assert result.framework == "FastAPI"
    assert result.project_type == ProjectType.WEB_API
    assert result.entry_point == "app/main.py"
    assert result.dependency_manifest == "requirements.txt"
    assert result.test_framework == "pytest"
    assert result.docker_detected is True
    assert result.detection_confidence == DetectionConfidence.HIGH
    # Evidence-based: framework evidence must cite a real match, not just assert the value.
    framework_evidence = next(e for e in result.evidence if e.property == "framework")
    assert any("fastapi" in item.lower() for item in framework_evidence.evidence)


def test_react_vite_project(tmp_path):
    _write(
        tmp_path,
        "package.json",
        '{"name": "app", "dependencies": {"react": "^18.0.0"}, '
        '"devDependencies": {"vite": "^5.0.0", "vitest": "^2.0.0"}}\n',
    )
    _write(tmp_path, "package-lock.json", "{}\n")
    _write(tmp_path, "vite.config.ts", "export default {}\n")
    _write(tmp_path, "src/main.tsx", "import React from 'react'\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "TypeScript"
    assert result.framework == "React"
    assert result.project_type == ProjectType.WEB_APPLICATION
    assert result.package_manager == "npm"
    assert result.build_system == "vite"
    assert result.test_framework == "vitest"
    assert result.dependency_manifest == "package.json"


def test_node_express_project(tmp_path):
    _write(tmp_path, "package.json", '{"name": "api", "main": "index.js", "dependencies": {"express": "^4.19.0"}}\n')
    _write(tmp_path, "yarn.lock", "")
    _write(tmp_path, "index.js", "const express = require('express')\nconst app = express()\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "JavaScript"
    assert result.framework == "Express"
    assert result.project_type == ProjectType.WEB_API
    assert result.entry_point == "index.js"
    assert result.package_manager == "yarn"


def test_react_vite_javascript_entry_point_main_jsx(tmp_path):
    """Regression: Vite's default JavaScript (non-TypeScript) React
    template names its entry file src/main.jsx — the detector must
    recognize that the same way it already recognizes main.ts/main.tsx
    for TypeScript projects, not just the index.* variants."""
    _write(
        tmp_path,
        "package.json",
        '{"name": "app", "dependencies": {"react": "^18.0.0"}, "devDependencies": {"vite": "^5.0.0"}}\n',
    )
    _write(tmp_path, "src/main.jsx", "import React from 'react'\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "JavaScript"
    assert result.entry_point == "src/main.jsx"


def test_dockerized_application_project(tmp_path):
    _write(tmp_path, "requirements.txt", "flask==3.0.0\n")
    _write(tmp_path, "app.py", "from flask import Flask\napp = Flask(__name__)\n")
    _write(tmp_path, "Dockerfile", "FROM python:3.12-slim\n")
    _write(tmp_path, "docker-compose.yml", "services: {}\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.docker_detected is True
    assert result.deployment_config_detected is True
    # A real framework is present here, so project_type reflects that,
    # not a bare "containerized_service" fallback — Docker doesn't
    # override a stronger, more specific signal.
    assert result.project_type == ProjectType.WEB_API
    assert result.framework == "Flask"


def test_unknown_minimal_project(tmp_path):
    _write(tmp_path, "README.md", "# Just a readme\n")
    _write(tmp_path, "notes.txt", "some notes\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language is None
    assert result.detected_languages == []
    assert result.framework is None
    assert result.project_type == ProjectType.UNKNOWN
    assert result.entry_point is None
    assert result.dependency_manifest is None
    assert result.docker_detected is False
    assert result.deployment_config_detected is False
    assert result.test_framework is None
    assert result.detection_confidence == DetectionConfidence.LOW


def test_missing_manifest_returns_null_not_a_guess(tmp_path):
    # Python files but no requirements.txt/pyproject.toml/Pipfile at all.
    _write(tmp_path, "app.py", "print('hello')\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "Python"
    assert result.dependency_manifest is None


def test_docker_only_reported_when_a_dockerfile_actually_exists(tmp_path):
    _write(tmp_path, "app.py", "print('hello')\n")
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.docker_detected is False

    _write(tmp_path, "Dockerfile", "FROM python:3.12-slim\n")
    result_with_docker = ProjectProfileDetector().detect(tmp_path)
    assert result_with_docker.docker_detected is True


def test_entry_point_is_none_rather_than_fabricated_when_absent(tmp_path):
    _write(tmp_path, "requirements.txt", "requests==2.32.0\n")
    _write(tmp_path, "utils/helpers.py", "def add(a, b):\n    return a + b\n")

    result = ProjectProfileDetector().detect(tmp_path)

    # None of main.py/app.py/manage.py/wsgi.py/asgi.py/__main__.py exist.
    assert result.entry_point is None


def test_tests_only_reported_when_actually_present(tmp_path):
    _write(tmp_path, "requirements.txt", "fastapi==0.111.0\n")
    _write(tmp_path, "app/main.py", "from fastapi import FastAPI\napp = FastAPI()\n")

    result = ProjectProfileDetector().detect(tmp_path)

    # No test files, no "pytest" mention anywhere -> honestly null, not a default.
    assert result.test_framework is None


def test_java_spring_boot_maven_project(tmp_path):
    _write(
        tmp_path,
        "pom.xml",
        "<project>\n"
        "  <dependencies>\n"
        "    <dependency>\n"
        "      <groupId>org.springframework.boot</groupId>\n"
        "      <artifactId>spring-boot-starter-web</artifactId>\n"
        "    </dependency>\n"
        "    <dependency>\n"
        "      <groupId>org.junit.jupiter</groupId>\n"
        "      <artifactId>junit-jupiter</artifactId>\n"
        "      <scope>test</scope>\n"
        "    </dependency>\n"
        "  </dependencies>\n"
        "</project>\n",
    )
    _write(
        tmp_path,
        "src/main/java/com/example/DemoApplication.java",
        "package com.example;\n\n"
        "public class DemoApplication {\n"
        "    public static void main(String[] args) {\n"
        "    }\n"
        "}\n",
    )
    _write(
        tmp_path,
        "src/test/java/com/example/DemoApplicationTests.java",
        "package com.example;\n\n"
        "import org.junit.jupiter.api.Test;\n\n"
        "class DemoApplicationTests {\n"
        "    @Test\n"
        "    void contextLoads() {\n"
        "    }\n"
        "}\n",
    )

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "Java"
    assert result.framework == "Spring Boot"
    assert result.project_type == ProjectType.WEB_API
    assert result.dependency_manifest == "pom.xml"
    assert result.build_system == "maven"
    assert result.test_framework == "junit"
    assert result.entry_point is not None and result.entry_point.endswith("DemoApplication.java")


def test_static_html_css_js_project(tmp_path):
    _write(
        tmp_path,
        "index.html",
        '<html><head><link href="style.css" rel="stylesheet"></head>'
        '<body><script src="script.js"></script></body></html>\n',
    )
    _write(tmp_path, "style.css", "body { color: black; }\n")
    _write(tmp_path, "script.js", "console.log('hi');\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "HTML"
    assert result.project_type == ProjectType.WEB_APPLICATION
    # No entry-point detection strategy exists for static HTML in this
    # phase (unlike Python/JS/Java) — honestly None, not a guess.
    assert result.entry_point is None
    assert result.dependency_manifest is None  # no package.json/requirements.txt — genuinely static
    assert result.build_system is None


def test_full_stack_project_detects_two_components(tmp_path):
    """A React frontend + Python FastAPI backend must come out as a
    single FULL_STACK rollup with exactly two independently-profiled
    components — not forced into one language."""
    _write(tmp_path, "backend/requirements.txt", "fastapi==0.111.0\nuvicorn==0.30.0\n")
    _write(tmp_path, "backend/app/main.py", "from fastapi import FastAPI\n\napp = FastAPI()\n")
    _write(
        tmp_path,
        "frontend/package.json",
        '{"name": "app", "dependencies": {"react": "^18.0.0"}, "devDependencies": {"vite": "^5.0.0"}}\n',
    )
    _write(tmp_path, "frontend/src/main.tsx", "import React from 'react'\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.project_type == ProjectType.FULL_STACK
    assert len(result.components) == 2

    roots = {c.root_path for c in result.components}
    assert roots == {"backend", "frontend"}

    backend = next(c for c in result.components if c.root_path == "backend")
    frontend = next(c for c in result.components if c.root_path == "frontend")

    assert backend.primary_language == "Python"
    assert backend.framework == "FastAPI"
    assert backend.dependency_manifest == "backend/requirements.txt"

    assert frontend.primary_language == "TypeScript"
    assert frontend.framework == "React"
    assert frontend.dependency_manifest == "frontend/package.json"


def test_single_component_project_mirrors_rollup_exactly(tmp_path):
    """The overwhelming common case: a single-language project must
    still produce exactly one component whose fields match the
    project-level rollup byte-for-byte — existing single-language
    behavior is unchanged."""
    _write(tmp_path, "requirements.txt", "flask==3.0.0\n")
    _write(tmp_path, "app.py", "from flask import Flask\napp = Flask(__name__)\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert len(result.components) == 1
    component = result.components[0]
    assert component.root_path == ""
    assert component.primary_language == result.primary_language
    assert component.framework == result.framework
    assert component.project_type == result.project_type
    assert component.entry_point == result.entry_point
    assert component.dependency_manifest == result.dependency_manifest


def test_evidence_is_recorded_for_every_property(tmp_path):
    _write(tmp_path, "requirements.txt", "fastapi==0.111.0\n")
    _write(tmp_path, "app/main.py", "from fastapi import FastAPI\napp = FastAPI()\n")

    result = ProjectProfileDetector().detect(tmp_path)

    properties = {e.property for e in result.evidence}
    assert {
        "primary_language",
        "dependency_manifest",
        "framework",
        "entry_point",
        "test_framework",
        "build_system",
        "package_manager",
        "docker_detected",
        "deployment_config_detected",
        "environment_variables_detected",
        "project_type",
    }.issubset(properties)
    # Every recorded item carries at least one evidence string, even the
    # negative ones ("no X found") — evidence is never an empty list.
    assert all(len(e.evidence) > 0 for e in result.evidence)
