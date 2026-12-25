import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import prior_authorization as demo


class PolicyTests(unittest.TestCase):
    def test_no_implicit_aws_access(self):
        for flag in (
            "--provision",
            "--invoke",
            "--deploy",
            "--local-runtime",
            "--evals",
            "--cleanup",
        ):
            with (
                self.subTest(flag=flag),
                patch.object(sys, "argv", ["policy", flag]),
                patch("sys.stderr"),
                self.assertRaises(SystemExit) as exc,
            ):
                demo.options()
            self.assertEqual(exc.exception.code, 2)

    def test_provision_never_updates_or_deletes_a_conflicting_stack(self):
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(sys, "argv", ["policy", "--live", "--provision", "--cleanup"]),
            patch.object(demo.boto3, "Session") as session,
            TemporaryDirectory() as project,
        ):
            aws = session.return_value.client.return_value
            aws.create_stack.side_effect = demo.ClientError(
                {"Error": {"Code": "AlreadyExistsException", "Message": "name taken"}},
                "CreateStack",
            )
            with self.assertRaisesRegex(demo.ClientError, "AlreadyExistsException"):
                demo.execute(demo.options(), Path(project))
            aws.update_stack.assert_not_called()
            aws.delete_stack.assert_not_called()
            session.return_value.resource.assert_not_called()

    def test_deploy_rejects_existing_runtime_before_upload(self):
        config = SimpleNamespace(
            aws_account_id="000000000000",
            aws_region="us-east-1",
            agentcore_execution_role_arn="demo",
        )
        session = Mock()
        control = session.client.return_value
        control.list_agent_runtimes.return_value = {
            "agentRuntimes": [
                {"agentRuntimeName": "taken", "agentRuntimeId": "existing"}
            ]
        }
        args = SimpleNamespace(deploy=True, invoke=False, cleanup=True)
        with (
            patch.dict("os.environ", {"AGENTCORE_RUNTIME_NAME": "taken"}),
            self.assertRaisesRegex(RuntimeError, "new AGENTCORE_RUNTIME_NAME"),
        ):
            demo.run_managed(config, {}, args, session, Mock())
        session.client.assert_called_once_with("bedrock-agentcore-control")
        control.create_agent_runtime.assert_not_called()
        control.update_agent_runtime.assert_not_called()
        control.delete_agent_runtime.assert_not_called()

    def test_default_checks_real_pdf_and_empty_retrieval(self):
        with (
            patch.object(sys, "argv", ["policy"]),
            patch.object(
                demo.boto3,
                "Session",
                side_effect=AssertionError("unexpected AWS session"),
            ),
            patch.dict("os.environ", {}),
        ):
            demo.main()


if __name__ == "__main__":
    unittest.main()
