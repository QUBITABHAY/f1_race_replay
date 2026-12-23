import glob
import json
import os
import subprocess
import tempfile
import unittest

from tests import make_fixture_telemetry, temporary_resources_json

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SIM_SOURCE = os.path.join(REPO_ROOT, "tests", "ScreenSaverSim.swift")


class TestScreenSaverRuntime(unittest.TestCase):
    def test_screensaver_runtime_simulation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            sim_binary = os.path.join(tmpdir, "ScreenSaverSim")
            mod_cache = os.path.join(tmpdir, "swift_module_cache")
            os.makedirs(mod_cache, exist_ok=True)

            compile_proc = subprocess.run(
                [
                    "swiftc",
                    "-O",
                    "-module-cache-path",
                    mod_cache,
                    "-framework",
                    "AppKit",
                    "-framework",
                    "ScreenSaver",
                    SIM_SOURCE,
                    "-o",
                    sim_binary,
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                compile_proc.returncode,
                0,
                f"Failed to compile ScreenSaverSim.swift:\n{compile_proc.stdout}\n{compile_proc.stderr}",
            )

            env_pkg = os.environ.get("F1_TEST_PKG")
            if env_pkg:
                pkg_path = os.path.abspath(env_pkg)
                self.assertTrue(
                    os.path.isfile(pkg_path),
                    f"F1_TEST_PKG does not exist: {pkg_path}",
                )
            else:
                env_dataset = os.environ.get("F1_TEST_DATASET")
                if env_dataset:
                    dataset_path = os.path.abspath(env_dataset)
                    self.assertTrue(
                        os.path.isfile(dataset_path),
                        f"F1_TEST_DATASET does not exist: {dataset_path}",
                    )
                else:
                    dataset_path = os.path.join(tmpdir, "runtime_fixture_2026.json")
                    with open(dataset_path, "w", encoding="utf-8") as f:
                        json.dump(make_fixture_telemetry(), f)

                pkg_path = os.path.join(tmpdir, "RaceReplay_Runtime_Test.pkg")
                install_location = os.path.join(os.path.expanduser("~"), "Library", "Screen Savers")
                env = os.environ.copy()
                env.setdefault("CLANG_MODULE_CACHE_PATH", os.path.join(tmpdir, "clang_module_cache"))

                with temporary_resources_json(REPO_ROOT, dataset_path, target_filename=os.path.basename(dataset_path)):
                    build_proc = subprocess.run(
                        [
                            "./build_fresh_pkg.sh",
                            "--product-name",
                            "RaceReplay Runtime Test",
                            "--identifier",
                            "com.qubitabhay.f1.runtimetest",
                            "--pkg-name",
                            pkg_path,
                            "--install-location",
                            install_location,
                            "--non-interactive",
                        ],
                        cwd=REPO_ROOT,
                        env=env,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(
                        build_proc.returncode,
                        0,
                        f"build_fresh_pkg.sh failed:\n{build_proc.stdout}\n{build_proc.stderr}",
                    )

            expanded_dir = os.path.join(tmpdir, "expanded")
            subprocess.run(
                ["pkgutil", "--expand-full", pkg_path, expanded_dir],
                capture_output=True,
                text=True,
                check=True,
            )

            saver_candidates = sorted(glob.glob(os.path.join(expanded_dir, "Payload", "*.saver")))
            if not saver_candidates:
                saver_candidates = sorted(glob.glob(os.path.join(expanded_dir, "**", "Payload", "*.saver"), recursive=True))
            self.assertTrue(
                saver_candidates,
                f"No .saver bundle found under {expanded_dir}/Payload",
            )
            saver_path = saver_candidates[0]

            sim_proc = subprocess.run(
                [sim_binary, saver_path, "--frames", "120"],
                cwd=tmpdir,
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                sim_proc.returncode,
                0,
                f"ScreenSaverSim failed (rc={sim_proc.returncode}):\nSTDOUT:\n{sim_proc.stdout}\nSTDERR:\n{sim_proc.stderr}",
            )
            self.assertIn("ScreenSaverSim PASS:", sim_proc.stdout)


if __name__ == "__main__":
    unittest.main()
