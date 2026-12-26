"""Build the CarWith receiver tool kit and Store catalog."""

import argparse
import copy
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile

ROOT = Path(__file__).resolve().parents[1]
RECEIVER_ID = "carwith-receiver"
DEFAULT_REPO = "HinSIU/carwith-mgu"
TEXT_SUFFIXES = (".js", ".py", ".json", ".md", ".service", ".conf", ".txt")
TEXT_NAMES = ("LICENSE", "THIRD_PARTY_NOTICES.md")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def text_bytes(data):
    return data.replace(b"\r\n", b"\n")


def pack(files):
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for name, data in sorted(files.items()):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mode = 0o644
                info.uid = 0
                info.gid = 0
                info.mtime = 0
                archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


def load_component():
    path = ROOT / "packages" / "receiver-tool" / "component.json"
    component = json.loads(path.read_text(encoding="utf-8"))
    if component.get("id") != RECEIVER_ID or component.get("kind") != "tool":
        raise SystemExit("unexpected receiver component id/kind")
    if not component.get("version"):
        raise SystemExit("receiver component version missing")
    if component.get("internet") is not True or not component.get("uids"):
        raise SystemExit("receiver must declare internet and dedicated uids")
    return component


def payload_files():
    payload_root = ROOT / "packages" / "receiver-tool" / "payload"
    files = {}
    for path in sorted(payload_root.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        rel = path.relative_to(payload_root).as_posix()
        data = path.read_bytes()
        if path.suffix in TEXT_SUFFIXES or path.name in TEXT_NAMES:
            data = text_bytes(data)
        files[rel] = data
    if "config-default.json" not in files:
        raise SystemExit("payload/config-default.json is required")
    defaults = json.loads(files["config-default.json"].decode("utf-8"))
    if defaults.get("version") != 1:
        raise SystemExit("invalid default config payload")
    manifest = {name: sha(data) for name, data in sorted(files.items())}
    return files, encode(manifest)


def unit_files():
    root = ROOT / "packages" / "receiver-tool" / "units"
    files = {}
    for path in sorted(root.glob("*")):
        if path.is_file():
            data = path.read_bytes()
            if path.suffix in (".service", ".conf", ".target"):
                data = text_bytes(data)
            files[path.name] = data
    return files


def build(out_dir, tag, repo):
    component_source = load_component()
    version = component_source["version"]
    payload, manifest_bytes = payload_files()
    units = unit_files()

    files = {
        "install.js": text_bytes((ROOT / "packages" / "receiver-tool" / "install.js").read_bytes()),
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
        "THIRD_PARTY_NOTICES.md": text_bytes((ROOT / "THIRD_PARTY_NOTICES.md").read_bytes()),
        "payload-manifest.json": manifest_bytes,
    }
    for name, data in payload.items():
        files["payload/" + name] = data

    component = copy.deepcopy(component_source)
    component["files"] = [
        {"path": name, "mode": "0644", "sha256": sha(data)}
        for name, data in sorted(files.items())
    ]
    unit_entries = component.get("units") or []
    for entry in unit_entries:
        name = entry.get("name")
        if not name or name not in units:
            raise SystemExit("component unit payload missing: " + str(name))
    component_bytes = encode(component)

    artifact_files = {"component.json": component_bytes}
    for name, data in files.items():
        artifact_files["files/" + name] = data
    for name, data in units.items():
        artifact_files["units/" + name] = data

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    artifact = out_dir / (RECEIVER_ID + "@" + version + ".tgz")
    artifact_bytes = pack(artifact_files)
    artifact.write_bytes(artifact_bytes)

    stage = out_dir / "receiver-fixture"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    (stage / "component.json").write_bytes(component_bytes)
    for name, data in files.items():
        destination = stage / "files" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    for name, data in units.items():
        destination = stage / "units" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)

    tag = tag or ("v" + version)
    base_url = "https://github.com/{}/releases/download/{}/".format(repo, tag)
    catalog_entry = {
        "id": RECEIVER_ID,
        "kind": "tool",
        "version": version,
        "title": component_source["title"],
        "description": component_source["description"],
        "author": "HinSIU",
        "mguHmi": component_source["mguHmi"],
        "uninstallable": True,
        "requires": component_source.get("requires", {}),
        "artifact": {
            "name": artifact.name,
            "size": len(artifact_bytes),
            "sha256": sha(artifact_bytes),
            "url": base_url + artifact.name,
        },
    }
    catalog = {"schema": 2, "components": [catalog_entry]}
    catalog_path = out_dir / "catalog.json"
    catalog_path.write_bytes(encode(catalog))

    print(json.dumps({
        "version": version,
        "artifact": artifact.name,
        "size": len(artifact_bytes),
        "sha256": sha(artifact_bytes),
        "catalog": str(catalog_path),
        "stage": str(stage),
    }))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--tag", default=None, help="GitHub release tag, default v<version>")
    parser.add_argument("--repo", default=DEFAULT_REPO, help="GitHub owner/repo for catalog URLs")
    args = parser.parse_args(argv)
    return build(args.out, args.tag, args.repo)


if __name__ == "__main__":
    raise SystemExit(main())
