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

    def test_live_role_must_match_account_before_provisioning(self):
        role = "arn:aws:iam::123456789012:role/example"
        with (
            patch.dict(
                "os.environ", {"AGENTCORE_EXECUTION_ROLE_ARN": role}, clear=True
            ),
            patch.object(sys, "argv", ["policy", "--live", "--provision", "--deploy"]),
            patch.object(demo.boto3, "Session") as session,
            TemporaryDirectory() as project,
        ):
            aws = session.return_value.client.return_value
            aws.get_caller_identity.return_value = {"Account": "999999999999"}
            session.return_value.get_partition_for_region.return_value = "aws"
            with self.assertRaisesRegex(ValueError, "current AWS account"):
                demo.execute(demo.options(), Path(project))
            session.return_value.client.assert_called_once_with("sts")
            aws.create_stack.assert_not_called()

    def test_deploy_rejects_unsafe_runtime_names_before_staging(self):
        args = SimpleNamespace(deploy=True, invoke=False, cleanup=False)
        with TemporaryDirectory() as project:
            root = Path(project)
            config = SimpleNamespace(
                project_root=root, aws_account_id="000000000000", aws_region="us-east-1"
            )
            marker = root / "keep"
            marker.touch()
            for name in ("", "..", "../outside", str(root), "a" * 49):
                session = Mock()
                with (
                    self.subTest(name=name),
                    patch.dict("os.environ", {"AGENTCORE_RUNTIME_NAME": name}),
                    self.assertRaisesRegex(ValueError, "AGENTCORE_RUNTIME_NAME"),
                ):
                    demo.run_managed(config, {}, args, session, Mock())
                session.client.assert_not_called()
                self.assertTrue(marker.is_file())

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

    def test_cleanup_leaves_token_generation_to_sdk_for_short_names(self):
        control = Mock()
        control.exceptions.ResourceNotFoundException = LookupError
        control.get_agent_runtime.side_effect = [{"status": "DELETING"}, LookupError]
        runtime_id = "A-0123456789"
        with patch.object(demo.time, "sleep") as sleep:
            demo.delete_created_runtime(control, runtime_id, runtime_id)
        control.delete_agent_runtime.assert_called_once_with(agentRuntimeId=runtime_id)
        sleep.assert_called_once_with(5)
        self.assertEqual(control.get_agent_runtime.call_count, 2)

    def test_cleanup_rejects_external_runtime(self):
        control = Mock()
        for created_id in (None, "Other-0123456789"):
            with (
                self.subTest(created_id=created_id),
                self.assertRaisesRegex(RuntimeError, "externally supplied"),
            ):
                demo.delete_created_runtime(control, "A-0123456789", created_id)
        control.delete_agent_runtime.assert_not_called()

    def test_default_checks_real_pdf_and_empty_retrieval(self):
        with (
            patch.object(sys, "argv", ["policy"]),
            patch.object(
                demo.boto3,
                "Session",
                side_effect=AssertionError("unexpected AWS session"),
            ),
            patch.dict(
                "os.environ",
                {
                    "AGENTCORE_EXECUTION_ROLE_ARN": "arn:aws:iam::123456789012:role/example"
                },
                clear=True,
            ),
        ):
            demo.main()


if __name__ == "__main__":
    unittest.main()
