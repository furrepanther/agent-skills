from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPT = Path(__file__).with_name("agent_mail_auth.py")
SPEC = importlib.util.spec_from_file_location("agent_mail_auth", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class FakeResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None


class AgentMailAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        host_patch = mock.patch.object(MODULE.socket, "gethostname", return_value="testhost")
        host_patch.start()
        self.addCleanup(host_patch.stop)

    def test_identity_loads_without_emitting_token(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            identity_path = Path(directory) / "identity.env"
            identity_path.write_text(
                "\n".join(
                    (
                        'export AGENT_MAIL_PROJECT="/tmp/project"',
                        'export AGENT_MAIL_AGENT="BlueLake"',
                        'export AGENT_MAIL_REGISTRATION_TOKEN="secret-token"',
                        'export AGENT_MAIL_URL="http://127.0.0.1:8766/api/"',
                    )
                ),
                encoding="utf-8",
            )
            identity_path.chmod(0o660)
            identity = MODULE._load_identity(identity_path)
        self.assertEqual(identity["AGENT_MAIL_AGENT"], "BlueLake")
        self.assertEqual(identity["_token"], "secret-token")

    def test_non_loopback_endpoint_is_rejected(self) -> None:
        with self.assertRaises(MODULE.AgentMailAuthError):
            MODULE._require_loopback_api("https://example.invalid/api/")

    def test_inbox_accepts_an_incremental_timestamp(self) -> None:
        args = MODULE._parse_args(["inbox", "--since", "2026-11-02T16:00:00+00:00"])
        self.assertEqual(args.since_ts, "2026-11-02T16:00:00+00:00")

    def test_inbox_requires_both_keyset_cursor_fields(self) -> None:
        args = MODULE._parse_args(
            ["inbox", "--before-ts", "2026-11-02T16:00:00+00:00", "--before-id", "12026", "--unread-only"]
        )
        self.assertEqual(args.before_ts, "2026-11-02T16:00:00+00:00")
        self.assertEqual(args.before_id, 12026)
        self.assertTrue(args.unread_only)
        with self.assertRaises(SystemExit):
            MODULE._parse_args(["inbox", "--before-id", "12026"])

    def test_agents_uses_the_active_project_slug(self) -> None:
        self.assertEqual(MODULE._parse_args(["agents"]).operation, "agents")
        self.assertEqual(MODULE._project_slug("/home/antigravity"), "home-antigravity")
        legacy_case = "/home/" + chr(65) + "ntigravity"
        self.assertEqual(MODULE._project_slug(legacy_case), "home-antigravity")

    def test_datacube_identity_path_defaults_to_purplecanyon_file(self) -> None:
        with mock.patch.dict(MODULE.os.environ, {}, clear=True):
            with mock.patch.object(MODULE.socket, "gethostname", return_value="datacube"):
                self.assertEqual(
                    MODULE._identity_path(),
                    Path("/home/antigravity/runtime/mcp_agent_mail.purplecanyon.identity.env"),
                )

    def test_datacube_identity_path_rejects_alternate_identity_file(self) -> None:
        with mock.patch.object(MODULE.socket, "gethostname", return_value="datacube"):
            with mock.patch.dict(
                MODULE.os.environ,
                {"ANTIGRAVITY_AGENT_MAIL_IDENTITY_ENV": "/tmp/alternate.identity.env"},
                clear=True,
            ):
                with self.assertRaisesRegex(
                    MODULE.AgentMailAuthError,
                    "canonical PurpleCanyon identity file",
                ):
                    MODULE._identity_path()

    def test_datacube_identity_path_accepts_only_explicit_canonical_file(self) -> None:
        canonical = "/home/antigravity/runtime/mcp_agent_mail.purplecanyon.identity.env"
        with mock.patch.object(MODULE.socket, "gethostname", return_value="datacube"):
            with mock.patch.dict(
                MODULE.os.environ,
                {"ANTIGRAVITY_AGENT_MAIL_IDENTITY_ENV": canonical},
                clear=True,
            ):
                self.assertEqual(MODULE._identity_path(), Path(canonical))

    def test_datacube_identity_path_rejects_case_variant_without_realpath_normalization(self) -> None:
        noncanonical = "/home/Antigravity/runtime/mcp_agent_mail.purplecanyon.identity.env"
        with mock.patch.object(MODULE.socket, "gethostname", return_value="datacube"):
            with mock.patch.dict(
                MODULE.os.environ,
                {"ANTIGRAVITY_AGENT_MAIL_IDENTITY_ENV": noncanonical},
                clear=True,
            ):
                with self.assertRaisesRegex(MODULE.AgentMailAuthError, "refusing an alternate identity path"):
                    MODULE._identity_path()

    def test_noncanonical_identity_home_is_rejected(self) -> None:
        stale_home = "/home/" + chr(65) + "ntigravity/.codex/identity.env"
        with mock.patch.dict(MODULE.os.environ, {"ANTIGRAVITY_AGENT_MAIL_IDENTITY_ENV": stale_home}):
            with self.assertRaisesRegex(MODULE.AgentMailAuthError, "noncanonical"):
                MODULE._identity_path()

    def test_datacube_identity_requires_canonical_project_and_agent(self) -> None:
        with mock.patch.object(MODULE.socket, "gethostname", return_value="datacube"):
            MODULE._validate_host_identity(
                {"AGENT_MAIL_PROJECT": "/home/antigravity", "AGENT_MAIL_AGENT": "PurpleCanyon"}
            )
            stale_home = "/home/" + chr(65) + "ntigravity"
            with self.assertRaisesRegex(MODULE.AgentMailAuthError, "project mismatch"):
                MODULE._validate_host_identity(
                    {"AGENT_MAIL_PROJECT": stale_home, "AGENT_MAIL_AGENT": "PurpleCanyon"}
                )
            with self.assertRaisesRegex(MODULE.AgentMailAuthError, "sender mismatch"):
                MODULE._validate_host_identity(
                    {"AGENT_MAIL_PROJECT": "/home/antigravity", "AGENT_MAIL_AGENT": "GreenStone"}
                )

    def test_primus_identity_requires_canonical_project_and_agent(self) -> None:
        with mock.patch.object(MODULE.socket, "gethostname", return_value="primus-wsl"):
            legacy_case = "/home/" + chr(65) + "ntigravity"
            MODULE._validate_host_identity(
                {"AGENT_MAIL_PROJECT": "/home/antigravity", "AGENT_MAIL_AGENT": "RoseStone"}
            )
            with self.assertRaisesRegex(MODULE.AgentMailAuthError, "project mismatch"):
                MODULE._validate_host_identity(
                    {"AGENT_MAIL_PROJECT": legacy_case, "AGENT_MAIL_AGENT": "RoseStone"}
                )
            with self.assertRaisesRegex(MODULE.AgentMailAuthError, "sender mismatch"):
                MODULE._validate_host_identity(
                    {"AGENT_MAIL_PROJECT": "/home/antigravity", "AGENT_MAIL_AGENT": "SwiftCat"}
                )

    def test_project_mismatch_fails_before_any_inbox_request(self) -> None:
        identity = {
            "AGENT_MAIL_PROJECT": "/home/Antigravity",
            "AGENT_MAIL_AGENT": "PurpleCanyon",
            "AGENT_MAIL_URL": "http://127.0.0.1:8766/api/",
            "_token": "secret-token",
        }
        with mock.patch.object(MODULE, "_identity_path", return_value=Path("/tmp/identity.env")):
            with mock.patch.object(MODULE, "_load_identity", return_value=identity):
                with mock.patch.object(MODULE.socket, "gethostname", return_value="datacube"):
                    with mock.patch.object(MODULE, "_call_tool") as call_tool:
                        with mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
                            self.assertEqual(MODULE.main(["inbox"]), 2)
        call_tool.assert_not_called()
        self.assertIn("project mismatch", stderr.getvalue())

    def test_contacts_is_a_read_only_operation(self) -> None:
        self.assertEqual(MODULE._parse_args(["contacts"]).operation, "contacts")

    def test_contact_request_parses_a_bounded_explicit_request(self) -> None:
        args = MODULE._parse_args(
            [
                "contact-request",
                "--to",
                "RoseStone",
                "--reason-file",
                "/tmp/contact.md",
                "--ttl-seconds",
                "3600",
            ]
        )
        self.assertEqual(args.to, "RoseStone")
        self.assertEqual(args.ttl_seconds, 3600)

    def test_contact_respond_requires_an_explicit_decision(self) -> None:
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit):
                MODULE._parse_args(["contact-respond", "--from", "TealEagle"])
        accepted = MODULE._parse_args(
            ["contact-respond", "--from", "TealEagle", "--accept", "--ttl-seconds", "3600"]
        )
        denied = MODULE._parse_args(
            ["contact-respond", "--from", "TealEagle", "--deny"]
        )
        self.assertTrue(accepted.accept)
        self.assertEqual(accepted.ttl_seconds, 3600)
        self.assertFalse(denied.accept)

    def test_reply_requires_an_explicit_peer_recipient(self) -> None:
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit):
                MODULE._parse_args(
                    ["reply", "--message-id", "12026", "--body-file", "/tmp/reply.md"]
                )
        args = MODULE._parse_args(
            [
                "reply",
                "--message-id",
                "12026",
                "--to",
                "TealEagle",
                "--body-file",
                "/tmp/reply.md",
            ]
        )
        self.assertEqual(args.to, ["TealEagle"])

    def test_send_parses_only_explicit_validated_recipients(self) -> None:
        args = MODULE._parse_args(
            [
                "send",
                "--to",
                "Primus",
                "--to",
                "Primus",
                "--subject",
                "Router residency check",
                "--body-file",
                "/tmp/request.md",
                "--importance",
                "high",
                "--ack-required",
                "--topic",
                "memory-fabric",
            ]
        )
        self.assertEqual(args.to, ["Primus", "Primus"])
        self.assertEqual(args.importance, "high")
        self.assertTrue(args.ack_required)
        self.assertEqual(args.topic, "memory-fabric")

    def test_send_rejects_whitespace_recipient_and_multiline_subject(self) -> None:
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit):
                MODULE._parse_args(
                    ["send", "--to", "not a name", "--subject", "valid", "--body-file", "/tmp/request.md"]
                )
            with self.assertRaises(SystemExit):
                MODULE._parse_args(
                    ["send", "--to", "Primus", "--subject", "invalid\nsubject", "--body-file", "/tmp/request.md"]
                )

    def test_explicit_peer_recipients_rejects_the_caller(self) -> None:
        with self.assertRaisesRegex(MODULE.AgentMailAuthError, "self-addressed"):
            MODULE._explicit_peer_recipients(["Datacube"], "datacube")
        self.assertEqual(
            MODULE._explicit_peer_recipients(["TealEagle", "TealEagle"], "Datacube"),
            ["TealEagle"],
        )

    @mock.patch.object(MODULE.request, "urlopen")
    def test_inbox_request_keeps_token_in_body_and_redacts_output(self, mocked_urlopen: mock.Mock) -> None:
        mocked_urlopen.return_value = FakeResponse(
            {"jsonrpc": "2.0", "result": {"structuredContent": {"token": "server-token", "count": 1}}}
        )
        identity = {
            "AGENT_MAIL_URL": "http://127.0.0.1:8766/api/",
            "_token": "secret-token",
        }
        result = MODULE._call_tool(
            identity,
            "fetch_inbox",
            {
                "registration_token": identity["_token"],
                "before_ts": "2026-11-02T16:00:00+00:00",
                "before_id": 12026,
                "unread_only": True,
            },
        )
        request_body = mocked_urlopen.call_args.args[0].data.decode("utf-8")
        self.assertIn("secret-token", request_body)
        request_payload = json.loads(request_body)
        arguments = request_payload["params"]["arguments"]
        self.assertEqual(arguments["before_ts"], "2026-11-02T16:00:00+00:00")
        self.assertEqual(arguments["before_id"], 12026)
        self.assertTrue(arguments["unread_only"])
        self.assertEqual(MODULE._redact(result)["token"], "[redacted]")
        self.assertEqual(MODULE._redact("reply secret-token", ("secret-token",)), "reply [redacted]")

    def test_tool_error_exposes_only_sanitized_detail(self) -> None:
        payload = {
            "result": {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": "recipient Primus rejected token=secret-token",
                    }
                ],
            }
        }
        with self.assertRaisesRegex(MODULE.AgentMailAuthError, "recipient Primus rejected token=\\[redacted\\]"):
            MODULE._tool_result(payload, secrets=("secret-token",))

    @mock.patch.object(MODULE.request, "urlopen")
    def test_each_request_uses_a_fresh_json_rpc_id(self, mocked_urlopen: mock.Mock) -> None:
        mocked_urlopen.return_value = FakeResponse(
            {"jsonrpc": "2.0", "result": {"structuredContent": {"count": 0}}}
        )
        identity = {
            "AGENT_MAIL_URL": "http://127.0.0.1:8766/api/",
            "_token": "secret-token",
        }
        MODULE._call_tool(identity, "fetch_inbox", {"registration_token": identity["_token"]})
        MODULE._call_tool(identity, "fetch_inbox", {"registration_token": identity["_token"]})
        first_payload = json.loads(mocked_urlopen.call_args_list[0].args[0].data.decode("utf-8"))
        second_payload = json.loads(mocked_urlopen.call_args_list[1].args[0].data.decode("utf-8"))
        self.assertNotEqual(first_payload["id"], second_payload["id"])
        self.assertTrue(first_payload["id"].startswith("agent-mail-managed-cli-"))

    @mock.patch.object(MODULE.request, "urlopen")
    def test_agents_resource_request_uses_a_local_resource_uri(self, mocked_urlopen: mock.Mock) -> None:
        mocked_urlopen.return_value = FakeResponse(
            {
                "jsonrpc": "2.0",
                "result": {
                    "contents": [
                        {
                            "uri": "resource://agents/home-antigravity",
                            "mimeType": "application/json",
                            "text": '{"agents":[{"name":"PrimusRunner"}]}',
                        }
                    ]
                },
            }
        )
        identity = {
            "AGENT_MAIL_URL": "http://127.0.0.1:8766/api/",
            "_token": "secret-token",
        }
        result = MODULE._call_resource(identity, "resource://agents/home-antigravity")
        request_payload = json.loads(mocked_urlopen.call_args.args[0].data.decode("utf-8"))
        self.assertEqual(request_payload["method"], "resources/read")
        self.assertEqual(request_payload["params"]["uri"], "resource://agents/home-antigravity")
        self.assertEqual(result["agents"], [{"name": "PrimusRunner"}])

    @mock.patch.object(MODULE, "_call_tool")
    @mock.patch.object(MODULE, "_load_identity")
    @mock.patch.object(MODULE, "_identity_path")
    def test_send_uses_managed_identity_and_disables_auto_contact(
        self,
        _identity_path: mock.Mock,
        load_identity: mock.Mock,
        call_tool: mock.Mock,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            body_path = Path(directory) / "request.md"
            body_path.write_text("Please inspect the router.\n", encoding="utf-8")
            load_identity.return_value = {
                "AGENT_MAIL_PROJECT": "/tmp/project",
                "AGENT_MAIL_AGENT": "Datacube",
                "AGENT_MAIL_URL": "http://127.0.0.1:8766/api/",
                "_token": "secret-token",
            }
            call_tool.return_value = {"count": 1}
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                with mock.patch.object(
                    sys,
                    "argv",
                    [
                        "agent_mail_auth.py",
                        "send",
                        "--to",
                        "Primus",
                        "--to",
                        "Primus",
                        "--subject",
                        "Router residency check",
                        "--body-file",
                        str(body_path),
                        "--importance",
                        "high",
                        "--ack-required",
                    ],
                ):
                    self.assertEqual(MODULE.main(), 0)

        tool_name, arguments = call_tool.call_args.args[1:]
        self.assertEqual(tool_name, "send_message")
        self.assertEqual(arguments["sender_token"], "secret-token")
        self.assertEqual(arguments["to"], ["Primus"])
        self.assertEqual(arguments["importance"], "high")
        self.assertTrue(arguments["ack_required"])
        self.assertFalse(arguments["auto_contact_if_blocked"])

    @mock.patch.object(MODULE, "_call_tool")
    @mock.patch.object(MODULE, "_load_identity")
    @mock.patch.object(MODULE, "_identity_path")
    def test_reply_uses_an_explicit_peer_recipient(
        self,
        _identity_path: mock.Mock,
        load_identity: mock.Mock,
        call_tool: mock.Mock,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            body_path = Path(directory) / "reply.md"
            body_path.write_text("Please return the review result.\n", encoding="utf-8")
            load_identity.return_value = {
                "AGENT_MAIL_PROJECT": "/tmp/project",
                "AGENT_MAIL_AGENT": "Datacube",
                "AGENT_MAIL_URL": "http://127.0.0.1:8766/api/",
                "_token": "secret-token",
            }
            call_tool.return_value = {"count": 1}
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                with mock.patch.object(
                    sys,
                    "argv",
                    [
                        "agent_mail_auth.py",
                        "reply",
                        "--message-id",
                        "12026",
                        "--to",
                        "TealEagle",
                        "--body-file",
                        str(body_path),
                    ],
                ):
                    self.assertEqual(MODULE.main(), 0)

        tool_name, arguments = call_tool.call_args.args[1:]
        self.assertEqual(tool_name, "reply_message")
        self.assertEqual(arguments["to"], ["TealEagle"])
        self.assertEqual(arguments["message_id"], 12026)

    @mock.patch.object(MODULE, "_call_tool")
    @mock.patch.object(MODULE, "_load_identity")
    @mock.patch.object(MODULE, "_identity_path")
    def test_contact_request_never_auto_registers_or_accepts(
        self,
        _identity_path: mock.Mock,
        load_identity: mock.Mock,
        call_tool: mock.Mock,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            reason_path = Path(directory) / "contact.md"
            reason_path.write_text("Coordinate a local-only router diagnosis.\n", encoding="utf-8")
            load_identity.return_value = {
                "AGENT_MAIL_PROJECT": "/tmp/project",
                "AGENT_MAIL_AGENT": "Datacube",
                "AGENT_MAIL_URL": "http://127.0.0.1:8766/api/",
                "_token": "secret-token",
            }
            call_tool.return_value = {"status": "pending"}
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                with mock.patch.object(
                    sys,
                    "argv",
                    [
                        "agent_mail_auth.py",
                        "contact-request",
                        "--to",
                        "RoseStone",
                        "--reason-file",
                        str(reason_path),
                    ],
                ):
                    self.assertEqual(MODULE.main(), 0)

        tool_name, arguments = call_tool.call_args.args[1:]
        self.assertEqual(tool_name, "request_contact")
        self.assertEqual(arguments["to_agent"], "RoseStone")
        self.assertEqual(arguments["registration_token"], "secret-token")
        self.assertFalse(arguments["register_if_missing"])

    @mock.patch.object(MODULE, "_call_tool")
    @mock.patch.object(MODULE, "_load_identity")
    @mock.patch.object(MODULE, "_identity_path")
    def test_contact_respond_uses_the_managed_receiving_identity(
        self,
        _identity_path: mock.Mock,
        load_identity: mock.Mock,
        call_tool: mock.Mock,
    ) -> None:
        load_identity.return_value = {
            "AGENT_MAIL_PROJECT": "/tmp/project",
            "AGENT_MAIL_AGENT": "Datacube",
            "AGENT_MAIL_URL": "http://127.0.0.1:8766/api/",
            "_token": "secret-token",
        }
        call_tool.return_value = {"approved": True}
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            with mock.patch.object(
                sys,
                "argv",
                [
                    "agent_mail_auth.py",
                    "contact-respond",
                    "--from",
                    "TealEagle",
                    "--accept",
                    "--ttl-seconds",
                    "3600",
                ],
            ):
                self.assertEqual(MODULE.main(), 0)

        tool_name, arguments = call_tool.call_args.args[1:]
        self.assertEqual(tool_name, "respond_contact")
        self.assertEqual(arguments["project_key"], "/tmp/project")
        self.assertEqual(arguments["to_agent"], "Datacube")
        self.assertEqual(arguments["from_agent"], "TealEagle")
        self.assertTrue(arguments["accept"])
        self.assertEqual(arguments["ttl_seconds"], 3600)
        self.assertEqual(arguments["registration_token"], "secret-token")

    @mock.patch.object(MODULE, "_call_tool")
    @mock.patch.object(MODULE, "_load_identity")
    @mock.patch.object(MODULE, "_identity_path")
    def test_contact_respond_rejects_self_addressing(
        self,
        _identity_path: mock.Mock,
        load_identity: mock.Mock,
        call_tool: mock.Mock,
    ) -> None:
        load_identity.return_value = {
            "AGENT_MAIL_PROJECT": "/tmp/project",
            "AGENT_MAIL_AGENT": "Datacube",
            "AGENT_MAIL_URL": "http://127.0.0.1:8766/api/",
            "_token": "secret-token",
        }
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            with mock.patch.object(
                sys,
                "argv",
                [
                    "agent_mail_auth.py",
                    "contact-respond",
                    "--from",
                    "Datacube",
                    "--accept",
                ],
            ):
                self.assertEqual(MODULE.main(), 2)
        call_tool.assert_not_called()

    @mock.patch.object(MODULE, "_call_tool")
    @mock.patch.object(MODULE, "_load_identity")
    @mock.patch.object(MODULE, "_identity_path")
    def test_contacts_uses_managed_identity(
        self,
        _identity_path: mock.Mock,
        load_identity: mock.Mock,
        call_tool: mock.Mock,
    ) -> None:
        load_identity.return_value = {
            "AGENT_MAIL_PROJECT": "/tmp/project",
            "AGENT_MAIL_AGENT": "Datacube",
            "AGENT_MAIL_URL": "http://127.0.0.1:8766/api/",
            "_token": "secret-token",
        }
        call_tool.return_value = [{"to": "RoseStone", "status": "approved"}]
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            with mock.patch.object(sys, "argv", ["agent_mail_auth.py", "contacts"]):
                self.assertEqual(MODULE.main(), 0)

        tool_name, arguments = call_tool.call_args.args[1:]
        self.assertEqual(tool_name, "list_contacts")
        self.assertEqual(arguments["agent_name"], "Datacube")
        self.assertEqual(arguments["registration_token"], "secret-token")


if __name__ == "__main__":
    unittest.main()
