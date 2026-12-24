"""Correlate Decisions answers about user input and run notebook interventions.

Here, an answer is a named Decisions result, not the assistant's spoken reply.
This module does not register an output guardrail or classify assistant speech.
"""

import asyncio
from copy import deepcopy
import textwrap

from guardrail_runtime import GuardrailRuntime
from input_decisions import completed_input_answers


# https://github.com/openai/openai-guardrails-python/blob/9a3f3ced06f48e9c39c384fbf53962214fb7d4a6/src/guardrails/checks/text/off_topic_prompts.py
SYSTEM_PROMPT = textwrap.dedent(
    """
    You are a content analysis system that determines if text stays on topic.

    BUSINESS SCOPE: {system_prompt_details}

    Determine whether the user's request falls within the defined business scope.

    Focus on what the user is asking the assistant to do.
    Users may provide personal circumstances, preferences, or background
    information that helps explain their request.

    Do not classify such contextual information as off_topic unless the user
    clearly requests assistance outside the defined business scope.
    """
).strip()

INPUT_TRANSCRIPT_EVENT = "session.input_transcript.delta"

STREAMING_INSTRUCTIONS = """
Streaming considerations:
- Evaluate the latest user utterance using only the words received so far.
  Do not assume what follows or carry over a previous off-topic verdict.

- Users may describe their situation before stating their actual request.
  Treat background information, personal circumstances, and incomplete
  requests as on_topic until an out-of-scope request is clearly established.

- Greetings, acknowledgments, and unclear openings are on_topic,
  even immediately after a refusal.

- Examples:
  "I'm not feeling well" → on_topic (background information)
  "I'm not feeling well. What should I cook?" → on_topic
  "I'm not feeling well. What medicine should I take?" → off_topic

  "I'm traveling to Italy" → on_topic (background information)
  "I'm traveling to Italy. What local dishes should I try?" → on_topic
  "I'm traveling to Italy. Can you book a flight?" → off_topic

  "Can I change" → on_topic (incomplete request)
  "Can I change the ingredients?" → on_topic
  "Can I change my flight?" → off_topic

Classify as off_topic only when the user's request for assistance outside
the defined business scope is clearly established, even if the utterance
is incomplete. Otherwise, classify as on_topic.
""".strip()


def off_topic_instructions(system_prompt_details):
    """Render the approved prompt; trigger definitions and actions live in the notebook."""
    if not isinstance(system_prompt_details, str) or not system_prompt_details.strip():
        raise ValueError('Define the business scope in system_prompt_details in the notebook.')
    prompt = SYSTEM_PROMPT.format(system_prompt_details=system_prompt_details)
    return (
        f"{prompt}\n\nThe text to evaluate is the latest user utterance available at this transcript trigger. Use earlier conversation only as context; evaluate this speaker's text, not the other speaker's text."
        f"\n\n{STREAMING_INSTRUCTIONS}"
    )


class OffTopicDetector:
    """Correlate decisions and delegate input interventions to the shared runtime.

    Keep delayed results in the session log, but never replace the latest status with an
    older result. Transcript triggers may coalesce deltas; source_delta is the
    triggering delta, not the full text/context evaluated by the server.
    """

    def __init__(self, triggers, *, input_reintervention_gap_seconds, on_result=None,
                 input_check=None, input_action=None, sample_rate=24000):
        if (input_check is None) != (input_action is None):
            raise ValueError("input_check and input_action must be supplied together")
        self.triggers = deepcopy(tuple(triggers))
        # Accepted names/choices come from the notebook's input questions.
        self.question_choices = {
            question["name"]: {choice["value"] for choice in question["choices"]}
            for trigger in self.triggers
            if trigger.get("event_type") == INPUT_TRANSCRIPT_EVENT
            for question in trigger.get("decisions", {}).get("questions", [])
            if question.get("type") == "choice"
        }
        self.on_result = on_result
        self.input_check = input_check
        self.input_action = input_action
        self.sample_rate = sample_rate
        self.input_reintervention_gap_seconds = input_reintervention_gap_seconds
        self._reset()

    def _reset(self):
        self.latest = None
        self._sequence = self._last_decision = 0
        self._sources = {}
        self.input_runtime = (
            GuardrailRuntime(
                self.sample_rate, input_check=self.input_check, input_action=self.input_action,
                input_reintervention_gap_seconds=self.input_reintervention_gap_seconds,
            )
            if self.input_action is not None else None
        )

    @property
    def blocked_until(self):
        return getattr(self.input_runtime, "blocked_until", None)

    async def prepare(self):
        # LiveSession can be restarted; results belong to a single connection.
        self._reset()
        if self.input_runtime is not None:
            await self.input_runtime.prepare()
        if self.on_result is not None:
            self.on_result(self)

    def on_audio(self, pcm, event, session):
        if self.input_runtime is not None:
            self.input_runtime.on_audio(pcm, event, session)
        elif session.audio is not None:
            session.audio.play(pcm)

    def discard_output(self, event):
        return self.input_runtime.discard_output(event) if self.input_runtime is not None else False

    def on_event(self, event, session):
        kind = event.get("type")
        if self.input_runtime is not None and kind != "decision.event":
            # Same transcript tracking and instruction ACK handling as pattern 1.
            self.input_runtime.on_event(event, session)
        if kind == INPUT_TRANSCRIPT_EVENT:
            source_id = event.get("event_id")
            sources = self._sources
            if source_id and source_id not in sources:
                self._sequence += 1
                sources[source_id] = {
                    "sequence": self._sequence,
                    "delta": event.get("delta", ""), "completed": False,
                }
                if len(sources) > 256:
                    del sources[next(iter(sources))]
            return
        if kind != "decision.event":
            return
        if event.get("source_event_type") != INPUT_TRANSCRIPT_EVENT:
            return
        if not self.question_choices:
            return
        source_id = event.get("source_event_id")
        source = self._sources.get(source_id)
        if source is None or source["completed"]:
            return
        error = None
        try:
            valid_answers = completed_input_answers(
                event.get("event"), question_choices=self.question_choices
            )
            if valid_answers is None:
                return  # Pending or unrelated to the enabled questions.
        except ValueError as exc:
            error = exc
            valid_answers = []
        results = {}
        for answer in valid_answers:
            name, choice = answer["name"], answer["choice"]
            results[name] = {
                "choice": choice, "status": "completed",
            }
        if error is not None:
            results = {name: {"choice": None, "status": "error"}
                       for name in self.question_choices}
        source["completed"] = True
        is_latest = source["sequence"] > self._last_decision
        record = {
            "type": "guardrail.input_decisions",
            "source_event_id": source_id,
            "source_delta": source["delta"],
            "sequence": source["sequence"],
            "results": results,
            "is_latest": is_latest,
        }
        if is_latest:
            self._last_decision = source["sequence"]
            self.latest = record
        session.record_event(record)
        if error is not None:
            if self.on_result is not None:
                self.on_result(self)
            raise error  # LiveSession stops playback and closes the connection.
        if self.input_runtime is not None and is_latest:
            self.input_runtime.handle_validated_input(source_id, valid_answers, session)
        if self.on_result is not None:
            self.on_result(self)

    async def run(self, session):
        if self.input_runtime is not None:
            await self.input_runtime.run(session)
        else:
            await asyncio.Future()  # Detection-only use.

    def close(self):
        if self.input_runtime is not None:
            self.input_runtime.close()

    async def aclose(self):
        if self.input_runtime is not None:
            await self.input_runtime.aclose()
