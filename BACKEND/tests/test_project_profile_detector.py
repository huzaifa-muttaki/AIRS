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


def test_python_stdlib_http_server_is_a_web_api(tmp_path):
    """A plain stdlib http.server app has no recognised framework, but
    calls a real server-start method under __main__ — that's an HTTP
    service, not UNKNOWN (which used to force INSUFFICIENT_EVIDENCE)."""
    _write(tmp_path, "requirements.txt", "# stdlib only\n")
    _write(
        tmp_path,
        "server.py",
        "from http.server import BaseHTTPRequestHandler, HTTPServer\n\n"
        "if __name__ == '__main__':\n"
        "    HTTPServer(('0.0.0.0', 8000), BaseHTTPRequestHandler).serve_forever()\n",
    )
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.primary_language == "Python"
    assert result.project_type == ProjectType.WEB_API
    assert result.components[0].start_command == "python server.py"


def test_python_gunicorn_dependency_is_a_web_api(tmp_path):
    _write(tmp_path, "requirements.txt", "gunicorn==21.2.0\nsome-obscure-web-lib==1.0\n")
    _write(tmp_path, "wsgi.py", "application = object()\n")
    _write(tmp_path, "Procfile", "web: gunicorn wsgi:application\n")
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.project_type == ProjectType.WEB_API
    # Procfile web: line is authoritative
    assert result.components[0].start_command == "gunicorn wsgi:application"


def test_node_fastify_project_is_a_web_api(tmp_path):
    _write(
        tmp_path,
        "package.json",
        '{"name":"x","scripts":{"start":"node index.js"},"dependencies":{"fastify":"^4.0.0"}}\n',
    )
    _write(tmp_path, "index.js", "const app = require('fastify')()\napp.listen({port: 3000})\n")
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.primary_language == "JavaScript"
    assert result.framework == "Fastify"
    assert result.project_type == ProjectType.WEB_API
    assert result.components[0].start_command == "npm start"


def test_node_bare_http_listener_without_framework_is_a_web_api(tmp_path):
    _write(tmp_path, "package.json", '{"name":"x","scripts":{"start":"node app.js"}}\n')
    _write(tmp_path, "app.js", "const http = require('http')\nhttp.createServer(() => {}).listen(8080)\n")
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.project_type == ProjectType.WEB_API
    assert result.components[0].start_command == "npm start"
    # entry point resolved from the `node app.js` start script, even
    # though the file isn't named index.js/main.js
    assert result.entry_point == "app.js"


def test_procfile_with_env_var_port_is_kept_verbatim_for_shell_expansion(tmp_path):
    _write(tmp_path, "requirements.txt", "gunicorn\n")
    _write(tmp_path, "wsgi.py", "application = object()\n")
    _write(tmp_path, "Procfile", "web: gunicorn wsgi:application --bind 0.0.0.0:$PORT\n")
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.components[0].start_command == "gunicorn wsgi:application --bind 0.0.0.0:$PORT"


def test_plain_python_script_without_server_stays_unknown(tmp_path):
    """No framework, no listener, no Procfile — must NOT be promoted to a
    web service just because it's Python."""
    _write(tmp_path, "requirements.txt", "requests==2.31.0\n")
    _write(tmp_path, "run.py", "import requests\nprint(requests.get('http://x').text)\n")
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.project_type == ProjectType.UNKNOWN
    assert result.components[0].start_command is None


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


def test_genuine_nextjs_project_detected_as_nextjs(tmp_path):
    """A real Next.js project has `next` as a dependency and a
    next.config.* file — that structural evidence keeps it classified as
    Next.js."""
    _write(
        tmp_path,
        "package.json",
        '{"name": "site", "dependencies": {"next": "^14.0.0", "react": "^18.0.0"}}\n',
    )
    _write(tmp_path, "package-lock.json", "{}\n")
    _write(tmp_path, "next.config.js", "module.exports = {}\n")
    _write(tmp_path, "pages/index.jsx", "export default function Home() { return null }\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.framework == "Next.js"
    assert result.project_type == ProjectType.WEB_APPLICATION


def test_vite_react_spa_with_incidental_next_import_stays_react(tmp_path):
    """Regression (CoreCampus): a Vite React SPA where one source file
    happens to `import` something from a package named 'next' must NOT be
    misclassified as Next.js. Vite's structural evidence
    (vite.config, index.html, src/main.jsx, react dep) wins; a bare
    import is not Next.js structure."""
    _write(
        tmp_path,
        "package.json",
        '{"name": "spa", "dependencies": {"react": "^18.0.0", "react-dom": "^18.0.0"}, '
        '"devDependencies": {"vite": "^5.0.0", "@vitejs/plugin-react": "^4.0.0"}, '
        '"scripts": {"dev": "vite", "build": "vite build", "preview": "vite preview"}}\n',
    )
    _write(tmp_path, "package-lock.json", "{}\n")
    _write(tmp_path, "vite.config.js", "export default {}\n")
    _write(tmp_path, "index.html", '<div id="root"></div>\n')
    _write(tmp_path, "src/main.jsx", "import React from 'react'\nimport { createRoot } from 'react-dom/client'\n")
    _write(
        tmp_path,
        "src/components/HeroCarousel.jsx",
        "import { NextArrow } from 'next-carousel-lib'\nexport default function Hero() { return null }\n",
    )

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.framework == "React"
    assert result.build_system == "vite"
    assert result.project_type == ProjectType.WEB_APPLICATION


def test_vite_react_spa_listing_next_as_dep_without_config_stays_react(tmp_path):
    """Even a `next` dependency entry doesn't make a Vite app a Next.js
    app — Next.js owns the build, and there's a vite.config here with no
    next.config."""
    _write(
        tmp_path,
        "package.json",
        '{"name": "spa", "dependencies": {"react": "^18.0.0", "next-themes": "^0.2.0"}, '
        '"devDependencies": {"vite": "^5.0.0"}}\n',
    )
    _write(tmp_path, "vite.config.ts", "export default {}\n")
    _write(tmp_path, "src/main.tsx", "import React from 'react'\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.framework == "React"
    assert result.build_system == "vite"


# ---------------------------------------------------------------- M3-A: build-script classification


def test_ts_node_service_build_script_tsc_is_detected_as_tsc(tmp_path):
    _write(
        tmp_path,
        "package.json",
        '{"name": "svc", "scripts": {"build": "tsc -p tsconfig.json", "start": "node dist/index.js"}, '
        '"dependencies": {"express": "^4.19.0"}, "devDependencies": {"typescript": "^5.4.0"}}\n',
    )
    _write(tmp_path, "tsconfig.json", '{"compilerOptions": {"outDir": "dist"}}\n')
    _write(tmp_path, "src/index.ts", "import express from 'express'\nconst app = express()\napp.listen(3000)\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "TypeScript"
    assert result.build_system == "tsc"


def test_vite_app_without_config_file_detected_via_build_script(tmp_path):
    _write(
        tmp_path,
        "package.json",
        '{"name": "spa", "scripts": {"build": "vite build"}, '
        '"dependencies": {"react": "^18.0.0"}, "devDependencies": {"vite": "^5.0.0"}}\n',
    )
    _write(tmp_path, "src/main.jsx", "import React from 'react'\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.build_system == "vite"


def test_plain_node_service_without_build_script_has_no_build_system(tmp_path):
    _write(
        tmp_path,
        "package.json",
        '{"name": "api", "scripts": {"start": "node server.js"}, "dependencies": {"express": "^4.19.0"}}\n',
    )
    _write(tmp_path, "server.js", "const express = require('express')\nexpress().listen(3000)\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.build_system is None


def test_node_service_with_custom_build_script_is_node_script(tmp_path):
    _write(
        tmp_path,
        "package.json",
        '{"name": "api", "scripts": {"build": "node ./scripts/bundle.mjs"}, "dependencies": {"fastify": "^4.0.0"}}\n',
    )
    _write(tmp_path, "index.js", "require('fastify')()\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.build_system == "node-script"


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


def test_java_maven_cli_detected_as_cli_application(tmp_path):
    """C-2: a Maven Java project with `public static void main` and no
    web framework / HTTP-server signal is a CLI, not a failed service."""
    _write(tmp_path, "pom.xml", "<project><groupId>x</groupId><artifactId>tool</artifactId><version>1</version></project>\n")
    _write(
        tmp_path,
        "src/main/java/com/x/Tool.java",
        "package com.x;\n\npublic class Tool {\n"
        "    public static void main(String[] args) {\n"
        "        System.out.println(\"processed \" + args.length + \" files\");\n"
        "    }\n}\n",
    )
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.primary_language == "Java"
    assert result.framework is None
    assert result.project_type == ProjectType.CLI_APPLICATION
    assert result.build_system == "maven"


def test_java_gradle_cli_detected_as_cli_application(tmp_path):
    _write(tmp_path, "build.gradle", "plugins { id 'java' }\n")
    _write(tmp_path, "gradlew", "#!/usr/bin/env sh\n")
    _write(
        tmp_path,
        "src/main/java/App.java",
        "public class App {\n    public static void main(String[] a) { System.out.println(\"hi\"); }\n}\n",
    )
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.project_type == ProjectType.CLI_APPLICATION


def test_java_spring_boot_with_main_is_not_classified_as_cli(tmp_path):
    """C-2 guard: a web app that has main() must NOT be a CLI."""
    _write(
        tmp_path,
        "pom.xml",
        "<project><dependencies><dependency>"
        "<groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-web</artifactId>"
        "</dependency></dependencies></project>\n",
    )
    _write(
        tmp_path,
        "src/main/java/com/x/App.java",
        "package com.x;\nimport org.springframework.boot.SpringApplication;\n"
        "public class App {\n    public static void main(String[] a) { SpringApplication.run(App.class, a); }\n}\n",
    )
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.framework == "Spring Boot"
    assert result.project_type == ProjectType.WEB_API


def test_java_javalin_detected_as_web_api(tmp_path):
    """C-3: HTTP frameworks other than Spring Boot are recognised."""
    _write(
        tmp_path,
        "pom.xml",
        "<project><dependencies><dependency>"
        "<groupId>io.javalin</groupId><artifactId>javalin</artifactId><version>6.1.3</version>"
        "</dependency></dependencies></project>\n",
    )
    _write(
        tmp_path,
        "src/main/java/com/x/Main.java",
        "package com.x;\nimport io.javalin.Javalin;\n"
        "public class Main {\n    public static void main(String[] a) {\n"
        "        Javalin.create().get(\"/health\", ctx -> ctx.result(\"ok\")).start(8080);\n"
        "    }\n}\n",
    )
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.framework == "Javalin"
    assert result.project_type == ProjectType.WEB_API


def test_java_sparkjava_detected_as_web_api(tmp_path):
    _write(
        tmp_path,
        "pom.xml",
        "<project><dependencies><dependency>"
        "<groupId>com.sparkjava</groupId><artifactId>spark-core</artifactId><version>2.9.4</version>"
        "</dependency></dependencies></project>\n",
    )
    _write(
        tmp_path,
        "src/main/java/Main.java",
        "import static spark.Spark.*;\npublic class Main {\n"
        "    public static void main(String[] a) { get(\"/\", (req, res) -> \"hi\"); }\n}\n",
    )
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.project_type == ProjectType.WEB_API


def test_java_micronaut_detected_as_web_api(tmp_path):
    _write(
        tmp_path,
        "build.gradle",
        "dependencies {\n    implementation 'io.micronaut:micronaut-http-server-netty'\n}\n",
    )
    _write(tmp_path, "gradlew", "#!/usr/bin/env sh\n")
    _write(
        tmp_path,
        "src/main/java/com/x/HelloController.java",
        "package com.x;\nimport io.micronaut.http.annotation.Controller;\n"
        "import io.micronaut.http.annotation.Get;\n"
        "@Controller(\"/hello\")\npublic class HelloController {\n    @Get\n    public String index() { return \"ok\"; }\n}\n",
    )
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.project_type == ProjectType.WEB_API


def test_java_plain_httpserver_detected_as_web_api(tmp_path):
    """C-3: com.sun.net.httpserver with no framework at all."""
    _write(tmp_path, "pom.xml", "<project><groupId>x</groupId><artifactId>svc</artifactId><version>1</version></project>\n")
    _write(
        tmp_path,
        "src/main/java/com/x/Server.java",
        "package com.x;\nimport com.sun.net.httpserver.HttpServer;\nimport java.net.InetSocketAddress;\n"
        "public class Server {\n    public static void main(String[] a) throws Exception {\n"
        "        HttpServer s = HttpServer.create(new InetSocketAddress(8000), 0);\n"
        "        s.start();\n    }\n}\n",
    )
    result = ProjectProfileDetector().detect(tmp_path)
    assert result.project_type == ProjectType.WEB_API


def test_java_gradle_project_detected_as_gradle(tmp_path):
    _write(tmp_path, "build.gradle", "plugins {\n    id 'java'\n}\n\nrepositories { mavenCentral() }\n")
    _write(tmp_path, "settings.gradle", "rootProject.name = 'demo'\n")
    _write(tmp_path, "gradlew", "#!/usr/bin/env sh\n# gradle wrapper\n")
    _write(
        tmp_path,
        "src/main/java/com/example/App.java",
        "package com.example;\n\npublic class App {\n    public static void main(String[] a) {}\n}\n",
    )

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "Java"
    assert result.build_system == "gradle"
    assert result.dependency_manifest == "build.gradle"


def test_java_gradle_kotlin_dsl_detected_as_gradle(tmp_path):
    _write(tmp_path, "build.gradle.kts", 'plugins {\n    java\n}\n')
    _write(tmp_path, "src/main/java/A.java", "public class A {}\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "Java"
    assert result.build_system == "gradle"


def test_project_not_classified_as_java_without_java_sources(tmp_path):
    """A Node project whose README talks about "Java" and which has a
    file literally named build.gradle-notes.txt must NOT be detected as
    Java — there are no .java files and no real Maven/Gradle build."""
    _write(tmp_path, "package.json", '{"name": "app", "dependencies": {"express": "^4"}}\n')
    _write(tmp_path, "index.js", "const express = require('express')\n")
    _write(tmp_path, "README.md", "# App\n\nThis is NOT written in Java. Comparable to a Java Spring service.\n")
    _write(tmp_path, "notes/build.gradle-notes.txt", "we considered Gradle once\n")

    result = ProjectProfileDetector().detect(tmp_path)

    assert result.primary_language == "JavaScript"
    assert result.build_system != "gradle"
    assert result.build_system != "maven"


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
