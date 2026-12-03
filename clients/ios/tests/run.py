#!/usr/bin/env python3
"""Run the production Personal UI against an isolated loopback host and disposable iPhone or iPad."""
# SPDX-License-Identifier: GPL-3.0-only
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from personal.server import PersonalServer
from personal.state import Store


def simctl(*args):
    return subprocess.check_output(["xcrun", "simctl", *args], text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="installed iPhone or iPad device type identifier from simctl list devicetypes")
    parser.add_argument("--runtime", required=True, help="installed iOS runtime identifier from simctl list runtimes")
    parser.add_argument("--derived-data", type=Path, default=ROOT / ".native-local/ios-ui")
    args = parser.parse_args()
    project = ROOT / "external/moonlight-ios/Moonlight.xcodeproj"
    subprocess.run([sys.executable, str(ROOT / "scripts/prepare-orbit-ios.py")], check=True)
    with tempfile.TemporaryDirectory(prefix="orbit-ios-ui-") as temp:
        path = Path(temp)
        documents = path / "Documents"
        documents.mkdir()
        note = b"Orbit fixture for a verified preview.\n"
        (documents / "note.txt").write_bytes(note)
        (documents / "setup.html").write_text("<p>Save-only fixture</p>")
        with (documents / "large-video.mkv").open("wb") as video:
            video.truncate(20 * 1024**3)
        store = Store(path / "profile")
        store.initialize("Orbit UI Test")
        store.folder("Documents", documents)
        with PersonalServer("127.0.0.1", 0, store) as server:
            uri = store.pair("Test iPhone", "127.0.0.1", server.server_port, ["files", "clipboard"])
            server.clipboard = "Orbit UI test clipboard"
            device = simctl("create", "Orbit disposable UI test", args.model, args.runtime)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                simctl("boot", device)
                simctl("bootstatus", device, "-b")
                subprocess.run(["xcrun", "simctl", "pbcopy", device], input=uri, text=True, check=True)
                subprocess.run([
                    "xcodebuild", "-project", str(project), "-scheme", "OrbitFlow",
                    "-configuration", "Debug", "-destination", f"id={device}",
                    "-parallel-testing-enabled", "NO", "-derivedDataPath", str(args.derived_data),
                    "-onlyUsePackageVersionsFromResolvedFile", "-jobs", "4", "test",
                ], env={**os.environ, "TEST_RUNNER_ORBIT_DISPOSABLE_UI": "1"}, check=True)
                container = Path(simctl("get_app_container", device, "io.orbit.selfhost.ios", "data"))
                received = list((container / "Library/Caches/OrbitPersonal").glob("*/*/verified/*"))
                if len(received) != 1 or received[0].name != "note.txt" or received[0].read_bytes() != note:
                    raise RuntimeError("The cache must contain exactly the selected, byte-identical note")
                if simctl("pbpaste", device) != server.clipboard:
                    raise RuntimeError("The simulator clipboard did not match the fixture")
            finally:
                server.shutdown()
                thread.join()
                subprocess.run(["xcrun", "simctl", "shutdown", device], check=False, capture_output=True)
                simctl("delete", device)


if __name__ == "__main__":
    main()
