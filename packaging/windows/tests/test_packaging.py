# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

PACKAGING = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGING))
import dependencies
import stage


class ArchiveSafety(unittest.TestCase):
    def archive(self, directory, name, link=False):
        path = Path(directory) / "test.tar.gz"
        with tarfile.open(path, "w:gz") as archive:
            member = tarfile.TarInfo(name)
            member.mode = 0o755
            if link:
                member.type = tarfile.SYMTYPE
                member.linkname = "../escape"
                archive.addfile(member)
            else:
                member.size = 5
                archive.addfile(member, io.BytesIO(b"hello"))
        return path

    def test_regular_file_and_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = self.archive(directory, "root/autogen.sh")
            out = Path(directory) / "out"
            dependencies.safe_extract(archive, out, strip_root=True)
            self.assertEqual((out / "autogen.sh").read_text(), "hello")
            if sys.platform != "win32":
                self.assertTrue((out / "autogen.sh").stat().st_mode & 0o111)

    def test_reject_traversal_and_windows_paths(self):
        for name in ("../../escape", "/escape", "root/../escape", "C:/escape", "root\\escape"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                with self.assertRaises(ValueError):
                    dependencies.safe_extract(self.archive(directory, name), Path(directory) / "out")
                self.assertFalse((Path(directory) / "escape").exists())

    def test_reject_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                dependencies.safe_extract(self.archive(directory, "root/link", True), Path(directory) / "out")

    def test_cache_corruption_not_silently_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input"
            path.write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                dependencies.fetch("https://example.invalid/input", "0" * 64, path)
            self.assertEqual(path.read_bytes(), b"corrupt")

    def test_verified_cache_needs_no_network(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input"
            path.write_bytes(b"ok")
            self.assertEqual(dependencies.fetch("https://example.invalid", hashlib.sha256(b"ok").hexdigest(), path), path)

    def test_lock_and_requirements_agree(self):
        lock = json.loads((PACKAGING / "dependencies.lock.json").read_text())
        requirements = (PACKAGING / "requirements-build.txt").read_text()
        for package in lock["python_packages"]:
            self.assertIn(f'{package["name"]}=={package["version"]} --hash=sha256:{package["wheel_sha256"]}', requirements)
        self.assertEqual(lock["rnnoise_commit"], "904a876dce1f9ab8860c0a5000ed151f9f6eef58")
        for artifact in lock["artifacts"]:
            self.assertRegex(artifact["sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(artifact["url"].startswith("https://"))

    def test_stage_known_system_libraries_only(self):
        self.assertIn("kernel32.dll", stage.SYSTEM)
        self.assertNotIn("msys-2.0.dll", stage.SYSTEM)
        self.assertNotIn("rnnoise.dll", stage.SYSTEM)

    def test_dependency_resolver_rejects_msys_and_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            binary = base / "engine.exe"
            binary.write_bytes(b"fixture")
            for dll in ("msys-2.0.dll", "unknown-third-party.dll", "../escape.dll"):
                with self.subTest(dll=dll), patch.object(stage, "imports", return_value=[dll]):
                    with self.assertRaises(ValueError):
                        stage.copy_closure(binary, base, base / "msys", set())

    def test_dependency_resolver_copies_native_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            msys = base / "msys"
            (msys / "ucrt64/bin").mkdir(parents=True)
            (msys / "ucrt64/bin/libgcc_s_seh-1.dll").write_bytes(b"runtime")
            binary = base / "engine.exe"
            binary.write_bytes(b"fixture")
            with patch.object(stage, "imports", side_effect=[["KERNEL32.dll", "libgcc_s_seh-1.dll"], ["ucrtbase.dll"]]):
                stage.copy_closure(binary, base, msys, set())
            self.assertEqual((base / "libgcc_s_seh-1.dll").read_bytes(), b"runtime")

    def test_linux_baseline_is_not_packaging_input(self):
        workflow = (PACKAGING.parents[1] / ".github/workflows/windows.yml").read_text()
        self.assertNotIn("contents: write", workflow)
        self.assertNotIn("tags:", workflow)
        self.assertNotIn("gh release", workflow)

    def test_model_distribution_is_default_off_for_every_upload(self):
        workflow = (PACKAGING.parents[1] / ".github/workflows/windows.yml").read_text()
        # Fail if any new upload-artifact step escapes the default-off guard.
        steps = workflow.split('      - ')
        uploads = [step for step in steps if 'uses: actions/upload-artifact@' in step]
        self.assertEqual(len(uploads), 1)
        for step in uploads:
            self.assertIn("hashFiles('packaging/windows/DISTRIBUTION_APPROVED') != ''", step)
            self.assertIn('vars.NVCLEAN_WINDOWS_DISTRIBUTION_APPROVED ==', step)
            self.assertIn('dist/nvclean-1.4.0-windows-x64-source.zip', step)
        self.assertIn("hashFiles('packaging/windows/DISTRIBUTION_APPROVED') == ''", workflow)
        self.assertIn("vars.NVCLEAN_WINDOWS_DISTRIBUTION_APPROVED != 'true'", workflow)
        self.assertIn('gate de licenciamento', workflow)
        self.assertIn('GITHUB_STEP_SUMMARY', workflow)
        self.assertNotIn('uses: actions/cache@', workflow)
        self.assertNotIn('gh release', workflow)


if __name__ == "__main__":
    unittest.main()
