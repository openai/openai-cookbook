"""Read Slack messages, teammates, and shared files."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from openai.types.beta.agent_tool_param import AgentToolConfigParamFunction
from slack_sdk.web.async_client import AsyncWebClient

if TYPE_CHECKING:
    from openai.lib.streaming.agents import AsyncToolHandler

# shortcut: stop after 2,000 members, because users.list allows about 20 calls a
# minute. Cache the member list to search a larger workspace.
MAX_MEMBER_PAGES = 10
MAX_TEAMMATES = 20


def define_tool(
    name: str, description: str, *fields: str
) -> AgentToolConfigParamFunction:
    return {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": {field: {"type": "string"} for field in fields},
            "required": list(fields),
            "additionalProperties": False,
        },
    }


SLACK_TOOLS: list[AgentToolConfigParamFunction] = [
    define_tool(
        "search_slack_messages",
        "Search recent messages in this Slack channel.",
        "query",
    ),
    define_tool("read_slack_channel", "Read recent messages in this Slack channel."),
    define_tool("find_teammate", "Find a Slack teammate by name.", "query"),
    define_tool("list_slack_files", "List files shared in this Slack channel."),
]


def slack_handlers(
    slack: AsyncWebClient, channel_id: str
) -> dict[str, AsyncToolHandler]:
    async def search_slack_messages(arguments: dict[str, Any]) -> dict[str, Any]:
        query = str(arguments["query"]).casefold()
        response = await slack.conversations_history(channel=channel_id, limit=100)
        messages: list[dict[str, Any]] = response.get("messages", [])
        return {
            "messages": [
                {
                    "user": str(message.get("user", "")),
                    "text": str(message.get("text", "")),
                }
                for message in messages
                if query in str(message.get("text", "")).casefold()
            ][:20]
        }

    async def read_slack_channel(_arguments: dict[str, Any]) -> dict[str, Any]:
        response = await slack.conversations_history(channel=channel_id, limit=20)
        messages: list[dict[str, Any]] = response.get("messages", [])
        return {
            "messages": [
                {
                    "user": str(message.get("user", "")),
                    "text": str(message.get("text", "")),
                }
                for message in messages
            ]
        }

    async def find_teammate(arguments: dict[str, Any]) -> dict[str, Any]:
        query = str(arguments["query"]).casefold()
        matches: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(MAX_MEMBER_PAGES):
            response = await slack.users_list(limit=200, cursor=cursor)
            members: list[dict[str, Any]] = response.get("members", [])
            for member in members:
                if member.get("deleted") or member.get("is_bot"):
                    continue
                display_name = str(member.get("profile", {}).get("display_name") or "")
                real_name = str(member.get("real_name") or "")
                names = (display_name, real_name, str(member.get("name", "")))
                if any(query in name.casefold() for name in names):
                    matches.append(
                        {
                            "id": str(member.get("id", "")),
                            "name": display_name or real_name,
                        }
                    )
            cursor = (response.get("response_metadata") or {}).get("next_cursor")
            if not cursor or len(matches) >= MAX_TEAMMATES:
                break
        return {
            "users": matches[:MAX_TEAMMATES],
            "truncated": bool(cursor) or len(matches) > MAX_TEAMMATES,
        }

    async def list_slack_files(_arguments: dict[str, Any]) -> dict[str, Any]:
        response = await slack.files_list(channel=channel_id, count=20)
        files: list[dict[str, Any]] = response.get("files", [])
        return {
            "files": [
                {
                    "name": str(file.get("name", "")),
                    "title": str(file.get("title", "")),
                    "url": str(file.get("permalink", "")),
                }
                for file in files
            ]
        }

    return {
        "search_slack_messages": search_slack_messages,
        "read_slack_channel": read_slack_channel,
        "find_teammate": find_teammate,
        "list_slack_files": list_slack_files,
    }
