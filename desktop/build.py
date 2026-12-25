"""Build a local macOS bundle from a checked wheelhouse and untagged Docker export."""

import argparse
import hashlib
import json
import tarfile
import tomllib
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def image_ids(path):
    with tarfile.open(path) as tar:
        (manifest,) = json.load(tar.extractfile("manifest.json"))
        (index,) = json.load(tar.extractfile("index.json"))["manifests"]
        if manifest["RepoTags"] or index.get("annotations"):
            raise ValueError("Use docker image save with an image ID and no tag")
        config = json.load(tar.extractfile(manifest["Config"]))
        if (config["os"], config["architecture"]) != ("linux", "arm64"):
            raise ValueError("Expected a Linux ARM64 sandbox")
        return [index["digest"], "sha256:" + Path(manifest["Config"]).name]


def build(payload, destination):
    project = tomllib.loads((HERE.parent / "pyproject.toml").read_text())["project"]
    version = project["version"]
    (mini,) = [
        item.split("==")[1]
        for item in project["dependencies"]
        if item.startswith("mini-swe-agent==")
    ]
    name = f"encore-harness-{version}-macOS-arm64"
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / (name + ".zip")
    inputs = {"launch.py": HERE / "launch.py", "sandbox.tar": payload / "sandbox.tar"}
    inputs.update({"wheels/" + p.name: p for p in sorted((payload / "wheels").glob("*.whl"))})
    for prefix, required in (("encore_harness", version), ("mini_swe_agent", mini)):
        matching = [p for p in inputs if p.startswith("wheels/" + prefix + "-")]
        if len(matching) != 1 or matching[0].split("-")[1] != required:
            raise ValueError(f"Expected exactly one {prefix} wheel at {required}")
    manifest = {
        "version": version,
        "mini": mini,
        "image_ids": image_ids(inputs["sandbox.tar"]),
        "files": {key: sha(path) for key, path in inputs.items()},
    }
    with zipfile.ZipFile(archive, "w") as z:

        def add(rel, data, mode=0o644):
            entry = zipfile.ZipInfo(name + "/" + rel)
            entry.external_attr = (0o100000 | mode) << 16
            z.writestr(entry, data)

        add("Open Encore Harness.command", (HERE / "launcher.zsh").read_bytes(), 0o755)
        add("README.md", (HERE / "README.md").read_bytes())
        add("LICENSE", (HERE.parent / "LICENSE").read_bytes())
        add("runtime/release.json", json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        with zipfile.ZipFile(next((payload / "wheels").glob("huggingface_hub-*.whl"))) as source:
            (license_file,) = [
                p for p in source.namelist() if p.endswith(".dist-info/licenses/LICENSE")
            ]
            add("runtime/Apache-2.0.txt", source.read(license_file))
        for key, path in inputs.items():
            add("runtime/" + key, path.read_bytes())
    archive.with_suffix(".zip.sha256").write_text(f"{sha(archive)}  {archive.name}\n")
    print(archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", type=Path, help="Directory with sandbox.tar and wheels/*.whl")
    parser.add_argument("destination", type=Path)
    options = parser.parse_args()
    build(options.payload, options.destination)
