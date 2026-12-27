# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "openai>=3.72.0",
#     "aiohttp>=3.14.5",
#     "docker>=7.2.0",
#     "python-dotenv>=1.2.4",
#     "slack-sdk>=3.50.0",
#     "slack-bolt>=1.31.1",
# ]
# ///

"""Run offline with uv run test_slack_bot.py from this directory."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from slack_sdk.errors import SlackApiError

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from examples.agents_api.apps.slack_bot import agent
from examples.agents_api.apps.slack_bot.tools import MAX_TEAMMATES, slack_handlers


class ThreadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        client = MagicMock()
        self.sessions = client.beta.agents.sessions
        self.session = SimpleNamespace(
            id="session",
            status="idle",
            environment=SimpleNamespace(
                type="self_hosted",
                id="env",
                remote_url="https://example.invalid",
            ),
        )
        self.sessions.create = AsyncMock(return_value=self.session)
        self.sessions.retrieve = AsyncMock(return_value=self.session)
        self.sessions.delete = AsyncMock()
        self.sessions.stream = MagicMock()
        self.events = self.sessions.stream.return_value.__aenter__.return_value
        self.executor = self.enterContext(patch.object(agent, "start_executor"))
        self.bot = agent.SlackBot(client, AsyncMock())
        self.bot.connections.get = AsyncMock(return_value=(None, []))
        self.addAsyncCleanup(self.bot.close)

    async def ask(self):
        return await self.bot.answer(
            "Help", thread_id="T:C:1", team_id="T", channel_id="C"
        )

    async def test_reply_and_follow_up_reuse_one_session(self):
        self.events.__aiter__.return_value = [
            SimpleNamespace(type="agent.session.turn.output_text.delta", delta="Hello"),
            SimpleNamespace(type="agent.session.turn.output_text.delta", delta="!"),
            SimpleNamespace(type="agent.session.idle"),
        ]
        self.assertEqual(await self.ask(), "Hello!")
        self.assertEqual(await self.ask(), "Hello!")
        self.sessions.create.assert_awaited_once()
        self.assertEqual(self.sessions.retrieve.await_count, 2)
        self.sessions.retrieve.assert_awaited_with("session")
        self.executor.assert_called_once()
        handlers = self.sessions.stream.call_args.kwargs["tool_handlers"]
        self.bot.slack.conversations_history.return_value = {
            "messages": [{"text": "hello"}]
        }
        result = await handlers["read_slack_channel"]({})
        self.assertEqual(result["messages"][0]["text"], "hello")
        self.bot.slack.conversations_history.assert_awaited_once_with(
            channel="C", limit=20
        )

    async def test_missing_session_between_replies_gets_replaced(self):
        self.bot.sessions["T:C:1"] = "missing"
        stale = self.bot.sandboxes["T:C:1"] = MagicMock()
        missing = agent.NotFoundError(
            "gone", response=MagicMock(status_code=404), body=None
        )
        self.sessions.retrieve.side_effect = [missing, self.session]
        self.events.__aiter__.return_value = [
            SimpleNamespace(type="agent.session.turn.output_text.done", text="new"),
            SimpleNamespace(type="agent.session.idle"),
        ]
        self.assertEqual(await self.ask(), "new")
        stale.remove.assert_called_once_with(force=True)
        self.sessions.create.assert_awaited_once()
        self.assertEqual(self.bot.sessions["T:C:1"], "session")

    async def test_expiry_during_shutdown_does_not_skip_remaining_threads(self):
        self.bot.sessions.update({"a": "one", "b": "two", "c": "three"})

        async def delete(session_id):
            if session_id == "one":
                self.bot.sessions.pop("b")

        self.sessions.delete.side_effect = delete
        await self.bot.close()
        self.sessions.delete.assert_any_await("three")
        self.assertFalse(self.bot.sessions)

    async def test_cancel_drops_partial_reply(self):
        self.events.__aiter__.return_value = [
            SimpleNamespace(
                type="agent.session.turn.output_text.delta", delta="partial"
            ),
            SimpleNamespace(type="agent.session.turn.cancelled"),
        ]
        self.assertEqual(await self.ask(), "Request cancelled.")
        self.assertFalse(self.bot.active)

    async def test_executor_failure_deletes_new_session(self):
        self.executor.side_effect = RuntimeError("Docker unavailable")
        with self.assertRaisesRegex(RuntimeError, "Docker unavailable"):
            await self.ask()
        self.sessions.delete.assert_awaited_once_with("session")
        self.sessions.stream.assert_not_called()
        self.assertFalse(self.bot.sessions)

    async def test_connection_timeout_removes_new_sandbox_and_session(self):
        self.sessions.retrieve.side_effect = TimeoutError
        with self.assertRaisesRegex(TimeoutError, "executor"):
            await self.ask()
        self.sessions.stream.assert_not_called()
        self.sessions.delete.assert_awaited_once_with("session")
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.assertFalse(self.bot.sessions)
        self.assertFalse(self.bot.sandboxes)
        self.assertFalse(self.bot.expired_threads)

    async def test_expired_session_drops_partial_reply(self):
        self.events.__aiter__.return_value = [
            SimpleNamespace(
                type="agent.session.turn.output_text.delta", delta="partial"
            ),
            SimpleNamespace(type="agent.session.expired"),
        ]
        with self.assertRaisesRegex(RuntimeError, "session expired"):
            await self.ask()
        self.assertFalse(self.bot.active)
        self.assertNotIn("T:C:1", self.bot.sessions)
        self.assertIn("T:C:1", self.bot.expired_threads)
        self.sessions.delete.assert_awaited_once_with("session")
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.events.__aiter__.return_value = [
            SimpleNamespace(type="agent.session.turn.output_text.done", text="retry"),
            SimpleNamespace(type="agent.session.idle"),
        ]
        self.assertEqual(await self.ask(), "retry")
        self.assertEqual(self.sessions.create.await_count, 2)
        self.assertFalse(self.bot.expired_threads)


def slack_error(code: str) -> SlackApiError:
    response = SimpleNamespace(status_code=200, data={"ok": False, "error": code})
    return SlackApiError(code, response=response)


class FindTeammateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.slack = AsyncMock()
        self.find = slack_handlers(self.slack, "C")["find_teammate"]

    async def test_matches_real_name_when_display_name_is_set(self):
        self.slack.users_list.return_value = {
            "members": [
                {
                    "id": "U1",
                    "name": "asmith",
                    "real_name": "Alice Smith",
                    "profile": {"display_name": "ace"},
                }
            ]
        }
        expected = [{"id": "U1", "name": "ace"}]
        for query in ("Alice Smith", "ace", "asmith"):
            with self.subTest(query=query):
                result = await self.find({"query": query})
                self.assertEqual(result["users"], expected)

    async def test_profile_can_have_a_different_real_name(self):
        self.slack.users_list.return_value = {
            "members": [
                {
                    "id": "U1",
                    "name": "spengler",
                    "real_name": "spengler",
                    "profile": {
                        "display_name": "spengler",
                        "real_name": "Egon Spengler",
                    },
                }
            ]
        }
        result = await self.find({"query": "Egon Spengler"})
        self.assertEqual(
            result, {"users": [{"id": "U1", "name": "spengler"}], "truncated": False}
        )

    async def test_later_page_failure_keeps_partial_results(self):
        first_page = {
            "members": [{"id": "U1", "real_name": "Bob"}],
            "response_metadata": {"next_cursor": "more"},
        }
        for error in (
            SlackApiError("rate limited", response=MagicMock(status_code=429)),
            SlackApiError("unavailable", response=MagicMock(status_code=503)),
            SlackApiError("invalid JSON", response=SimpleNamespace(status=503)),
            slack_error("internal_error"),
            slack_error("service_unavailable"),
            slack_error("ratelimited"),
            slack_error("invalid_cursor"),
            TimeoutError(),
        ):
            with self.subTest(error=error):
                self.slack.users_list.reset_mock()
                self.slack.users_list.side_effect = [first_page, error]
                result = await self.find({"query": "Bob"})
                self.assertEqual(
                    result, {"users": [{"id": "U1", "name": "Bob"}], "truncated": True}
                )
                self.assertEqual(self.slack.users_list.await_count, 2)

    async def test_later_auth_error_still_propagates(self):
        for code in ("invalid_auth", "missing_scope"):
            with self.subTest(code=code):
                self.slack.users_list.side_effect = [
                    {"members": [], "response_metadata": {"next_cursor": "more"}},
                    slack_error(code),
                ]
                with self.assertRaises(SlackApiError):
                    await self.find({"query": "Bob"})

    async def test_first_page_rate_limit_is_an_error(self):
        self.slack.users_list.side_effect = SlackApiError(
            "rate limited", response=MagicMock(status_code=429)
        )
        with self.assertRaises(SlackApiError):
            await self.find({"query": "Bob"})

    async def test_exact_match_survives_partial_matches_on_the_same_page(self):
        members = [
            {
                "id": f"U{i}",
                "real_name": f"Samuel {i}",
                "profile": {"display_name": f"nick{i}"},
            }
            for i in range(MAX_TEAMMATES)
        ]
        members.append({"id": "UT", "profile": {"display_name": "Sam"}})
        self.slack.users_list.return_value = {"members": members}
        result = await self.find({"query": "sam"})
        self.assertEqual(result["users"][0], {"id": "UT", "name": "Sam"})
        self.assertEqual(len(result["users"]), MAX_TEAMMATES)
        self.assertTrue(result["truncated"])

    async def test_follows_cursor_past_an_empty_page(self):
        self.slack.users_list.side_effect = [
            {"members": [], "response_metadata": {"next_cursor": "page2"}},
            {
                "members": [{"id": "U2", "name": "bjones", "real_name": "Bob Jones"}],
                "response_metadata": {"next_cursor": ""},
            },
        ]
        result = await self.find({"query": "Bob"})
        self.assertEqual(result["users"], [{"id": "U2", "name": "Bob Jones"}])
        self.assertEqual(self.slack.users_list.await_args.kwargs["cursor"], "page2")

    async def test_reports_when_the_page_limit_stops_the_search(self):
        self.slack.users_list.return_value = {
            "members": [],
            "response_metadata": {"next_cursor": "more"},
        }
        self.assertEqual(
            await self.find({"query": "Bob"}), {"users": [], "truncated": True}
        )
        self.assertEqual(self.slack.users_list.await_count, 10)

    async def test_full_result_list_is_truncated_only_when_a_page_is_unread(self):
        members = [
            {"id": f"U{index}", "real_name": f"Bob {index}"}
            for index in range(MAX_TEAMMATES)
        ]
        for next_cursor, truncated in (("", False), ("more", True)):
            with self.subTest(next_cursor=next_cursor):
                self.slack.users_list.reset_mock()
                self.slack.users_list.return_value = {
                    "members": members,
                    "response_metadata": {"next_cursor": next_cursor},
                }
                result = await self.find({"query": "Bob"})
                self.assertEqual(
                    [user["id"] for user in result["users"]],
                    [member["id"] for member in members],
                )
                self.assertIs(result["truncated"], truncated)
                self.slack.users_list.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
