import json
from pathlib import Path

WEB = Path(__file__).parents[1] / "web"


def _json(name: str) -> dict:
    return json.loads((WEB / name).read_text(encoding="utf-8"))


def test_lock_has_linux_bindings():
    packages = _json("package-lock.json")["packages"]
    win = [key for key in packages if "win32-x64" in key]
    missing = [
        key
        for key in win
        if key.replace("win32-x64-msvc", "linux-x64-gnu") not in packages
        and key.replace("win32-x64", "linux-x64") not in packages
    ]
    assert not missing, "нет linux-x64 сборки для: " + "; ".join(missing)


def test_web_package_exact_versions():
    package = _json("package.json")
    loose = [
        f"{name}@{version}"
        for section in ("dependencies", "devDependencies")
        for name, version in package.get(section, {}).items()
        if not version.startswith("file:")
        and (version.startswith(("^", "~", ">", "<", "*")) or version == "latest")
    ]
    assert not loose, "неточные версии: " + "; ".join(loose)


def test_web_engines_node():
    assert _json("package.json")["engines"] == {"node": ">=22"}
