"""Wait for a self-hosted executor before submitting a turn to an idle session."""

import asyncio

from openai import AsyncOpenAI


async def wait_for_executor(client: AsyncOpenAI, session_id: str) -> None:
    """Only retry while the session is waiting for its executor to connect."""
    try:
        async with asyncio.timeout(60):
            while True:
                session = await client.beta.agents.sessions.retrieve(session_id)
                if session.status == "idle":
                    return
                if session.status == "requires_action":
                    actions = {action.type for action in session.required_actions}
                    if actions == {"environment_connection"}:
                        await asyncio.sleep(1)
                        continue
                raise RuntimeError(
                    f"Cannot start a turn in session state {session.status}"
                )
    except TimeoutError as error:
        raise TimeoutError("Timed out waiting for the executor to connect.") from error
