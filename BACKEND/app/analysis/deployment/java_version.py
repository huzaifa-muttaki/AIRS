"""
M3-C — Java toolchain / source-version detection.

Reads the *declared* Java version a project targets, from whatever
evidence its build files actually carry:

  * pom.xml   — `maven.compiler.release` / `.source` / `.target`
                properties, a `<java.version>` property (Spring Boot's
                convention), or `<source>/<target>/<release>` inside the
                maven-compiler-plugin config.
  * build.gradle / build.gradle.kts —
                `sourceCompatibility` / `targetCompatibility`,
                `java { toolchain { languageVersion = JavaLanguageVersion.of(N) } }`,
                or a Kotlin-DSL `jvmToolchain(N)`.

Pure and static: never executes the project, never modifies a build
file. Returns None when the project does not explicitly state a version
— the caller then reports "Java version not explicitly specified"
rather than guessing one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class JavaVersionEvidence:
    major: int | None  # normalised major feature version (8, 11, 17, 21, …) or None
    raw: str | None  # the string as written in the build file ("1.8", "17", …)
    source: str | None  # which file + key it came from, for the evidence trail


def _normalise_major(value: str) -> int | None:
    """"1.8" -> 8, "8" -> 8, "17" -> 17, "VERSION_17" -> 17, "21" -> 21."""
    v = value.strip().strip("\"'")
    m = re.search(r"(?:1\.)?(\d{1,2})$", v) or re.search(r"(\d{1,2})", v)
    if not m:
        return None
    n = int(m.group(1))
    if v.startswith("1.") and n <= 8:
        return n
    return n


_POM_PROP_KEYS = ("maven.compiler.release", "maven.compiler.source", "maven.compiler.target", "java.version")
_POM_PLUGIN_TAGS = ("release", "source", "target")


def parse_pom_java_version(text: str) -> JavaVersionEvidence | None:
    if not text:
        return None
    # <properties> keys
    for key in _POM_PROP_KEYS:
        m = re.search(rf"<{re.escape(key)}>\s*([^<]+?)\s*</{re.escape(key)}>", text)
        if m:
            raw = m.group(1).strip()
            return JavaVersionEvidence(_normalise_major(raw), raw, f"pom.xml <{key}>")
    # maven-compiler-plugin <configuration><release>/<source>/<target>
    plugin = re.search(r"maven-compiler-plugin.*?</plugin>", text, re.S)
    scope = plugin.group(0) if plugin else text
    for tag in _POM_PLUGIN_TAGS:
        m = re.search(rf"<{tag}>\s*([^<]+?)\s*</{tag}>", scope)
        if m:
            raw = m.group(1).strip()
            if _normalise_major(raw) is not None:
                return JavaVersionEvidence(_normalise_major(raw), raw, f"pom.xml maven-compiler-plugin <{tag}>")
    return None


_GRADLE_PATTERNS = (
    (r"JavaLanguageVersion\.of\(\s*(\d{1,2})\s*\)", "java toolchain languageVersion"),
    (r"jvmToolchain\(\s*(\d{1,2})\s*\)", "kotlin jvmToolchain"),
    (r"sourceCompatibility\s*=?\s*['\"]?(?:JavaVersion\.VERSION_)?([\d.]+)['\"]?", "sourceCompatibility"),
    (r"targetCompatibility\s*=?\s*['\"]?(?:JavaVersion\.VERSION_)?([\d.]+)['\"]?", "targetCompatibility"),
    (r"languageVersion\s*=\s*JavaLanguageVersion\.of\(\s*(\d{1,2})\s*\)", "java toolchain languageVersion"),
)


def parse_gradle_java_version(text: str) -> JavaVersionEvidence | None:
    if not text:
        return None
    for pattern, label in _GRADLE_PATTERNS:
        m = re.search(pattern, text)
        if m:
            raw = m.group(1).strip()
            major = _normalise_major(raw)
            if major is not None:
                return JavaVersionEvidence(major, raw, f"build.gradle {label}")
    return None


def detect_declared_java_version(component_path: Path) -> JavaVersionEvidence | None:
    pom = component_path / "pom.xml"
    if pom.is_file():
        try:
            ev = parse_pom_java_version(pom.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            ev = None
        if ev is not None:
            return ev
    for name in ("build.gradle", "build.gradle.kts"):
        gradle = component_path / name
        if gradle.is_file():
            try:
                ev = parse_gradle_java_version(gradle.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                ev = None
            if ev is not None:
                return ev
    return None


_JAVA_VERSION_LINE = re.compile(r'version "(?:1\.)?(\d{1,2})[.\d_]*"')
_OPENJDK_LINE = re.compile(r"openjdk (\d{1,2})[.\d]*")


def parse_java_runtime_version(version_output: str) -> int | None:
    """`java -version` prints to stderr, e.g.
        openjdk version "21.0.3" 2024-04-16
        openjdk 21.0.3 2024-04-16
    """
    for rx in (_JAVA_VERSION_LINE, _OPENJDK_LINE):
        m = rx.search(version_output or "")
        if m:
            return int(m.group(1))
    return None


_IMAGE_JDK = re.compile(r"(?:temurin|openjdk|jdk|corretto|zulu)[-:]?(\d{1,2})\b")


def sandbox_java_major(image_tag: str | None) -> int | None:
    """The JDK major version AIRS's Java sandbox provides, read from the
    configured image tag (AIRS controls this image, so the tag is
    authoritative — no container start needed). None when the tag does
    not encode a version, in which case the caller reports the limitation
    rather than guessing."""
    if not image_tag:
        return None
    m = _IMAGE_JDK.search(image_tag)
    return int(m.group(1)) if m else None
