#!/usr/bin/env python3
"""Install pinned, verified local runtime and model. No services or root access."""
import hashlib
import fcntl
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3  # Required by local conversation/log storage; fail early if unavailable.
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = json.loads(Path(__file__).with_name("downloads.json").read_text())


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(spec, target, *, shared=False):
    target.parent.mkdir(parents=True, exist_ok=True)
    if shared and target.is_symlink():
        raise RuntimeError(f"Refusing a symlink at the shared model path: {target}")
    if target.exists() and digest(target) == spec["sha256"]:
        print(f"Verified existing {target.name}", flush=True)
        return
    if shared and target.exists():
        raise RuntimeError(f"Shared model checksum differs: {target}. File preserved. Review its consumers before repair.")
    print(f"Downloading {target.name}", flush=True)
    partial = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as out:
            partial = Path(out.name)
            with urllib.request.urlopen(spec["url"], timeout=60) as source:
                shutil.copyfileobj(source, out, 1024 * 1024)
        if digest(partial) != spec["sha256"]:
            raise RuntimeError(f"Checksum mismatch: {target.name}")
        if shared:
            # Same-directory link publishes atomically without clobbering a concurrent install.
            os.link(partial, target)
        else:
            partial.replace(target)
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)
    print(f"Verified {target.name}", flush=True)


def install_model(spec, root):
    """Serialize catalog updates across checkouts while retaining unrelated entries."""
    root.mkdir(parents=True, exist_ok=True)
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        catalog = root / "catalog.json"
        if catalog.is_symlink():
            raise RuntimeError("Refusing a symbolic link for the shared catalog.")
        data = (json.loads(catalog.read_text()) if catalog.exists()
                else {"layout": "Provider/Family/Size/Variant", "models": []})
        if (not isinstance(data, dict) or not isinstance(data.get("models"), list)
                or not all(isinstance(item, dict) for item in data["models"])):
            raise RuntimeError("Unrecognized shared model catalog. Original preserved.")
        target = root / spec["directory"] / spec["filename"]
        entry = {key: spec[key] for key in ("provider", "family", "size", "variant", "precision", "upstream", "sha256")}
        entry.update(path=str(target.relative_to(root)), artifact_revision=spec["revision"],
                     artifact_source="https://huggingface.co/" + spec["repository"],
                     publisher=spec["repository"].split("/")[0], download_url=spec["url"])
        matches = [item for item in data["models"] if item.get("path") == entry["path"]]
        if len(matches) > 1 or any(k in item and item[k] != v for item in matches for k, v in entry.items()):
            raise RuntimeError("Conflicting shared model catalog entry. Review it before installation.")
        download(spec, target, shared=True)
        entry["bytes"] = target.stat().st_size
        if matches:
            if matches[0].get("bytes", entry["bytes"]) != entry["bytes"]:
                raise RuntimeError("Shared model catalog size differs. Original preserved.")
            if entry.items() <= matches[0].items():
                return
            matches[0].update(entry)
        else:
            data["models"].append(entry)
        with tempfile.NamedTemporaryFile(dir=root, mode="w", encoding="utf-8", delete=False) as stream:
            tmp = Path(stream.name)
            try:
                json.dump(data, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
                if catalog.exists():
                    tmp.chmod(catalog.stat().st_mode & 0o777)
                tmp.replace(catalog)
            finally:
                tmp.unlink(missing_ok=True)
    finally:
        os.close(directory)


def install_runtime(archive, destination, executable_name):
    """Validate existing files without overwriting a runtime that may be in use."""
    with tarfile.open(archive) as bundle:
        if destination.exists():
            for member in bundle.getmembers():
                path = destination / member.name
                valid = True
                if member.isfile():
                    valid = path.is_file() and digest(path) == hashlib.file_digest(bundle.extractfile(member), "sha256").hexdigest()
                elif member.issym():
                    valid = path.is_symlink() and os.readlink(path) == member.linkname
                elif member.isdir():
                    valid = path.is_dir()
                if not valid:
                    raise RuntimeError(f"Runtime differs from verified archive: {path}. Close chats, move {destination} aside, then rerun setup.")
            print("Verified installed runtime; files left untouched.", flush=True)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".install-") as stage:
                bundle.extractall(stage, filter="data")
                executable = Path(stage) / executable_name
                if not executable.is_file() or not os.access(executable, os.X_OK):
                    raise RuntimeError(f"Archive lacks executable: {executable_name}")
                Path(stage).rename(destination)
    executable = destination / executable_name
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RuntimeError(f"Runtime executable missing or not executable: {executable}")


def main():
    if sys.version_info < (3, 12):
        raise SystemExit("The pinned agent environment requires Python 3.12 or newer.")
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("This pinned runtime requires x86_64 Linux.")
    required = ("uv", "bash", "script", "xdg-terminal-exec", "tail", "mktemp", "date", "flock", "mkdir", "chmod")
    missing = [command for command in required if shutil.which(command) is None]
    if missing:
        raise SystemExit("Install required system commands first: " + ", ".join(missing))
    if not hasattr(tarfile, "data_filter"):
        raise SystemExit("Python with tarfile data extraction filters is required (Python 3.12+ recommended).")
    (ROOT / "data").mkdir(exist_ok=True)
    with (ROOT / "data/.setup.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another setup is already running in this checkout.")
        install()


def install():
    spec = MANIFEST["runtime"]
    archive = ROOT / "data/downloads" / spec["url"].rsplit("/", 1)[-1]
    download(spec, archive)
    apps_root = Path(os.environ.get("MARIONETTE_APPS_DIR") or Path.home() / "AI Infrastructure" / "AI Apps").expanduser().resolve()
    destination = apps_root / spec["directory"] / spec["version"]
    install_runtime(archive, destination, spec["executable"])
    models_root = Path(os.environ.get("MARIONETTE_MODELS_DIR") or Path.home() / "AI Infrastructure" / "AI Local Models").expanduser().resolve()
    model = MANIFEST["model"]
    install_model(model, models_root)
    subprocess.run(["bash", str(ROOT / "scripts/native-linux/setup-agent.sh")], check=True)
    print("Setup complete. Run ./scripts/native-linux/chat.sh", flush=True)


if __name__ == "__main__":
    main()
