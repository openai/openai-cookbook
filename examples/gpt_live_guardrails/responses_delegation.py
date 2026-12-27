"""Client Delegation backed by cancellable, tool-free Responses API requests."""

import asyncio
import json
import time
from copy import deepcopy
from dataclasses import dataclass

import httpx


class DelegationError(RuntimeError):
    """The backend failed; stop the conversation instead of waiting silently."""


async def response_events(response):
    """Read SSE data frames, including events split across network chunks."""
    data = []
    size = 0
    async for line in response.aiter_lines():
        if line.startswith("data:"):
            value = line[5:].lstrip(" ")
            data.append(value)
            size += len(value)
            if size > 512 * 1024:
                raise DelegationError("Responses stream event exceeded the size limit.")
        elif not line and data:
            value = "\n".join(data)
            data, size = [], 0
            if value != "[DONE]":
                yield json.loads(value)
    if data and "\n".join(data) != "[DONE]":
        yield json.loads("\n".join(data))


@dataclass
class Delegation:
    id: str
    generation: int
    context: list
    instructions: str
    task: asyncio.Task | None = None
    cancelled: bool = False


class ResponsesDelegations:
    def __init__(self, session):
        self.session = session
        self.generation = 0
        self.pending = {}
        self.history = []
        self.steering = ""
        self._shutdown = False
        self._seen = set()
        self._queue = asyncio.Queue(maxsize=16)

    def _note(self, action, **detail):
        self.session.record_event({"type": "delegation." + action, **detail})

    def _blocked(self):
        return (self._shutdown or self.session._stop_requested.is_set()
                or getattr(self.session.hooks, "blocked_until", None) is not None)

    def add_text(self, role, text):
        if not text or self._blocked():
            return
        if self.history and self.history[-1]["role"] == role:
            self.history[-1]["content"] += text
        else:
            self.history.append({"role": role, "content": text})
        # Keep recent turns, including questions preceding short replies.
        while len(self.history) > 24 or (len(self.history) > 1
                and sum(len(m["content"]) for m in self.history) > 8000):
            self.history.pop(0)
        self.history[-1]["content"] = self.history[-1]["content"][-8000:]

    def on_event(self, event):
        kind = event.get("type")
        if kind == "session.input_transcript.delta":
            self.add_text("user", event.get("delta", ""))
        elif kind == "session.output_transcript.delta":
            if not getattr(self.session.hooks, "requires_verified_output", False):
                self.add_text("assistant", event.get("delta", ""))
        elif kind == "session.delegation.created":
            delegation = event.get("delegation", {})
            identifier = delegation.get("id")
            if delegation.get("target") != "client" or not identifier:
                raise DelegationError("Expected a Client Delegation with an ID.")
            if identifier in self._seen:
                return
            self._seen.add(identifier)
            if self._blocked():
                self._note("ignored", delegation_id=identifier, reason="guardrail_or_stop")
                return
            if len(self.pending) >= 16:
                raise DelegationError("Too many pending Responses requests.")
            job = Delegation(identifier, self.generation, deepcopy(self.history), self.steering)
            self.pending[identifier] = job
            self._queue.put_nowait(job)

    def shutdown(self):
        """Stop accepting work and cancel once, whichever shutdown path runs first."""
        if self._shutdown:
            return
        self._shutdown = True
        self.cancel_all("session_stop")

    def cancel_all(self, reason):
        """Invalidate synchronously, then interrupt every running worker.

        Cancelling a worker closes its foreground HTTP stream. No result from
        this generation may be returned, even if completion races with closing.
        """
        self.generation += 1
        for job in self.pending.values():
            job.cancelled = True
            if job.task is not None and not job.task.done() and not job.task.cancelling():
                job.task.cancel()
        if reason == "output":
            # A fresh answer may use the question, never the rejected answer.
            self.history = [m for m in self.history if m["role"] == "user"]
        else:
            self.history.clear()
        self._note("cancel_all", reason=reason, count=len(self.pending))

    def _current(self, job):
        return (not job.cancelled and job.generation == self.generation
                and self.session.state == "running" and not self._blocked())

    async def _complete(self, job):
        response = None
        request_id = None
        delivered = False
        started = time.monotonic()
        try:
            if not self._current(job):
                return
            if not any(m["role"] == "user" and m["content"].strip() for m in job.context):
                raise DelegationError("No user transcript is available for Client Delegation.")
            payload = {
                "model": self.session.config.backend_model,
                "instructions": self.session.config.backend_instructions + (
                    "\n\nCurrent application guidance:\n" + job.instructions if job.instructions else ""),
                "input": job.context,
                "tools": [], "tool_choice": "none",
                "reasoning": {"effort": "none"},
                # Keep one completed result below Live's 500-token append limit.
                "max_output_tokens": 480,
                "background": False, "stream": True, "store": False,
            }
            self._note("requested", delegation_id=job.id, model=payload["model"])
            async with asyncio.timeout(self.session.config.backend_timeout_seconds):
                # Cancelling this worker closes its foreground HTTP stream,
                # including before a response ID or any answer text has arrived.
                async with self._client.stream("POST", "responses", json=payload) as stream:
                    stream.raise_for_status()
                    request_id = stream.headers.get("x-request-id")
                    self._note("connected", delegation_id=job.id, request_id=request_id,
                               elapsed_seconds=round(time.monotonic() - started, 3))
                    first_text = True
                    async for event in response_events(stream):
                        if not self._current(job):
                            return
                        kind = event.get("type")
                        if kind == "response.created":
                            self._note("started", delegation_id=job.id,
                                       response_id=event.get("response", {}).get("id"),
                                       request_id=request_id)
                        elif kind in {"response.output_text.delta", "response.refusal.delta"} and first_text:
                            first_text = False
                            self._note("first_text", delegation_id=job.id,
                                       elapsed_seconds=round(time.monotonic() - started, 3))
                        elif kind == "response.completed":
                            response = event.get("response", {})
                            break
                        elif kind in {"response.failed", "response.incomplete", "response.cancelled", "error"}:
                            raise DelegationError(f"Responses did not complete ({kind}).")
                if not self._current(job):
                    return
                if response is None or response.get("status") != "completed":
                    raise DelegationError("Responses stream ended without a completed answer.")
                text = "".join(
                    part.get("text", "") if part.get("type") == "output_text" else part.get("refusal", "")
                    for item in response.get("output", []) if item.get("type") == "message"
                    for part in item.get("content", [])
                ).strip()
                if not text:
                    raise DelegationError("Responses returned no answer text.")
                # Return one complete answer. Validity is checked again after the
                # stream closes, so an intervention can discard a racing result.
                if self._current(job):
                    await self.session.send_event({"type": "session.commentary.append",
                                                   "delegation_id": job.id, "content": text})
                    delivered = True
                    self._note("completed", delegation_id=job.id, response_id=response.get("id"),
                               request_id=request_id, usage=response.get("usage"),
                               elapsed_seconds=round(time.monotonic() - started, 3))
        except asyncio.CancelledError:
            self._note("cancelled", delegation_id=job.id, method="connection_close")
            raise
        except TimeoutError:
            raise DelegationError("Responses exceeded BACKEND_TIMEOUT_SECONDS.") from None
        finally:
            if not delivered:
                self._note("discarded", delegation_id=job.id, request_id=request_id)
            self.pending.pop(job.id, None)

    async def run(self):
        tasks = set()
        failure = asyncio.get_running_loop().create_future()

        def finished(task, identifier):
            tasks.discard(task)
            self.pending.pop(identifier, None)
            if not task.cancelled() and task.exception() is not None and not failure.done():
                failure.set_result(task.exception())

        async with httpx.AsyncClient(
            base_url="https://api.openai.com/v1/",
            headers={"Authorization": f"Bearer {self.session._api_key}"},
            timeout=min(10, self.session.config.backend_timeout_seconds),
        ) as self._client:
            queued = asyncio.create_task(self._queue.get())
            try:
                while True:
                    await asyncio.wait([queued, failure], return_when=asyncio.FIRST_COMPLETED)
                    if failure.done():
                        raise failure.result()
                    job = queued.result()
                    queued = asyncio.create_task(self._queue.get())
                    if self._current(job):
                        job.task = asyncio.create_task(self._complete(job), name="gpt-live-delegation")
                        tasks.add(job.task)
                        job.task.add_done_callback(lambda task, identifier=job.id: finished(task, identifier))
                    else:
                        self.pending.pop(job.id, None)
            finally:
                self.shutdown()
                queued.cancel()
                results = await asyncio.gather(queued, *tasks, return_exceptions=True)
                self.pending.clear()
                for result in results:
                    if isinstance(result, Exception):
                        raise result
                if failure.done():
                    raise failure.result()
