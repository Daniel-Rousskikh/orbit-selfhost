"""Apply the mobile patches to pinned Moonlight checkouts."""

from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REVISIONS = {
    "android": "b48494cb96bff23d8886c4775cc4f39a1075495d",
    "ios": "85af0f75622bb2636481afda8b0fc5cc33d5956e",
}


def apply_overlay(platform):
    source = ROOT / "external" / f"moonlight-{platform}"
    patch = ROOT / "clients" / platform / "self-hosted.patch"
    if not (source / ".git").exists():
        raise SystemExit(f"Run node scripts/fetch-upstreams.mjs moonlight-{platform} first.")
    git = ["git", "-C", str(source)]
    revision = subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip()
    if revision != REVISIONS[platform]:
        raise SystemExit(f"Unexpected Moonlight {platform} revision {revision}.")
    submodules = subprocess.check_output(git + ["submodule", "status", "--recursive"], text=True)
    if not submodules or any(line[0] != " " for line in submodules.splitlines()):
        raise SystemExit(f"Initialize the pinned submodules with git -C {source} submodule update --init --recursive.")
    legacy_paths = {
        "ios": ["Limelight/ViewControllers/OrbitAccount*", "Limelight/ViewControllers/OrbitManaged*"],
        "android": ["app/src/main/java/com/limelight/OrbitAccount*", "app/src/main/java/com/limelight/OrbitVpn*"],
    }
    if any(any(source.glob(pattern)) for pattern in legacy_paths[platform]):
        raise SystemExit("Use a fresh Moonlight checkout for this independent app identity.")
    apply = git + ["apply", "--whitespace=nowarn"]
    if subprocess.run(apply + ["--reverse", "--check", str(patch)], capture_output=True).returncode:
        subprocess.run(apply + ["--check", str(patch)], check=True)
        subprocess.run(apply + [str(patch)], check=True)
    return source
