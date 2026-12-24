from pathlib import Path

import yaml

BUNDLE = Path(__file__).resolve().parents[1] / "deploy" / "github"
REVISION = "c6b9bc8b4b4a15d8ca8e539c0e8ddcdf359e99fa"


def test_github_bundle_source():
    assert {p.name for p in BUNDLE.iterdir()} == {"compose.yaml", "Dockerfile", ".env.example"}
    dockerfile = (BUNDLE / "Dockerfile").read_text()
    repo = "https://github.com/wittgenstein-byte/vendor-model-scraper.git"
    assert f"ADD --checksum={REVISION} {repo}#{REVISION} /src/" in dockerfile.splitlines()
    assert f'org.opencontainers.image.revision="{REVISION}"' in dockerfile
    assert "uv sync --locked --no-dev" in dockerfile
    assert "USER 10001:10001" in dockerfile
    for line in dockerfile.splitlines():
        if line.startswith("COPY "):
            assert line.startswith("COPY --from=")
    for folder in ("core", "adapters", "vendors", "migrations", "web"):
        assert f"COPY --from=source /src/{folder}/ {folder}/" in dockerfile


def test_github_bundle_compose():
    compose = yaml.safe_load((BUNDLE / "compose.yaml").read_text())
    service = compose["services"]["dashboard"]
    assert service.pop("build") == {"context": ".", "dockerfile": "Dockerfile"}
    assert service.pop("pull_policy") == "never"
    original = yaml.safe_load((BUNDLE.parent / "compose.yaml").read_text())
    assert compose["volumes"] == original["volumes"]
    health_command = service["healthcheck"]["test"]
    assert health_command[-1] == "${VMS_HEALTH_PATH:-/healthz}"
    assert original["services"]["dashboard"]["healthcheck"]["test"][-1] == "/vms/healthz"
    health_command[-1] = "/vms/healthz"
    assert service == original["services"]["dashboard"]
    settings = dict(
        line.split("=", 1)
        for line in (BUNDLE / ".env.example").read_text().splitlines()
        if line and not line.startswith("#")
    )
    assert settings["VMS_IMAGE"] == "vendor-model-scraper:0.1.0-c6b9bc8-github"
    assert settings["VMS_SCHEDULE"] == "false"
    assert settings["VMS_VOLUME"] == "vms-catalog"
    assert settings["VMS_HEALTH_PATH"] == "/healthz"
