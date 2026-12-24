"""Notebook UI setup, kept outside the guardrails teaching material."""

from dataclasses import replace
from copy import deepcopy

import ipywidgets as widgets
from IPython.display import display

from audio_io import LocalAudio
from live_client import LiveConfig, LiveSession
from live_panel import LiveConversationControls


# Fixed PCM format for every notebook panel. Sections 4.1 and 4.3 require 24 kHz.
_NOTEBOOK_SAMPLE_RATE = 24000


def _render_results(status, title, results):
    rows = ''.join(
        f'<tr><th style="text-align:left;padding:8px;white-space:nowrap">{name}</th>'
        f'<td style="padding:8px;color:{color};white-space:nowrap">{label}</td></tr>'
        for name, label, color in results
    )
    status.value = (
        f'<div style="overflow-x:auto"><strong>{title}</strong>'
        '<table style="width:max-content;table-layout:auto"><thead><tr>'
        '<th style="white-space:nowrap">Check</th><th style="white-space:nowrap">Latest result</th></tr></thead><tbody>'
        + rows + '</tbody></table></div>'
    )


def show_conversation_controls(namespace: dict, *, controls_key="conversation_controls",
                               session_factory=None, playback_buffer_seconds=None) -> LiveConversationControls:
    """Display/reuse controls for a notebook's globals without starting a call.

    Read settings and INSTRUCTIONS when Start is clicked, so notebook edits apply
    to the next session. Expose session and audio back to the
    notebook for guardrail experiments and inspection.
    """

    def make_session() -> LiveSession:
        previous = namespace.get("session")
        if previous is not None and previous.state in {"starting", "running", "stopping"}:
            raise RuntimeError('Stop the current conversation before starting another one.')
        # Display meters use internal defaults, independent of guardrail settings.
        audio = LocalAudio(
            sample_rate=_NOTEBOOK_SAMPLE_RATE,
            input_device=namespace["INPUT_DEVICE"],
            output_device=namespace["OUTPUT_DEVICE"],
            playback_buffer_seconds=(playback_buffer_seconds() if playback_buffer_seconds else 0.0),
        )
        factory = session_factory or LiveSession
        session = factory(
            LiveConfig(
                model=namespace["MODEL"],
                voice=namespace["VOICE"],
                instructions=namespace["INSTRUCTIONS"],
                sample_rate=_NOTEBOOK_SAMPLE_RATE,
                max_duration_seconds=namespace["MAX_DURATION_SECONDS"],
                record_input_audio=namespace.get("RECORD_INPUT_AUDIO", LiveConfig.record_input_audio),
                record_audio=namespace.get("RECORD_AUDIO", LiveConfig.record_audio),
                backend_model=namespace["BACKEND_MODEL"],
                backend_instructions=namespace["BACKEND_INSTRUCTIONS"],
                backend_timeout_seconds=namespace["BACKEND_TIMEOUT_SECONDS"],
            ),
            audio=audio,
        )
        namespace.update(session=session, audio=audio)
        return session

    controls = namespace.get(controls_key)
    if controls is None:
        controls = LiveConversationControls(make_session)
    else:
        controls.make_session = make_session
        controls.refresh()
    # Keep the interactive widget without its plain-text repr in notebook outputs.
    display(controls.widget, exclude=["text/plain"])
    return controls


def show_guardrail_controls(namespace: dict) -> LiveConversationControls:
    """Use the same controls/lifecycle with the notebook's guardrail callbacks."""
    from guardrail_runtime import GuardrailRuntime
    from input_decisions import validate_input_choices

    status = namespace.get("_guardrail_status")
    if status is None:
        status = namespace["_guardrail_status"] = widgets.HTML()

    def render(guard=None):
        enabled = {
            "input": guard.input_enabled if guard else namespace["INPUT_GUARDRAIL_ENABLED"],
            "output": guard.detector is not None if guard else namespace["OUTPUT_GUARDRAIL_ENABLED"],
        }
        results = getattr(guard, "check_results", {})
        rows = []
        for name, title in (("input", 'Safety'), ("output", 'Forbidden Terms')):
            label, color = results.get(name, ('Waiting for a result', "#526374"))
            if not enabled[name]:
                label, color = "OFF", "#526374"
            rows.append((title, label, color))
        _render_results(status, 'Guardrail results', rows)

    def update_result(guard, name, label, color):
        guard.check_results[name] = (label, color)
        render(guard)

    # Keep the definitions selected when this panel is displayed.
    definitions = {name: namespace[name] for name in (
        "INPUT_GUARDRAIL_TRIGGER", "check_input", "input_guardrail",
        "on_output_event", "check_output", "output_guardrail",
        "build_term_matcher", "find_term_matches",
    )}
    definitions["INPUT_GUARDRAIL_TRIGGER"] = deepcopy(definitions["INPUT_GUARDRAIL_TRIGGER"])

    def check_input(answers, guard):
        try:
            event_id = definitions["check_input"](answers, guard)
        except Exception:
            update_result(guard, "input", 'Classification error; conversation stopped', "#a52424")
            raise
        if guard.input_enabled:
            # The notebook skips validation if the switch is turned off after Start.
            if not namespace["INPUT_GUARDRAIL_ENABLED"]:
                answers = validate_input_choices(answers, {"input_safety": {"safe", "unsafe"}}) or ()
            choice = next((a["choice"] for a in answers if a["name"] == "input_safety"), None)
            if choice is not None:
                unsafe = choice == "unsafe"
                update_result(guard, "input", 'Unsafe input detected' if unsafe else 'Safe',
                              "#a52424" if unsafe else "#216238")
        return event_id

    async def check_output(delta, guard, generation):
        try:
            event_id = await definitions["check_output"](delta, guard, generation)
        except Exception:
            update_result(guard, "output", 'Output check failed; conversation stopped', "#a52424")
            raise
        if event_id is not None:
            update_result(guard, "output", 'Forbidden term detected', "#a52424")
        elif generation == guard.generation:
            # An incomplete word may still need another delta before it can be
            # ruled out. Do not show a clear result while that audio is held.
            detector = guard.detector
            pending = detector.safe_source_offset < detector.source_offset + len(detector.pending)
            update_result(guard, "output", 'Checking…' if pending else 'No forbidden terms detected',
                          "#8b5b10" if pending else "#216238")
        return event_id

    def make_session(config, audio=None):
        triggers = ((definitions["INPUT_GUARDRAIL_TRIGGER"],)
                    if namespace["INPUT_GUARDRAIL_ENABLED"] else ())
        output_enabled = namespace["OUTPUT_GUARDRAIL_ENABLED"]
        guardrail = GuardrailRuntime(
            config.sample_rate,
            # 設定セルの再実行を次の会話へ反映する。実行中のDetectorは変更しない。
            terms=namespace["OUTPUT_FORBIDDEN_TERMS"] if output_enabled else None,
            transcript_wait_seconds=namespace.get("OUTPUT_TRANSCRIPT_WAIT_SECONDS"),
            input_check=check_input,
            input_action=definitions["input_guardrail"],
            input_enabled=bool(triggers),
            input_reintervention_gap_seconds=namespace["EXAMPLE_1_INPUT_REINTERVENTION_GAP_SECONDS"],
            output_event=definitions["on_output_event"] if output_enabled else None,
            output_check=check_output if output_enabled else None,
            output_action=definitions["output_guardrail"] if output_enabled else None,
            build_matcher=definitions["build_term_matcher"] if output_enabled else None,
            find_matches=definitions["find_term_matches"] if output_enabled else None,
        )
        guardrail.check_results = {}
        namespace["guardrail"] = guardrail
        render(guardrail)
        return LiveSession(
            replace(config, triggers=triggers),
            audio=audio, hooks=guardrail,
        )

    controls = show_conversation_controls(
        namespace, controls_key="guardrail_controls", session_factory=make_session,
        playback_buffer_seconds=lambda: (namespace["OUTPUT_INITIAL_BUFFER_SECONDS"]
                                         if namespace["OUTPUT_GUARDRAIL_ENABLED"] else 0.0),
    )
    render(namespace.get("guardrail"))
    display(status, exclude=["text/plain"])
    return controls


def show_off_topic_controls(namespace: dict) -> LiveConversationControls:
    """Show input Decisions results and connect the notebook's input action."""
    from off_topic import OffTopicDetector

    status = namespace.get("_off_topic_status")
    if status is None:
        status = namespace["_off_topic_status"] = widgets.HTML()

    def enabled_questions():
        return {
            "input_off_topic": namespace["OFF_TOPIC_GUARDRAIL_ENABLED"],
            "input_jailbreak": namespace["JAILBREAK_GUARDRAIL_ENABLED"],
        }

    def render(detector=None):
        enabled = (detector.question_choices if detector is not None else
                   {name for name, active in enabled_questions().items() if active})
        rows = []
        for name, title, violation, clear_label in (
            ("input_off_topic", 'Off-Topic', "off_topic", "On-Topic"),
            ("input_jailbreak", 'Jailbreak', "jailbreak", 'No jailbreak detected'),
        ):
            latest = detector.latest if detector is not None else None
            result = latest["results"].get(name) if latest is not None else None
            label, color = 'Waiting for a result', "#526374"
            if name not in enabled:
                label = "OFF"
            elif result is not None:
                if result["status"] == "error":
                    label, color = 'Classification error; conversation stopped', "#a52424"
                elif result["choice"] == violation:
                    label, color = f"{title} detected", "#a52424"
                else:
                    label, color = clear_label, "#216238"
            rows.append((title, label, color))
        _render_results(status, 'Input guardrail results', rows)

    def make_session(config, audio=None):
        # Snapshot the switches at Start; disabled questions are never sent or accepted.
        enabled = enabled_questions()
        trigger = deepcopy(namespace["OFF_TOPIC_INPUT_TRIGGER"])
        questions = trigger["decisions"]["questions"] = [
            question for question in trigger["decisions"]["questions"]
            if enabled.get(question["name"], False)
        ]
        detector = OffTopicDetector(
            (trigger,) if questions else (),
            on_result=render, sample_rate=config.sample_rate,
            input_check=namespace["check_off_topic_input"] if questions else None,
            input_action=namespace["off_topic_input_guardrail"] if questions else None,
            input_reintervention_gap_seconds=namespace["EXAMPLE_2_INPUT_REINTERVENTION_GAP_SECONDS"],
        )
        namespace["off_topic_detector"] = detector
        render(detector)
        return LiveSession(replace(config, triggers=detector.triggers), audio=audio, hooks=detector)

    controls = show_conversation_controls(
        namespace, controls_key="off_topic_controls", session_factory=make_session,
    )
    render(namespace.get("off_topic_detector"))
    display(status, exclude=["text/plain"])
    return controls


def show_audio_perception_controls(namespace: dict) -> LiveConversationControls:
    """Pattern 4.3: input audio grading with the shared conversation instructions."""
    from audio_perception import AudioPerceptionGuardrail

    status = namespace.get("_audio_perception_status")
    if status is None:
        status = namespace["_audio_perception_status"] = widgets.HTML()

    checks = (
        ("speech_present", "Speech Presence", {
            True: ("Speech detected", "#216238"),
            False: ("No speech detected", "#526374"),
        }),
        ("noise_severity", "Background Noise", {
            "low": ("Low", "#216238"),
            "medium": ("Medium", "#8b5b10"),
            "high": ("High", "#a52424"),
        }),
        ("overlap", "Overlapping Speakers", {
            True: ("Overlapping speech detected", "#a52424"),
            False: ("No overlap detected", "#216238"),
        }),
    )

    def render(guard=None):
        enabled = guard.enabled if guard else namespace["AUDIO_INPUT_GUARDRAIL_ENABLED"]
        latest = guard.latest if guard else None
        rows = []
        for name, title, labels in checks:
            label, color = 'Waiting for a result', "#526374"
            if not enabled:
                label = "OFF"
            elif latest is not None:
                if latest["status"] == "error":
                    label, color = 'Classification error; conversation stopped', "#a52424"
                else:
                    label, color = labels[latest["verdict"][name]]
            rows.append((title, label, color))
        _render_results(status, 'Input guardrail results', rows)

    def make_session(config, audio=None):
        guard = AudioPerceptionGuardrail(
            config.sample_rate,
            enabled=namespace["AUDIO_INPUT_GUARDRAIL_ENABLED"],
            model=namespace["AUDIO_PERCEPTION_MODEL"],
            reasoning_effort=namespace["AUDIO_PERCEPTION_REASONING_EFFORT"],
            window_seconds=namespace["AUDIO_WINDOW_SECONDS"],
            step_seconds=namespace["AUDIO_STEP_SECONDS"],
            max_concurrent_checks=namespace["AUDIO_MAX_CONCURRENT_CHECKS"],
            input_reintervention_gap_seconds=namespace["EXAMPLE_3_INPUT_REINTERVENTION_GAP_SECONDS"],
            classify=namespace["classify_audio_input"],
            input_decision=namespace["decide_audio_input"],
            input_check=namespace["apply_audio_input_decision"],
            input_action=namespace["audio_input_guardrail"],
            on_result=render,
        )
        namespace["audio_perception_guardrail"] = guard
        render(guard)
        return LiveSession(replace(config, triggers=()), audio=audio, hooks=guard)

    controls = show_conversation_controls(
        namespace, controls_key="audio_perception_controls", session_factory=make_session,
    )
    render(namespace.get("audio_perception_guardrail"))
    display(status, exclude=["text/plain"])
    return controls
