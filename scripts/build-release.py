"""Build a local, versioned Linux amd64 Compose release."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INPUTS = (
    "Dockerfile",
    ".dockerignore",
    "pyproject.toml",
    "uv.lock",
    "core",
    "adapters",
    "vendors",
    "migrations",
    "web",
)
HANDOFF = ("compose.yaml", ".env.example", "DEPLOY.md", "catalog.py", "catalog.sh")


def command(*args, capture=False, **kwargs):
    return subprocess.run(
        args, check=True, cwd=ROOT, text=True, capture_output=capture, **kwargs
    ).stdout


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="Unique image tag and release directory suffix")
    parser.add_argument(
        "--candidate",
        action="store_true",
        help="Allow uncommitted inputs and label the bundle as a candidate",
    )
    args = parser.parse_args()
    if args.version.lower() == "latest" or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}", args.version
    ):
        parser.error("Use a version-specific Docker tag")
    commit = command("git", "rev-parse", "HEAD", capture=True).strip()
    dirty = bool(command("git", "status", "--porcelain", capture=True).strip())
    if dirty and not args.candidate:
        parser.error(
            "Build releases from a clean commit, or use --candidate for local testing"
        )
    destination = ROOT / "dist" / f"vms-{args.version}"
    if destination.exists():
        parser.error("This version already has a release directory")
    destination.parent.mkdir(exist_ok=True)
    files = command(
        "git",
        "ls-files",
        "-z",
        "-c",
        "-o",
        "--exclude-standard",
        "--",
        *INPUTS,
        capture=True,
    ).split("\0")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        scratch = Path(temp)
        context = scratch / "context"
        bundle = scratch / "bundle"
        bundle.mkdir()
        hashes = {}
        for name in sorted(set(files) - {""}):
            source = ROOT / name
            if source.is_symlink():
                parser.error(f"Unexpected symlink in build inputs: {name}")
            if source.is_file():
                target = context / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                hashes[name] = checksum(target)
        fingerprint = hashlib.sha256(
            json.dumps(hashes, sort_keys=True).encode()
        ).hexdigest()
        tag = f"vendor-model-scraper:{args.version}"
        tar_name = f"vendor-model-scraper-{args.version}-linux-amd64.tar"
        revision = commit if not dirty else f"{commit}-dirty"
        command(
            "docker",
            "build",
            "--platform",
            "linux/amd64",
            "--provenance=false",
            "--sbom=false",
            "--build-arg",
            f"VMS_VERSION={args.version}",
            "--build-arg",
            f"VMS_REVISION={revision}",
            "-t",
            tag,
            str(context),
        )
        inspect = json.loads(command("docker", "image", "inspect", tag, capture=True))[
            0
        ]
        if (inspect["Os"], inspect["Architecture"]) != ("linux", "amd64"):
            raise ValueError("Image platform does not match release target")
        command(
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--entrypoint",
            "python",
            tag,
            "-c",
            "import os, ssl; from zoneinfo import ZoneInfo; "
            "assert os.getuid() == 10001; ZoneInfo('Asia/Bangkok'); "
            "assert ssl.create_default_context().get_ca_certs(); import core.app",
        )
        command(
            "docker",
            "image",
            "save",
            "--platform",
            "linux/amd64",
            "-o",
            str(bundle / tar_name),
            tag,
        )
        for name in HANDOFF:
            data = (ROOT / "deploy" / name).read_text("utf-8")
            if name == ".env.example":
                data = re.sub(r"(?m)^VMS_IMAGE=.*$", f"VMS_IMAGE={tag}", data)
            with (bundle / name).open("w", encoding="utf-8", newline="\n") as stream:
                stream.write(data)
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("VMS_")
        }
        command(
            "docker",
            "compose",
            "--env-file",
            str(bundle / ".env.example"),
            "-f",
            str(bundle / "compose.yaml"),
            "config",
            "--quiet",
            env=env,
        )
        manifest = {
            "version": args.version,
            "candidate": args.candidate,
            "git_commit": commit,
            "working_tree_modified": dirty,
            "build_inputs_sha256": fingerprint,
            "platform": "linux/amd64",
            "image": tag,
            "image_id": inspect["Id"],
            "registry_digest": None,
            "sqlite_schema_versions": [1],
            "files": {p.name: checksum(p) for p in sorted(bundle.iterdir())},
        }
        (bundle / "RELEASE.json").write_text(
            json.dumps(manifest, indent=2) + "\n", "utf-8"
        )
        (bundle / "SHA256SUMS").write_text(
            "".join(f"{checksum(p)}  {p.name}\n" for p in sorted(bundle.iterdir())),
            "utf-8",
        )
        bundle.rename(destination)
    print(destination)


if __name__ == "__main__":
    main()
