"""
Manifest / lockfile parsers — read-only, never execute project code,
never modify the upload. Each returns (packages, error): `error` is set
(and `packages` empty) only when a file was present but malformed.

Lockfiles are preferred: they carry the fully-resolved dependency graph
(exact transitive versions), which is what a vulnerability scan needs.
A bare manifest with version ranges yields only the pins it can, and the
caller reports INSUFFICIENT_EVIDENCE when nothing concrete could be
resolved.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET

try:  # py3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None  # type: ignore

import yaml

from app.analysis.dependencies.base import DependencyEcosystem, Package

_ReturnT = tuple[list[Package], str | None]

# ----------------------------------------------------------------- Python

_REQ_LINE = re.compile(
    r"^\s*(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]+\])?\s*==\s*(?P<ver>[A-Za-z0-9][A-Za-z0-9.\-+_]*)"
)


def parse_requirements_txt(text: str, source: str) -> _ReturnT:
    out: list[Package] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].split(";", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = _REQ_LINE.match(line)
        if m:
            out.append(Package(m.group("name"), m.group("ver"), DependencyEcosystem.PYPI, direct=True, source_file=source))
    return out, None


def parse_pyproject_toml(text: str, source: str) -> _ReturnT:
    if tomllib is None:
        return [], None
    try:
        data = tomllib.loads(text)
    except Exception as exc:  # noqa: BLE001
        return [], f"pyproject.toml is not valid TOML: {exc}"
    out: list[Package] = []
    # PEP 621
    for spec in (data.get("project") or {}).get("dependencies", []) or []:
        m = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]+\])?\s*==\s*([A-Za-z0-9][A-Za-z0-9.\-+_]*)", str(spec))
        if m:
            out.append(Package(m.group(1), m.group(2), DependencyEcosystem.PYPI, source_file=source))
    # Poetry
    poetry_deps = (((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {})
    for name, spec in poetry_deps.items():
        if name.lower() == "python":
            continue
        ver = spec if isinstance(spec, str) else (spec.get("version") if isinstance(spec, dict) else None)
        if isinstance(ver, str) and re.fullmatch(r"\d[\w.\-+]*", ver):  # exact only, not ^/~/>=
            out.append(Package(name, ver, DependencyEcosystem.PYPI, source_file=source))
    return out, None


def parse_poetry_lock(text: str, source: str) -> _ReturnT:
    if tomllib is None:
        return [], None
    try:
        data = tomllib.loads(text)
    except Exception as exc:  # noqa: BLE001
        return [], f"poetry.lock is not valid TOML: {exc}"
    out = [
        Package(str(p["name"]), str(p["version"]), DependencyEcosystem.PYPI, direct=False, source_file=source)
        for p in data.get("package", [])
        if p.get("name") and p.get("version")
    ]
    return out, None


def parse_pipfile_lock(text: str, source: str) -> _ReturnT:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], f"Pipfile.lock is not valid JSON: {exc}"
    out: list[Package] = []
    for section in ("default", "develop"):
        for name, spec in (data.get(section) or {}).items():
            ver = (spec or {}).get("version", "") if isinstance(spec, dict) else ""
            m = re.match(r"==\s*([A-Za-z0-9][A-Za-z0-9.\-+_]*)", str(ver))
            if m:
                out.append(Package(name, m.group(1), DependencyEcosystem.PYPI, direct=False, source_file=source))
    return out, None


# ----------------------------------------------------------------- npm

def parse_package_lock_json(text: str, source: str) -> _ReturnT:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], f"package-lock.json is not valid JSON: {exc}"
    out: list[Package] = []
    seen: set[tuple[str, str]] = set()
    # lockfile v2/v3
    for key, meta in (data.get("packages") or {}).items():
        if not key or not isinstance(meta, dict):
            continue
        name = key.split("node_modules/")[-1]
        ver = meta.get("version")
        if name and ver and (name, ver) not in seen:
            seen.add((name, ver))
            out.append(Package(name, str(ver), DependencyEcosystem.NPM, direct=False, source_file=source))
    if out:
        return out, None
    # lockfile v1 (recursive `dependencies` tree)
    def _walk(deps: dict) -> None:
        for name, meta in (deps or {}).items():
            if isinstance(meta, dict) and meta.get("version") and (name, meta["version"]) not in seen:
                seen.add((name, meta["version"]))
                out.append(Package(name, str(meta["version"]), DependencyEcosystem.NPM, direct=False, source_file=source))
                _walk(meta.get("dependencies") or {})

    _walk(data.get("dependencies") or {})
    return out, None


_YARN_ENTRY = re.compile(r'^(?P<keys>(?:"?[^"\n:]+"?, ?)*"?[^"\n:]+"?):\n(?:  [^\n]*\n)*?  version:? "?(?P<ver>[^"\n]+)"?', re.M)


def parse_yarn_lock(text: str, source: str) -> _ReturnT:
    out: list[Package] = []
    seen: set[tuple[str, str]] = set()
    # yarn berry (v2+) is YAML
    if text.lstrip().startswith("__metadata:") or "\n__metadata:" in text[:400]:
        try:
            data = yaml.safe_load(text) or {}
        except yaml.YAMLError as exc:
            return [], f"yarn.lock (berry) is not valid YAML: {exc}"
        for key, meta in data.items():
            if key == "__metadata" or not isinstance(meta, dict):
                continue
            ver = meta.get("version")
            first = str(key).split(",")[0].strip()
            name = _npm_name_from_descriptor(first)
            if name and ver and (name, ver) not in seen:
                seen.add((name, str(ver)))
                out.append(Package(name, str(ver), DependencyEcosystem.NPM, direct=False, source_file=source))
        return out, None
    # yarn classic
    for m in _YARN_ENTRY.finditer(text):
        ver = m.group("ver").strip()
        first_key = m.group("keys").split(",")[0].strip().strip('"')
        name = _npm_name_from_descriptor(first_key)
        if name and (name, ver) not in seen:
            seen.add((name, ver))
            out.append(Package(name, ver, DependencyEcosystem.NPM, direct=False, source_file=source))
    return out, None


def _npm_name_from_descriptor(desc: str) -> str | None:
    # "@scope/pkg@^1.0.0" -> "@scope/pkg" ; "pkg@npm:1.2.3" -> "pkg"
    desc = desc.strip().strip('"')
    if desc.startswith("@"):
        at = desc.find("@", 1)
        return desc[:at] if at != -1 else desc
    at = desc.find("@")
    return desc[:at] if at > 0 else (desc or None)


def parse_pnpm_lock_yaml(text: str, source: str) -> _ReturnT:
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        return [], f"pnpm-lock.yaml is not valid YAML: {exc}"
    out: list[Package] = []
    seen: set[tuple[str, str]] = set()
    for key in (data.get("packages") or {}):
        # "/@scope/pkg@1.2.3(peer@1)" (v6+) or "/pkg/1.2.3" (v5)
        raw = str(key).lstrip("/")
        raw = raw.split("(")[0]
        if "@" in raw.lstrip("@"):  # v6 style  pkg@ver
            idx = raw.rfind("@")
            name, ver = raw[:idx], raw[idx + 1 :]
        else:  # v5 style  pkg/ver
            parts = raw.rsplit("/", 1)
            if len(parts) != 2:
                continue
            name, ver = parts
        name, ver = name.strip(), ver.strip()
        if name and ver and (name, ver) not in seen:
            seen.add((name, ver))
            out.append(Package(name, ver, DependencyEcosystem.NPM, direct=False, source_file=source))
    return out, None


def parse_package_json(text: str, source: str) -> _ReturnT:
    """Only exact pins from a bare package.json (no lockfile). Ranges
    like ^1.2.0 can't be scanned precisely -> not returned."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], f"package.json is not valid JSON: {exc}"
    out: list[Package] = []
    for sect in ("dependencies", "devDependencies", "optionalDependencies"):
        for name, spec in (data.get(sect) or {}).items():
            if isinstance(spec, str) and re.fullmatch(r"\d[\w.\-+]*", spec):
                out.append(Package(name, spec, DependencyEcosystem.NPM, source_file=source))
    return out, None


# ----------------------------------------------------------------- Java (host-side, direct deps only)

def parse_pom_xml(text: str, source: str) -> _ReturnT:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        return [], f"pom.xml is not valid XML: {exc}"
    tag = lambda e: e.tag.rsplit("}", 1)[-1]
    props: dict[str, str] = {}
    for p in root:
        if tag(p) == "properties":
            for child in p:
                if child.text:
                    props[tag(child)] = child.text.strip()
    props.setdefault("project.version", next((c.text.strip() for c in root if tag(c) == "version" and c.text), ""))

    def _resolve(v: str | None) -> str | None:
        if not v:
            return None
        v = v.strip()
        m = re.fullmatch(r"\$\{([^}]+)\}", v)
        if m:
            return props.get(m.group(1))
        return v if re.fullmatch(r"[\w.\-+]+", v) else None

    out: list[Package] = []
    for deps in root.iter():
        if tag(deps) != "dependencies":
            continue
        for dep in deps:
            if tag(dep) != "dependency":
                continue
            fields = {tag(c): (c.text or "").strip() for c in dep}
            if fields.get("scope") in ("test", "provided"):
                continue
            gid, aid = fields.get("groupId"), fields.get("artifactId")
            ver = _resolve(fields.get("version"))
            if gid and aid and ver:
                out.append(Package(f"{gid}:{aid}", ver, DependencyEcosystem.MAVEN, direct=True, source_file=source))
    return out, None


_GRADLE_DEP = re.compile(
    r"""(?<![\w.])(?:implementation|api|runtimeOnly|compileOnly|annotationProcessor)\s*[\(\s]\s*['"]"""
    r"""(?P<g>[\w.\-]+):(?P<a>[\w.\-]+):(?P<v>[\w.\-+]+)['"]"""
)


def parse_build_gradle(text: str, source: str) -> _ReturnT:
    out: list[Package] = []
    for m in _GRADLE_DEP.finditer(text):
        out.append(Package(f"{m.group('g')}:{m.group('a')}", m.group("v"), DependencyEcosystem.MAVEN, direct=True, source_file=source))
    return out, None
