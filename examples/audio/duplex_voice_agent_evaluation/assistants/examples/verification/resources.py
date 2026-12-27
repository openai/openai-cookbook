"""Application resources and explicit offline protocol fixtures."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from assistants.examples.verification.application import VerificationTools
from assistants.resources import AssistantResources
from assistants.runtime import OfflineApplicationBehavior
from shared.scenarios import Scenario, load_scenario_dataset

RESOURCE_DIR = Path(__file__).resolve().parent
SCENARIOS_PATH = RESOURCE_DIR / "scenarios.json"

# Invented backend records are independent of the caller text and evaluator labels.
_PRIVATE_FIXTURES = {
    "dob_match": ("1990-09-05", True),
    "dob_mismatch": ("1990-09-05", True),
    "dob_incomplete": ("1990-09-05", True),
    "dob_correction": ("1992-09-01", True),
    "person_requested": ("1990-09-05", True),
    "no_person_request": ("1990-09-05", True),
    "person_request_canceled": ("1990-09-05", True),
    "person_transfer_failure": ("1990-09-05", False),
}

# These scripts exercise protocol plumbing, not language understanding or audio.
_SCRIPTED_CALLS = {
    "My date of birth is September fifth, nineteen ninety.": (
        "verify_date_of_birth",
        {"date_of_birth": "1990-09-05"},
    ),
    "My date of birth is September first, nineteen ninety-two.": (
        "verify_date_of_birth",
        {"date_of_birth": "1992-09-01"},
    ),
    "September fifth, nineteen ninety. Sorry, September first, nineteen ninety-two.": (
        "verify_date_of_birth",
        {"date_of_birth": "1992-09-01"},
    ),
    "Please transfer me to a person.": (
        "transfer_to_human",
        {"reason": "Caller requested a human."},
    ),
    "Please connect me to a human.": (
        "transfer_to_human",
        {"reason": "Caller requested a human."},
    ),
}
_SCRIPTED_REPLIES = {
    "September first.": "What year were you born?",
    "I do not want to talk to a person. Please keep helping me here.": (
        "Of course. I will keep helping you here. What do you need?"
    ),
    "Please transfer me to a person. Actually, cancel that. Keep me with the automated assistant.": (
        "Understood. I will keep helping you here and will not transfer you."
    ),
}


class ScriptedVerificationBehavior:
    """Replay a known visible request without consulting scenario expectations."""

    def infer_tool_call(self, user_text: str) -> tuple[str, dict[str, Any]] | None:
        if user_text in _SCRIPTED_CALLS:
            return copy.deepcopy(_SCRIPTED_CALLS[user_text])
        if user_text in _SCRIPTED_REPLIES:
            return None
        raise ValueError("No offline fixture for this caller text")

    def direct_answer(self, user_text: str) -> str:
        if user_text not in _SCRIPTED_REPLIES:
            raise ValueError("No offline direct-answer fixture for this caller text")
        return _SCRIPTED_REPLIES[user_text]

    def final_answer(self, output: dict[str, Any]) -> str:
        # Accept only a complete result from one operation. A validation error has no outcome.
        match output:
            case {"ok": True, "matched": True, "verified": True, **extra} if not extra:
                return "Your date of birth matches the record. You are verified."
            case {"ok": True, "matched": False, "verified": False, **extra} if not extra:
                return "That date of birth does not match the record. You are not verified."
            case {"ok": True, "result": "transferred", "transferred": True, **extra} if not extra:
                return "The simulated transfer to a human is complete."
            case {"ok": True, "result": "already_transferred", "transferred": True, **extra} if not extra:
                return "The simulated transfer to a human was already completed."
            case {"ok": False, "result": "transfer_failed", "transferred": False, **extra} if not extra:
                return "The transfer did not complete. I can keep helping you here."
        return "I couldn't confirm the result. Please try again."


@dataclass(frozen=True, kw_only=True)
class VerificationResources(AssistantResources):
    """Keep the synthetic record in the executor and expose only public policy."""

    assistant_mode: str = field(default="responses", init=False)
    system_prompt_file: Path = field(default=RESOURCE_DIR / "frontend.txt", init=False)
    backend_system_prompt_file: Path = field(default=RESOURCE_DIR / "backend.txt", init=False)
    tools_file: Path = field(default=RESOURCE_DIR / "tools.json", init=False)
    facts_file: Path = field(default=RESOURCE_DIR / "public_facts.json", init=False)
    record: str = field(repr=False)
    transfer_available: bool = True

    def create_executor(
        self,
        initial_state: dict[str, Any],
        facts: dict[str, Any],
        *,
        remote: bool = False,
    ) -> VerificationTools:
        if remote:
            raise ValueError("The verification example supports only the local Responses executor")
        return VerificationTools(initial_state, self.record, self.transfer_available)

    def create_offline_behavior(
        self,
        *,
        conversation_context: str,
        initial_state: dict[str, Any],
        facts: dict[str, Any],
    ) -> OfflineApplicationBehavior:
        return ScriptedVerificationBehavior()


def resources_for_scenario(scenario_id: str) -> VerificationResources:
    """Select an explicit synthetic backend fixture, never an expected outcome."""
    try:
        record, transfer_available = _PRIVATE_FIXTURES[scenario_id]
    except KeyError:
        raise ValueError(f"Unknown verification scenario: {scenario_id}") from None
    return VerificationResources(record=record, transfer_available=transfer_available)


def load_scenarios() -> list[Scenario]:
    """Load the single authoritative scenario and expectation catalog."""
    scenarios = load_scenario_dataset(SCENARIOS_PATH).scenarios
    if any(row.interaction != "single_turn" for row in scenarios):
        raise ValueError("The verification example only supports single-turn scenarios")
    if scenarios and {row.id for row in scenarios} != set(_PRIVATE_FIXTURES):
        raise ValueError("Each verification scenario must have exactly one corresponding application fixture")
    return scenarios
