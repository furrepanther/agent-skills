import subprocess
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
LAUNCHER = SCRIPT_DIR / "agent-mail"
PREFLIGHT = SCRIPT_DIR / "verify-agent-mail.sh"


class AgentMailLauncherTests(unittest.TestCase):
    def test_datacube_preflight_reports_canonical_runtime_paths(self):
        completed = subprocess.run(
            [str(PREFLIGHT)],
            cwd=SCRIPT_DIR,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout)
        self.assertEqual(
            completed.stdout.splitlines(),
            [
                "agent_mail_python=/home/antigravity/.venvs/agent-mail/bin/python",
                "agent_mail_source=/mnt/linuxdata/Github/mcp_agent_mail/src",
            ],
        )

    def test_launcher_rejects_case_variant_home_before_cli_execution(self):
        source = LAUNCHER.read_text(encoding="utf-8")
        guard_call = source.index('reject_noncanonical_antigravity_component "$python_bin"')
        executable_check = source.index('if [[ -z "$python_bin" || ! -x "$python_bin" ]]')
        self.assertLess(guard_call, executable_check)
        self.assertIn('reject_noncanonical_antigravity_component "$source_root"', source)
        self.assertIn(
            '/home/antigravity/.venvs/agent-mail/bin/python',
            source,
        )
        self.assertNotIn('/home/Antigravity', source)


if __name__ == "__main__":
    unittest.main()
