# SPDX-License-Identifier: GPL-3.0-or-later
"""Execute producer normalization and consumer prep with directory fixtures.

DLL bytes/imports are synthetic. No native executable or DLL runs here.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PACKAGING = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGING))
import stage


class RuntimeLayout(unittest.TestCase):
    @unittest.skipIf(os.name == 'nt', 'POSIX producer probe; Windows build runs UCRT64 bash')
    def test_producer_to_consumer_with_transitive_runtime_before_tests(self):
        with tempfile.TemporaryDirectory(prefix="nvclean O'Neil ") as directory:
            root = Path(directory)
            prefix = root / 'rnnoise-prefix'
            (prefix / 'bin').mkdir(parents=True)
            original = b'EXAMPLE versioned Libtool DLL fixture'
            (prefix / 'bin/librnnoise-0.dll').write_bytes(original)
            subprocess.run(['bash',str(PACKAGING / 'normalize-rnnoise.sh'),str(prefix)],check=True)
            self.assertEqual((prefix / 'native/rnnoise.dll').read_bytes(),original)
            self.assertFalse((prefix / 'bin/rnnoise.dll').exists())
            consumer = root / 'engine-runtime'
            consumer.mkdir()
            (consumer / 'nvclean-engine.exe').write_bytes(b'EXAMPLE engine fixture')
            msys = root / 'msys'
            (msys / 'ucrt64/bin').mkdir(parents=True)
            (msys / 'ucrt64/bin/libgcc_s_seh-1.dll').write_bytes(b'EXAMPLE transitive runtime')
            def imports(binary, _):
                return ['libgcc_s_seh-1.dll'] if binary.name == 'rnnoise.dll' else ['KERNEL32.dll']
            with patch.object(stage,'imports',side_effect=imports):
                dll = stage.prepare_engine_runtime(prefix,consumer,msys)
            self.assertEqual(dll,consumer / 'native/rnnoise.dll')
            self.assertEqual(dll.read_bytes(),original)
            self.assertEqual((consumer / 'native/libgcc_s_seh-1.dll').read_bytes(),b'EXAMPLE transitive runtime')

    def test_missing_normalized_producer_fails_even_with_versioned_dll(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'prefix/bin').mkdir(parents=True)
            (root / 'prefix/bin/librnnoise-0.dll').write_bytes(b'EXAMPLE')
            with self.assertRaises(ValueError):
                stage.prepare_engine_runtime(root/'prefix',root/'engine',root/'msys')

    def test_build_prepares_native_runtime_before_ctest(self):
        build = (PACKAGING/'build.ps1').read_text()
        self.assertLess(build.index("'--engine-directory'"),build.index("/ctest.exe"))


if __name__ == '__main__':
    unittest.main()
