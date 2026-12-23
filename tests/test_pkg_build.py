import json
import os
import plistlib
import shutil
import subprocess
import tempfile
import unittest

from tests import (
    make_fixture_telemetry,
    temporary_resources_json,
    validate_telemetry_schema,
)

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


class TestPkgBuild(unittest.TestCase):
    def test_build_fresh_pkg_and_verify_bundle(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env_dataset = os.environ.get("F1_TEST_DATASET")
            if env_dataset:
                dataset_path = os.path.abspath(env_dataset)
                self.assertTrue(
                    os.path.isfile(dataset_path),
                    f"F1_TEST_DATASET does not exist: {dataset_path}",
                )
                with open(dataset_path, "r", encoding="utf-8") as f:
                    dataset = json.load(f)
            else:
                dataset = make_fixture_telemetry()
                dataset_path = os.path.join(tmpdir, "e2e_fixture_2026.json")
                with open(dataset_path, "w", encoding="utf-8") as f:
                    json.dump(dataset, f)

            validate_telemetry_schema(dataset)

            pkg_path = os.path.join(tmpdir, "RaceReplay_E2E_Test.pkg")
            install_location = os.path.join(os.path.expanduser("~"), "Library", "Screen Savers")
            bundled_json_name = os.path.basename(dataset_path)

            env = os.environ.copy()
            env.setdefault("CLANG_MODULE_CACHE_PATH", os.path.join(tmpdir, "clang_module_cache"))

            with temporary_resources_json(REPO_ROOT, dataset_path, target_filename=bundled_json_name):
                cmd = [
                    "./build_fresh_pkg.sh",
                    "--product-name",
                    "RaceReplay E2E Test",
                    "--identifier",
                    "com.qubitabhay.f1.e2etest",
                    "--pkg-name",
                    pkg_path,
                    "--install-location",
                    install_location,
                    "--non-interactive",
                ]
                proc = subprocess.run(
                    cmd,
                    cwd=REPO_ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"build_fresh_pkg.sh failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
                )

            self.assertTrue(os.path.isfile(pkg_path), f"Expected .pkg at {pkg_path}")
            self.assertGreater(os.path.getsize(pkg_path), 0, "Built .pkg is empty")

            payload_proc = subprocess.run(
                ["pkgutil", "--payload-files", pkg_path],
                capture_output=True,
                text=True,
                check=True,
            )
            payload_lines = [line.strip() for line in payload_proc.stdout.splitlines() if line.strip()]
            payload_text = "\n".join(payload_lines)

            for expected_fragment in (
                "RaceReplay E2E Test.saver",
                "Info.plist",
                "MacOS/RaceReplay E2E Test",
                "TitilliumWeb-Bold.ttf",
                "TitilliumWeb-Regular.ttf",
                "TitilliumWeb-SemiBold.ttf",
                bundled_json_name,
            ):
                self.assertIn(
                    expected_fragment,
                    payload_text,
                    f"Missing '{expected_fragment}' in pkgutil --payload-files:\n{payload_text}",
                )

            expanded_dir = os.path.join(tmpdir, "expanded")
            subprocess.run(
                ["pkgutil", "--expand-full", pkg_path, expanded_dir],
                capture_output=True,
                text=True,
                check=True,
            )

            saver_path = os.path.join(expanded_dir, "Payload", "RaceReplay E2E Test.saver")
            self.assertTrue(
                os.path.isdir(saver_path),
                f"Expected expanded .saver at {saver_path}",
            )

            info_plist_path = os.path.join(saver_path, "Contents", "Info.plist")
            self.assertTrue(os.path.isfile(info_plist_path), f"Missing Info.plist at {info_plist_path}")

            lint_proc = subprocess.run(
                ["plutil", "-lint", info_plist_path],
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                lint_proc.returncode,
                0,
                f"plutil -lint failed:\n{lint_proc.stdout}\n{lint_proc.stderr}",
            )

            with open(info_plist_path, "rb") as f:
                plist_data = plistlib.load(f)

            principal_class = plist_data.get("NSPrincipalClass", "")
            self.assertTrue(
                principal_class.endswith(".F1"),
                f"Expected NSPrincipalClass to end with '.F1', got {principal_class!r}",
            )
            self.assertEqual(
                plist_data.get("CFBundleIdentifier"),
                "com.qubitabhay.f1.e2etest",
            )

            codesign_proc = subprocess.run(
                ["codesign", "--verify", "--deep", "--strict", saver_path],
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                codesign_proc.returncode,
                0,
                f"codesign verification failed:\n{codesign_proc.stdout}\n{codesign_proc.stderr}",
            )


if __name__ == "__main__":
    unittest.main()
