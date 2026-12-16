import os
import subprocess
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
LAUNCHER = SCRIPT_DIR / "agent-mail"
PREFLIGHT = SCRIPT_DIR / "verify-agent-mail.sh"


class AgentMailLauncherTests(unittest.TestCase):
    def test_launcher_defaults_to_canonical_lowercase_runtime_paths(self):
        source = LAUNCHER.read_text(encoding="utf-8")
        self.assertIn('canonical_home="/home/antigravity"', source)
        self.assertIn('canonical_python="$canonical_home/.venvs/agent-mail/bin/python"', source)
        self.assertIn('canonical_source_root="$canonical_home/agent-mail-runtime/mcp_agent_mail/src"', source)
        self.assertIn(
            'if [[ "$python_bin" != "$canonical_python" || "$source_root" != "$canonical_source_root" ]]',
            source,
        )

    def test_launcher_rejects_uppercase_home_override(self):
        completed = subprocess.run(
            [str(LAUNCHER), "--verify"],
            cwd=SCRIPT_DIR,
            env={
                **os.environ,
                "ANTIGRAVITY_AGENT_MAIL_PYTHON_BIN": "/home/Antigravity/.venvs/agent-mail/bin/python",
            },
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        self.assertEqual(completed.returncode, 78, completed.stdout)
        self.assertIn("does not match the canonical lowercase runtime paths", completed.stdout)

    def test_launcher_rejects_case_variant_home_before_cli_execution(self):
        source = LAUNCHER.read_text(encoding="utf-8")
        guard_call = source.index('reject_noncanonical_antigravity_component "$python_bin"')
        executable_check = source.index('if [[ -z "$python_bin" || ! -x "$python_bin" ]]')
        self.assertLess(guard_call, executable_check)
        self.assertIn('reject_noncanonical_antigravity_component "$source_root"', source)
        self.assertIn('canonical_python="$canonical_home/.venvs/agent-mail/bin/python"', source)
        self.assertIn('canonical_source_root="$canonical_home/agent-mail-runtime/mcp_agent_mail/src"', source)
        self.assertNotIn('/home/Antigravity', source)

    def test_skill_documents_the_same_canonical_runtime_paths(self):
        skill = (SCRIPT_DIR.parent / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("/home/antigravity/agent-mail-runtime/mcp_agent_mail/src", skill)
        self.assertIn(
            "/home/antigravity/runtime/mcp_agent_mail.purplecanyon.identity.env",
            skill,
        )

    def test_required_preflight_delegates_to_launcher_and_rejects_uppercase_override(self):
        completed = subprocess.run(
            [str(PREFLIGHT)],
            cwd=SCRIPT_DIR,
            env={
                **os.environ,
                "ANTIGRAVITY_AGENT_MAIL_PYTHON_BIN": "/home/Antigravity/.venvs/agent-mail/bin/python",
            },
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        self.assertEqual(completed.returncode, 78, completed.stdout)
        self.assertIn(
            "Agent Mail launcher override does not match the canonical lowercase runtime paths",
            completed.stdout,
        )


if __name__ == "__main__":
    unittest.main()
