"""Run the launcher's dependency bootstrap under Windows PowerShell 5.1."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(shutil.which("powershell.exe"), "requires Windows PowerShell")
class StartupPythonDependenciesTests(unittest.TestCase):
    def run_bootstrap(self, install_exit_code: int) -> subprocess.CompletedProcess:
        root = Path(__file__).resolve().parents[2]
        launcher = (root / "scripts/start-ailearning.ps1").read_text(encoding="utf-8-sig")
        bootstrap = launcher.split("& $Python -c ", 1)[1].split('Write-Host "[2/4]', 1)[0]
        python_path = str(Path(sys.executable)).replace("'", "''")
        # Exercise the real Python probe without installed site packages. Only
        # pip is substituted, so this regression test never downloads packages.
        script = f"""
$ErrorActionPreference = 'Stop'
function Invoke-TestPython {{
    if ($args[0] -eq '-c') {{
        & '{python_path}' -I -S @args
        $global:LASTEXITCODE = $LASTEXITCODE
    }} elseif ($args[0] -eq '-m' -and $args[1] -eq 'pip') {{
        Write-Output 'INSTALL_ATTEMPTED'
        $global:LASTEXITCODE = {install_exit_code}
    }} else {{
        throw 'Unexpected Python command'
    }}
}}
$Python = 'Invoke-TestPython'
& $Python -c {bootstrap}
Write-Output 'BOOTSTRAP_COMPLETED'
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bootstrap.ps1"
            path.write_text(script, encoding="utf-8-sig")
            return subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=30,
                cwd=root,
            )

    def test_missing_dependencies_reach_installation(self):
        result = self.run_bootstrap(0)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("INSTALL_ATTEMPTED", result.stdout)
        self.assertIn("BOOTSTRAP_COMPLETED", result.stdout)

    def test_failed_installation_stops_bootstrap(self):
        result = self.run_bootstrap(1)
        self.assertIn("INSTALL_ATTEMPTED", result.stdout, result.stderr)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("BOOTSTRAP_COMPLETED", result.stdout)


if __name__ == "__main__":
    unittest.main()
