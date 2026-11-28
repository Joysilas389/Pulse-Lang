"""Pulse libraries: `pulse install fluids`, then `import fluids;` in a program.

A library is a folder of Pulse source files with a `pulse-lib.json`:

    {"name": "fluids", "version": "1.0.0", "description": "...", "main": "fluids.pulse",
     "files": ["fluids.pulse", "README.md"], "dependencies": {}}

Libraries contain only Pulse code (.pulse) and text (.md, .json), never Python, so every
library goes through the same unit, privacy and safety checks as your own program.

A project is the folder with a `pulse.json` (made by `pulse new` or `pulse init`):

    {"name": "my-clinic", "version": "0.1.0", "dependencies": {"fluids": "1.0.0"}}

Installed libraries live in `<project>/pulse_modules/<name>/`.

Where libraries come from (first that has it):
  1. PULSE_REGISTRY: a folder or an https:// address
  2. the `registry/` folder next to this Pulse installation (works offline)
  3. https://raw.githubusercontent.com/Joysilas389/Pulse-Lang/main/registry
A registry has `index.json` listing each library's versions and the SHA-256 of every
file; downloaded files that do not match are refused.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile

ONLINE_REGISTRY = "https://raw.githubusercontent.com/Joysilas389/Pulse-Lang/main/registry"
NAME_RE = re.compile(r"[a-z][a-z0-9_]{1,39}")
VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
ALLOWED_EXT = (".pulse", ".md", ".json", ".csv", ".txt")
MODULES = "pulse_modules"
MANIFEST = "pulse.json"
LIB_MANIFEST = "pulse-lib.json"


class PackageError(Exception):
    pass


# ---- projects --------------------------------------------------------------------
def find_project(start: str) -> str | None:
    """The nearest folder at or above `start` holding pulse.json, or None."""
    d = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(d, MANIFEST)):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def library_root(start: str) -> str:
    """Where pulse_modules is looked for: the project folder, else `start` itself."""
    return find_project(start) or os.path.abspath(start)


def read_manifest(root: str) -> dict:
    path = os.path.join(root, MANIFEST)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        raise PackageError(f"cannot read {path}: {e}")
    if not isinstance(data, dict):
        raise PackageError(f"{path} must hold a JSON object")
    return data


def write_manifest(root: str, data: dict) -> None:
    with open(os.path.join(root, MANIFEST), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")


def init_project(root: str, name: str | None = None) -> str:
    path = os.path.join(root, MANIFEST)
    if os.path.exists(path):
        return path
    write_manifest(root, {"name": name or os.path.basename(os.path.abspath(root)) or "project",
                          "version": "0.1.0", "dependencies": {}})
    return path


def installed(root: str) -> dict:
    """name -> pulse-lib.json of every installed library."""
    out = {}
    base = os.path.join(root, MODULES)
    if not os.path.isdir(base):
        return out
    for name in sorted(os.listdir(base)):
        meta = os.path.join(base, name, LIB_MANIFEST)
        if os.path.isfile(meta):
            try:
                with open(meta, encoding="utf-8") as fh:
                    out[name] = json.load(fh)
            except (OSError, ValueError):
                continue
    return out


def library_main(root: str, name: str) -> str | None:
    """Path of an installed library's main .pulse file, or None."""
    folder = os.path.join(root, MODULES, name)
    meta = installed(root).get(name)
    if not meta:
        return None
    main = os.path.normpath(os.path.join(folder, meta.get("main", name + ".pulse")))
    if not main.startswith(folder + os.sep) or not os.path.isfile(main):
        return None
    return main


# ---- registries --------------------------------------------------------------------
def registry_sources() -> list:
    srcs = []
    env = os.environ.get("PULSE_REGISTRY")
    if env:
        srcs.append(env)
    local = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "registry")
    if os.path.isfile(os.path.join(local, "index.json")):
        srcs.append(local)
    srcs.append(ONLINE_REGISTRY)
    return srcs


def _fetch(source: str, rel: str) -> bytes:
    if source.startswith(("https://", "http://")):
        if source.startswith("http://") and not source.startswith(("http://127.0.0.1", "http://localhost")):
            raise PackageError("registries on the internet must use https://")
        import urllib.request
        import urllib.error
        url = source.rstrip("/") + "/" + rel
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "pulse"}),
                                        timeout=20) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            raise PackageError(f"{url}: HTTP {e.code}")
        except (urllib.error.URLError, OSError) as e:
            raise PackageError(f"cannot reach {url}: {getattr(e, 'reason', e)}")
    path = os.path.join(source, *rel.split("/"))
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        raise PackageError(f"not found: {path}")


def load_index(source: str) -> dict:
    try:
        data = json.loads(_fetch(source, "index.json").decode("utf-8"))
    except ValueError as e:
        raise PackageError(f"{source}/index.json is not valid JSON: {e}")
    if not isinstance(data.get("packages"), dict):
        raise PackageError(f"{source}/index.json has no 'packages'")
    return data["packages"]


def available() -> dict:
    """name -> {description, latest, versions, source} from the first registry that answers."""
    errors = []
    for src in registry_sources():
        try:
            pkgs = load_index(src)
        except PackageError as e:
            errors.append(str(e))
            continue
        return {n: dict(p, source=src) for n, p in pkgs.items()}
    raise PackageError("no library registry could be read: " + "; ".join(errors))


def _ver_key(v: str):
    return tuple(int(x) for x in v.split("."))


# ---- install / remove ----------------------------------------------------------------
def _check_name(name: str) -> None:
    from .lexer import KEYWORDS
    from . import STD_MODULES
    if not NAME_RE.fullmatch(name) or name in KEYWORDS or name in STD_MODULES:
        raise PackageError(f"'{name}' is not a valid library name (lower-case letters, digits and _)")


def _safe_file(rel: str) -> None:
    if rel.startswith(("/", "\\")) or ".." in rel.replace("\\", "/").split("/") or not rel.endswith(ALLOWED_EXT):
        raise PackageError(f"library file '{rel}' is not allowed (only .pulse, .md, .json, .csv, .txt inside the library)")


def install(root: str, spec: str, out=print, _seen: set | None = None) -> dict:
    """Install `name`, `name@1.2.0` or a local folder path. Returns the library's pulse-lib.json."""
    top = _seen is None
    _seen = _seen if _seen is not None else set()
    if os.path.isdir(spec):
        meta, files = _from_folder(spec)
    else:
        name, _, version = spec.partition("@")
        _check_name(name)
        meta, files = _from_registry(name, version or None)
    name = meta["name"]
    if name in _seen:
        return meta
    _seen.add(name)
    # dependencies first, so a library that imports another one can be checked
    for dep, ver in (meta.get("dependencies") or {}).items():
        install(root, f"{dep}@{ver}" if ver and ver != "*" else dep, out, _seen)
    have = installed(root).get(name)
    target = os.path.join(root, MODULES, name)
    if have and have.get("version") == meta["version"]:
        out(f"{name} {meta['version']} is already installed")
    else:
        os.makedirs(os.path.join(root, MODULES), exist_ok=True)
        tmp = tempfile.mkdtemp(prefix=f".{name}-", dir=os.path.join(root, MODULES))
        try:
            for rel, data in files.items():
                p = os.path.join(tmp, *rel.split("/"))
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "wb") as fh:
                    fh.write(data)
            with open(os.path.join(tmp, LIB_MANIFEST), "w", encoding="utf-8") as fh:
                json.dump(meta, fh, indent=2)
            _verify_compiles(tmp, meta, root)
            if os.path.isdir(target):
                shutil.rmtree(target)
            os.replace(tmp, target)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        out(f"installed {name} {meta['version']}" + (f" (was {have['version']})" if have else ""))
    manifest = read_manifest(root)
    if manifest is not None and os.path.isfile(os.path.join(root, MANIFEST)) and top:
        deps = manifest.setdefault("dependencies", {})
        if deps.get(name) != meta["version"]:
            deps[name] = meta["version"]
            write_manifest(root, manifest)
    return meta


def install_all(root: str, out=print) -> int:
    deps = (read_manifest(root).get("dependencies") or {})
    if not deps:
        out("pulse.json lists no libraries. Install one with: pulse install fluids")
        return 0
    for name, ver in deps.items():
        install(root, f"{name}@{ver}" if ver and ver != "*" else name, out)
    return len(deps)


def remove(root: str, name: str, out=print) -> None:
    _check_name(name)
    target = os.path.join(root, MODULES, name)
    if not os.path.isdir(target):
        raise PackageError(f"{name} is not installed")
    shutil.rmtree(target)
    manifest = read_manifest(root)
    if name in (manifest.get("dependencies") or {}):
        del manifest["dependencies"][name]
        write_manifest(root, manifest)
    out(f"removed {name}")


def _from_registry(name: str, version: str | None):
    pkgs = available()
    if name not in pkgs:
        from .errors import did_you_mean
        hint = did_you_mean(name, list(pkgs))
        raise PackageError(f"no library called '{name}'" + (f"; {hint}" if hint else "") +
                           ". See them all with: pulse libs")
    p = pkgs[name]
    versions = p.get("versions") or {}
    version = version or p.get("latest") or (max(versions, key=_ver_key) if versions else None)
    if version not in versions:
        raise PackageError(f"{name} has no version {version}; versions: {', '.join(sorted(versions, key=_ver_key))}")
    entry = versions[version]
    files = {}
    for rel, digest in (entry.get("files") or {}).items():
        _safe_file(rel)
        data = _fetch(p["source"], f"packages/{name}/{version}/{rel}")
        if hashlib.sha256(data).hexdigest() != digest:
            raise PackageError(f"{name} {version}: {rel} does not match the registry's checksum; not installed")
        files[rel] = data
    meta = {"name": name, "version": version, "description": p.get("description", ""),
            "main": entry.get("main", name + ".pulse"), "files": sorted(files),
            "dependencies": entry.get("dependencies") or {}}
    if meta["main"] not in files:
        raise PackageError(f"{name} {version}: its main file {meta['main']} is missing")
    return meta, files


def _from_folder(folder: str):
    path = os.path.join(folder, LIB_MANIFEST)
    try:
        with open(path, encoding="utf-8") as fh:
            meta = json.load(fh)
    except (OSError, ValueError) as e:
        raise PackageError(f"{folder} is not a Pulse library (need a valid {LIB_MANIFEST}: {e})")
    name = meta.get("name", "")
    _check_name(name)
    if not VERSION_RE.fullmatch(str(meta.get("version", ""))):
        raise PackageError(f"{path}: version must look like 1.0.0")
    meta.setdefault("main", name + ".pulse")
    rels = meta.get("files") or [meta["main"]]
    files = {}
    for rel in rels:
        _safe_file(rel)
        try:
            with open(os.path.join(folder, *rel.split("/")), "rb") as fh:
                files[rel] = fh.read()
        except OSError:
            raise PackageError(f"{folder}: listed file {rel} is missing")
    if meta["main"] not in files:
        raise PackageError(f"{folder}: main file {meta['main']} is not in 'files'")
    meta["files"] = sorted(files)
    return meta, files


def _verify_compiles(folder: str, meta: dict, root: str) -> None:
    """A library that does not pass Pulse's checks is not installed."""
    from . import compile_source
    from .errors import CompileErrors
    main = os.path.join(folder, meta["main"])
    with open(main, encoding="utf-8") as fh:
        src = fh.read()
    try:
        prog, _, _ = compile_source(src, main, lib_root=root)
    except CompileErrors as ce:
        first = next((d for d in ce.diags if d.severity == "error"), ce.diags[0])
        raise PackageError(f"{meta['name']} {meta['version']} does not pass Pulse's checks "
                           f"({first.kind} at {os.path.basename(first.file or main)}:{first.line}: {first.message}); not installed")
    from . import ast as A
    for item in prog.items:
        if not isinstance(item, (A.ClassDecl, A.AgentDecl, A.ActionDecl, A.TypeDecl, A.EnumDecl, A.ProtocolDecl,
                                 A.DepartmentDecl, A.OnDecl, A.Import, A.FileImport, A.TestDecl)) \
                and not (isinstance(item, A.Let) and item.const):
            raise PackageError(f"{meta['name']}: a library may only declare things (classes, functions, agents, "
                               f"const, ...), not run statements (line {item.line}); not installed")


# ---- publishing helper (for the registry maintainer) --------------------------------
def build_index(registry: str) -> dict:
    """Recompute registry/index.json from registry/packages/<name>/<version>/pulse-lib.json."""
    pkgs = {}
    base = os.path.join(registry, "packages")
    for name in sorted(os.listdir(base)):
        versions = {}
        desc = ""
        for ver in sorted(os.listdir(os.path.join(base, name)), key=_ver_key):
            folder = os.path.join(base, name, ver)
            meta, files = _from_folder(folder)
            if meta["version"] != ver or meta["name"] != name:
                raise PackageError(f"{folder}: pulse-lib.json says {meta['name']} {meta['version']}")
            versions[ver] = {"main": meta["main"], "dependencies": meta.get("dependencies") or {},
                             "files": {rel: hashlib.sha256(d).hexdigest() for rel, d in files.items()}}
            desc = meta.get("description", desc)
        pkgs[name] = {"description": desc, "latest": max(versions, key=_ver_key), "versions": versions}
    index = {"format": 1, "packages": pkgs}
    with open(os.path.join(registry, "index.json"), "w", encoding="utf-8") as fh:
        json.dump(index, fh, indent=2, sort_keys=True)
        fh.write("\n")
    return index
