from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent_mail_ops_common as module


class AgentMailOpsCommonTests(unittest.TestCase):
    def test_common_mcp_library_defaults_to_lowercase_home(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(module._scripts_lib_path(), Path("/home/antigravity/scripts/lib"))

    def test_common_mcp_library_rejects_noncanonical_home_case(self) -> None:
        stale_path = "/home/" + chr(65) + "ntigravity/scripts/lib"
        with mock.patch.dict(os.environ, {"ANTIGRAVITY_COMMON_MCP_LIB": stale_path}):
            with self.assertRaisesRegex(module.AgentMailOpsError, "noncanonical"):
                module._scripts_lib_path()

    def test_primus_identity_candidates_do_not_fall_back_to_home_tree(self) -> None:
        candidates = module.identity_env_candidates("primus")
        self.assertTrue(candidates)
        self.assertTrue(all(str(path).startswith("/usr/production/runtime/") for path in candidates))

    def test_explicit_identity_path_rejects_noncanonical_home_case(self) -> None:
        stale_path = "/home/" + chr(65) + "ntigravity/runtime/identity.env"
        with self.assertRaisesRegex(module.AgentMailOpsError, "noncanonical"):
            module.identity_env_path(stale_path, "datacube")

    def _identity_file(self, project: str, agent: str) -> Path:
        tmp = tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False)
        tmp.write(
            "\n".join(
                (
                    f'export AGENT_MAIL_PROJECT="{project}"',
                    f'export AGENT_MAIL_AGENT="{agent}"',
                    'export AGENT_MAIL_REGISTRATION_TOKEN="test-token"',
                    'export AGENT_MAIL_URL="http://127.0.0.1:8766/api/"',
                )
            )
        )
        tmp.close()
        path = Path(tmp.name)
        path.chmod(0o600)
        return path

    def test_datacube_requires_lowercase_project_and_purplecanyon(self) -> None:
        path = self._identity_file("/home/antigravity", "PurpleCanyon")
        self.addCleanup(path.unlink, missing_ok=True)
        identity = module.load_identity(str(path), "datacube")
        self.assertEqual(identity["project_key"], "/home/antigravity")
        self.assertEqual(identity["agent_name"], "PurpleCanyon")

        stale_path = "/home/" + chr(65) + "ntigravity"
        stale = self._identity_file(stale_path, "PurpleCanyon")
        self.addCleanup(stale.unlink, missing_ok=True)
        with self.assertRaisesRegex(module.AgentMailOpsError, "project must be /home/antigravity"):
            module.load_identity(str(stale), "datacube")

    def test_primus_requires_lowercase_project_and_rosestone(self) -> None:
        path = self._identity_file("/home/antigravity", "RoseStone")
        self.addCleanup(path.unlink, missing_ok=True)
        identity = module.load_identity(str(path), "primus")
        self.assertEqual(identity["project_key"], "/home/antigravity")
        self.assertEqual(identity["agent_name"], "RoseStone")


if __name__ == "__main__":
    unittest.main()
