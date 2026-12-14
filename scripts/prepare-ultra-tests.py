"""Prepare the disposable Windows test venv created by check-node.sh ultra."""

import importlib.metadata as metadata
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib


def inside(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise RuntimeError(f"path outside test environment: {path}")
    return resolved


def prepare_timezones(venv: Path) -> None:
    pg = metadata.distribution("pgserver")
    pg_config = inside(pg.locate_file("pgserver/pginstall/bin/pg_config.exe"), venv)
    share = subprocess.check_output([pg_config, "--sharedir"], text=True, timeout=15).strip()
    target = inside(Path(share) / "timezone", venv)
    new_york = inside(target / "America/New_York", venv)
    stamp = inside(target / ".bulat-tzdata-version", venv)
    tzdata = metadata.distribution("tzdata")
    if new_york.is_file() and new_york.read_bytes().startswith(b"TZif"):
        if not stamp.exists() or stamp.read_text().strip() == tzdata.version:
            return
    source = inside(tzdata.locate_file("tzdata/zoneinfo"), venv)
    if not (source / "America/New_York").read_bytes().startswith(b"TZif"):
        raise RuntimeError("tzdata has no valid America/New_York table")
    target.mkdir(parents=True, exist_ok=True)
    # Stage each file beside the destination; a retry after interruption restores the set.
    with tempfile.TemporaryDirectory(dir=target) as staging:
        staged = Path(staging) / "zone"
        staged.write_text("incomplete", encoding="utf-8")
        staged.replace(stamp)
        for path in source.rglob("*"):
            if path.is_file() and path.read_bytes().startswith(b"TZif"):
                dest = inside(target / path.relative_to(source), venv)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, staged)
                staged.replace(dest)
        staged.write_text(tzdata.version, encoding="utf-8")
        staged.replace(stamp)
    print(f"pgserver: installed IANA tables from tzdata {tzdata.version}", flush=True)


def check_cadquery(venv: Path) -> None:
    with Path("uv.lock").open("rb") as file:
        locked = {p["name"]: p["version"] for p in tomllib.load(file)["package"]}
    if "cadquery" not in locked:
        return
    # Import in a subprocess: loaded OCP DLLs cannot be replaced on Windows.
    probe = [sys.executable, "-I", "-c", "import cadquery"]
    run = subprocess.run(probe, capture_output=True, text=True, timeout=90)
    if run.returncode == 0:
        return
    if "cannot import name 'IVtkOCC_Shape' from 'OCP.IVtkOCC'" not in run.stderr:
        raise RuntimeError(run.stderr.strip() or f"cadquery import exited {run.returncode}")
    version = locked["cadquery-ocp"]
    if metadata.version("cadquery-ocp-novtk") != version or metadata.version("cadquery-ocp") != version:
        raise RuntimeError("OCP wheel versions do not match the locked pair")
    print(f"cadquery: restoring locked cadquery-ocp {version} in {venv}", flush=True)
    subprocess.run(["uv", "pip", "install", "--offline", "--python", sys.executable, "--no-deps",
                    "--link-mode", "copy", "--reinstall-package", "cadquery-ocp",
                    f"cadquery-ocp=={version}"], check=True, timeout=180)
    subprocess.run(probe, check=True, timeout=90)


def main() -> None:
    work = Path.cwd().resolve()
    venv = Path(sys.prefix).resolve()
    if work.parent != Path("C:/agents/bulat-check") or venv != work / ".venv":
        raise RuntimeError("expected check-node.sh ultra's own .venv inside its slug directory")
    prepare_timezones(venv)
    check_cadquery(venv)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, LookupError, metadata.PackageNotFoundError, subprocess.SubprocessError) as exc:
        sys.exit(f"ULTRA test environment: {exc}")
