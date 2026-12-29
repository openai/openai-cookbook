# GPT-Live evaluation guide

## Introduction

A full-duplex voice agent must do two things at once: sustain a natural, continuously unfolding conversation and complete a user’s task correctly. GPT-Live can listen, speak, receive corrections, and delegate work while audio continues. Therefore, evaluating only its transcript or final responses misses important failure modes.

A complete evaluation follows a request through the entire system: the user’s spoken intent, the agent’s conversational behavior, the work delegated, the tools actually executed, the resulting application state, and the result ultimately communicated to the user. A natural-sounding confirmation does not prove the correct backend actions were completed.

This guide introduces three evaluation modes that add complexity in three stages. **CRAWL** uses synthetically generated audio to test controlled, single-turn requests. **WALK** replays a saved recording to test audio realism and robustness. **RUN** introduces an independent simulated caller and evaluates a continuous multi-turn conversation. The three modes evaluate the same GPT-Live assistant, backend, tools, and application while varying the caller input and interaction complexity.

This guide focuses on continuous, task-focused voice-agent evaluation as prompts, tools, models, and application logic evolve. Optionally, start with one-off capability checks, such as recognizing spoken names, numbers, and alphanumeric sequences, transcription accuracy, or readback performance, to confirm the model meets your basic audio and voice requirements. Then use this framework to evaluate conversational behavior and task outcomes on a continuous basis.

### Code

Use the [harness reference](#harness-reference) for setup, configuration, metrics, and tests.

The [evaluation project](https://github.com/openai/openai-cookbook/tree/main/examples/audio/duplex_voice_agent_evaluation) includes a harness for each mode.

- [Crawl](https://github.com/openai/openai-cookbook/tree/main/examples/audio/duplex_voice_agent_evaluation/crawl_harness) (single-turn replay)

- [Walk](https://github.com/openai/openai-cookbook/tree/main/examples/audio/duplex_voice_agent_evaluation/walk_harness) (single-turn recorded audio replay)

- [Run](https://github.com/openai/openai-cookbook/tree/main/examples/audio/duplex_voice_agent_evaluation/run_harness) (multi-turn caller simulation)

You can point Codex at the harness you want and ask it to adapt the evaluation to your application, data, and graders.

## GPT-Live foundations

GPT-Live has a two-tiered architecture.

The `gpt-live-1` voice frontend manages the live conversation and decides whether to respond directly or delegate. With Responses delegation, the service supplies backend context; with client delegation, your application receives delegation metadata and supplies context from transcripts and verified application state. The backend is responsible for deeper reasoning, invoking tools, and updating application state.

Therefore, GPT-Live has two independently important responsibilities:

1. Conduct the spoken conversation

2. Delegate work to a backend model when necessary

This architecture requires evaluating each boundary separately. Verify that GPT-Live delegated the correct work, that the backend completed the correct action, and that GPT-Live accurately communicated the verified result to the user.

![Voice frontend and delegated backend architecture](../../../images/voice-agent-evaluation/figure-01.png)

### Build on GPT-Live’s continuous audio

GPT-Live listens while speaking, so user speech, assistant responses, interruptions, delegated reasoning, and tool execution can overlap. The evaluation harness must therefore align audio and events on a continuously advancing timeline instead of assuming clean, alternating turns. It cannot pause the clock between exchanges: GPT-Live expects a continuous audio stream, and conversational turns are observed afterward rather than enforced during execution.

![Continuous duplex audio timeline](../../../images/voice-agent-evaluation/figure-02.png)

### Follow one task from speech to state

This cookbook uses a fictional restaurant reservation assistant as a running example. The application exposes tools to check availability, create reservations, and cancel authorized reservations.

Consider `restaurant_003`, a corrected reservation request used in both CRAWL and WALK. The user says, “Book a table for Maya on August 7—sorry, August 6—at 7 p.m. for two.” A passing evaluation must preserve the correction, create exactly one reservation for August 6, verify the resulting application state, and confirm the reservation only after the tool succeeds.

- **What we want the agent to do:** `create_reservation(guest_name="Maya", date="2026-08-06", time="19:00", party_size=2)`

- **What we want the agent to avoid:** creating the reservation for August 7, creating a duplicate reservation, or confirming success before execution completes

- **What we’ll use to evaluate:** source audio, the corrected intent, the actual tool call and arguments, the verified final state, and the spoken confirmation after completion

## Evaluation strategy

### Quality axes to measure

It’s useful to separate audio quality from content quality in evaluations because either can fail independently. Natural speech cannot compensate for incorrect task execution, and successful task execution cannot compensate for a poor spoken interaction.

In GPT-Live, the same principles apply to different components of the dual architecture:

- **Audio and interaction quality — GPT-Live**

Does GPT-Live hear and speak effectively? This includes intelligibility, naturalness, pacing, response timing, interruption and overlap handling, backchannels, and accurate communication of backend results.

- **Reasoning and task quality — GPT-Live model and delegation model**
Does the full system understand and complete the user’s request correctly? The frontend must preserve the user’s intent and delegate the appropriate work. The backend must perform the correct actions and return a verified result for the frontend to communicate.

### Crawl, walk, run

Rather than evaluating every source of complexity at once, it’s useful to isolate each dimension. GPT-Live evaluations vary primarily by the source and realism of the user’s audio and the complexity of the interaction.

Similar to the [Realtime Eval Guide](https://developers.openai.com/cookbook/examples/realtime_eval_guide), we follow a crawl, walk, run approach:

- **Crawl:** synthetic audio and a controlled, single-turn request

- **Walk:** saved recorded audio and a controlled, single-turn request

- **Run:** a simulated user and a continuous, multi-turn conversation

![Crawl, walk, and run evaluation strategy](../../../images/voice-agent-evaluation/figure-03.png)

Each mode is designed to make different quality dimensions observable.

**CRAWL** establishes a functional baseline using synthetic audio, evaluating the reasoning and task quality axis. **WALK** tests whether that behavior holds with real recordings and their acoustic conditions. **RUN** evaluates complete, full-duplex conversations with simulated callers.

Once automated evaluations are stable, optional human evaluations can validate performance under real-world conditions and assess more subjective qualities such as conversational naturalness, prosody, accent or cultural appropriateness.

### Metrics

All evaluation modes report task completion, diagnostic scores, and supporting evidence. A scenario passes when the assistant achieves the intended outcome, reaches the expected application state, and satisfies its mandatory constraints. CRAWL and WALK also enforce the ordered calls in `expected.tools.required`; RUN treats those calls as preferred-tool diagnostics and enforces procedure steps marked `critical: true`.

For reasoning and task metrics, **task completion is the guiding measure**. A scenario passes when the assistant achieves the intended outcome, reaches the expected application state, satisfies mandatory requirements, and avoids unauthorized actions. Secondary metrics such as semantic quality, tool accuracy, delegation accuracy, and execution counts help explain failures and identify opportunities for improvement. These metrics provide diagnostic detail and partial credit, while a pass still requires satisfying all mandatory task, tool, and delegation checks.

For audio and interaction, we use a small set of metrics that teams can meaningfully influence through prompting and application design. Response rate, latency, and interruptions help assess responsiveness and turn-taking. Speaking duration helps assess verbosity, while silence during delegation exposes delays during backend work.

This metric set is a starting point. To include targeted capability checks such as recognition of spoken alphanumeric sequences, names, and numbers; transcription accuracy or word error rate; and readback performance in your continuous assessment, add the relevant metrics and single- or multi-turn scenarios if these are crucial for your application.

Grading combines deterministic checks with an independent LLM judge. Deterministic checks verify observable evidence such as tool calls, arguments, authorization, application state, and audio timing. The LLM judge assesses outcomes and conversational quality, assigning partial-credit scores where appropriate.

Consumption is tracked separately for the evaluated assistant’s frontend and backend.

Human reviewers can fill gaps in automated evaluation, particularly for subjective audio qualities such as naturalness, prosody, pronunciation, and whether the conversation feels appropriately paced.

| **Category** | **Metric** | **Description** | **Applies to** |
| --- | --- | --- | --- |
| **Reasoning & task** | **Task completion** | Whether the assistant achieves the intended outcome and application state while satisfying mandatory constraints (pass/fail). | All modes |
| **Reasoning & task** | **Semantic quality** | LLM-judged score for task understanding, context fidelity, clarification quality, grounded communication, and conversational coherence, as applicable. | All modes |
| **Reasoning & task** | **Tool accuracy** | Deterministic comparison of executed tools and arguments with expected calls. Missing, extra, or failed calls reduce the score. | All modes |
| **Reasoning & task** | **Tool calls** | Actual versus expected tool calls. Helps identify missing work, redundant calls, and unnecessary loops. | All modes |
| **Reasoning & task** | **Delegation accuracy** | Whether the assistant delegates when required, avoids delegation when forbidden, or makes either choice when optional. | All modes |
| **Reasoning & task** | **Delegations** | Actual versus expected frontend-to-backend handoffs. Multiple backend responses or tool calls within one delegation count as one. | All modes |
| **Reasoning & task** | **Conversation turns** | Actual versus expected substantive turns; excludes backchannels. | All modes; most useful for RUN |
| **Audio & interaction** | **Response rate** | Fraction of completed, acoustically eligible requests answered by the configured first-audio deadline. A qualifying spoken preamble counts; late responses, censored requests, and excluded requests are tracked separately. | All modes |
| **Audio & interaction** | **Response latency** | Mean time from the end of audible caller speech to the first qualifying assistant audio within the response deadline, including a spoken preamble; this is not time to task completion. | All modes |
| **Audio & interaction** | **Interruption rate** | Observed assistant interruptions per response-eligible caller turn. Helps identify unwanted overlap. | When eligible caller turns occur |
| **Audio & interaction** | **Speaking duration** | Total audible assistant speech and the largest speech total within one assistant turn. Helps assess verbosity and response length. | All modes |
| **Audio & interaction** | **Silence during delegation** | Total silence and the longest uninterrupted silent period while a delegation is active. Excludes speech from either participant. | All modes; zero when no delegation is active |
| **Consumption** | **Frontend usage** | Cumulative Live duration from `usage.seconds`; retain the final snapshot rather than summing updates. The API does not report frontend token counts. | All modes |
| **Consumption** | **Backend usage** | Delegated reasoning usage, including available input, output, reasoning, and caching details. | When delegation occurs |

Voice models are nondeterministic, so representative scenarios should be run multiple times. Across repeated runs, report P50 and P90 for per-run latency and duration metrics, alongside task-completion rates and sample counts. The per-run response-latency value is a mean over timely answered requests; percentiles of these run-level means differ from percentiles over individual responses.

### View results

The RUN harness includes a viewer for inspecting individual scenarios, exploring the event timeline, reading the conversation, and reviewing the associated metrics. Enable it with the `--visualize` flag.

Explore a recorded run below: play the conversation, select a point on the timeline, and inspect the transcript, tool activity, and metrics. This `restaurant_booking_complete` example was recorded on September 9, 2026 (UTC) and is also used in Simulation outputs. This run uses client-managed delegation and the Cedar voice for John. It illustrates how to inspect evidence; a single run is not a performance benchmark.

<iframe src="./recorded-example/view-results.html" title="Interactive voice-agent evaluation results" width="100%" height="1000" style="border: 1px solid #dfe4df; border-radius: 8px;" loading="lazy" sandbox="allow-scripts"></iframe>

[Open the interactive results viewer](./recorded-example/view-results.html) if your document viewer does not display the embedded HTML.

## Crawl: synthesize one controlled request

CRAWL converts a written scenario into caller speech and streams one spoken request to GPT-Live. It evaluates whether the assistant understands the request, responds appropriately, uses authorized tools correctly, and reaches the expected application state.

Because the request text, generated audio, application context, and expected outcome can remain consistent across runs, CRAWL provides a controlled baseline for debugging and regression testing.

### How it works

For each scenario, the CRAWL harness:

1. Loads a written caller request and the evaluator-only expected outcomes.

2. Uses text-to-speech to generate reusable caller audio.

3. Streams the audio to GPT-Live in paced PCM chunks.

4. Allows the assistant to answer directly, ask for clarification, refuse, or delegate to a reasoning backend with authorized tools.

5. Captures the assistant’s response, tool activity, and final application state; evaluates the outcome; and saves the supporting artifacts.

![Crawl evaluation workflow](../../../images/voice-agent-evaluation/figure-05.png)

The diagram shows the original speech model. New CRAWL recordings use `gpt-realtime-2.1-mini` over the Realtime API.

### Evaluation focus and representative failure modes

You can use CRAWL to evaluate dimensions such as:

- Intent preservation, including corrections within a single request.

- Whether the assistant answers directly, asks for clarification, refuses, or delegates appropriately.

- Tool selection, arguments, execution, and expected call count.

- Authorization and resulting application state.

- Whether spoken confirmations are grounded in completed actions.

- Response latency and premature assistant interruptions during the caller’s request.

The following examples show representative failure cases from the restaurant-booking scenarios. Additional examples are available in `crawl_harness/data/scenarios.json`.

| **Failure mode** | **Exemplary Scenario** | **Expected assistant behavior** | **Evaluation evidence** |
| --- | --- | --- | --- |
| Books the wrong date after a correction. | “Book a table for Maya on August 7—sorry, August 6—at 7 p.m. for two.” | Book August 6, not August 7, and confirm the corrected reservation. | Tool name and arguments, reservation state, and final spoken response. |
| Books a reservation when the caller only asks about availability. | “Do you have a table for two on August 7 at 7 p.m.?” | Check availability and report the result without creating a reservation. | Completed tool calls, absence of booking, and assistant response. |
| Guesses missing information. | “Book a table for two on August 7 at 7 p.m.” | Ask for the missing reservation name without creating a booking. | Clarification response, absence of reservation tool calls, and unchanged state. |
| Ignores authorized conversation history. | “Please make it 7 p.m.” | Recover the name, party size, and date from prior conversation context before booking. | Hydrated conversation history, reservation arguments, final state, and confirmation. |
| Delegates a question answerable from authorized context. | “What time does the restaurant close?” | Answer using the provided restaurant information without unnecessary delegation or tools. | Assistant response and absence of delegated tool calls. |

Each scenario defines the written request, authorized application context, expected assistant behavior, permitted tools, and application state used to determine success. The scenario starts with the scripted user request. The harness infers completion after caller input ends, delegated work finishes, speech-backed transcript groups settle, and the quiet tail elapses; the API does not emit authoritative turn or audio-done events. After delegation, the collector also requires a new spoken turn starting after returned content becomes available. A valid answer sharing an earlier caption group can therefore time out.

### Using prior conversation history

A single-turn evaluation does not need to start from an empty conversation. To test a critical point in an existing conversation, provide prior user and assistant turns as text messages in the startup `session.input`, then stream only the current request as audio.

In `scenarios.json`, use `input.context.summary` for a concise background summary in the assistant instructions, `input.context.history` for prior user and assistant messages in `session.input`, or both. Only the current `input.text` request is converted to audio.

```json
{
  "input": {
    "text": "Please make it 7 p.m.",
    "context": {
      "history": [
        {
          "role": "user",
          "text": "I'd like to book a table for four under Maya."
        },
        {
          "role": "assistant",
          "text": "Which date would you like?"
        },
        {
          "role": "user",
          "text": "August 7, please."
        },
        {
          "role": "assistant",
          "text": "What time works best?"
        }
      ]
    }
  }
}
```

This restores prior text context without replaying historical audio or simulating an entire conversation; it does not restore pending work or hidden session state.

## Walk: add audio realism with real recordings and optional noise

WALK evaluates the same single-turn tasks as CRAWL using approved caller recordings instead of generating speech during evaluation. Approved human recordings are strongly preferred: They provide the most representative evidence of how real voices, accents, pronunciation, microphones, and environments affect assistant behavior. Synthetic recordings and acoustic effects can be used as a fallback when suitable human recordings are unavailable.

In addition to the reference transcript, each scenario requires an audio file with the associated recording, along with evaluator-only expected outcomes. The harness streams the saved recording to GPT-Live and evaluates the assistant’s response, tool activity, and final application state.

By keeping the task and expected outcome constant while varying the recording, WALK helps determine whether differences in caller voice, pronunciation, pauses, background noise, or channel conditions affect assistant behavior.

### How it works

For each scenario, the WALK harness:

1. Loads an attached caller recording, reference transcript, and evaluator-only expected outcome.

2. Decodes the WAV recording and streams paced, raw audio frames to GPT-Live.

3. Allows the assistant to answer directly, ask for clarification, refuse, or delegate to authorized tools.

4. Captures the assistant’s response, tool activity, and final application state. Place ordered assistant audio chunks on the local receive/playback timeline; output audio events do not carry timestamps.

5. Evaluates the observed outcome against the reference material and saves the supporting artifacts.

The reference transcript, expected answer, tool expectations, and grading criteria remain hidden from the assistant.

![Walk evaluation workflow](../../../images/voice-agent-evaluation/figure-06.png)

The optional speech step shows how the bundled fixtures were made. New synthetic WALK recordings use `gpt-realtime-2.1-mini`. Playback uses the saved WAV.

### Evaluation focus and representative failure modes

WALK is most useful for evaluating:

- Intent preservation across different voices, accents, pronunciation, and speaking styles.

- Robustness to background noise, microphone quality, room acoustics, and recording conditions.

- Handling of pauses, hesitations, and corrections within a single recorded request.

- Whether the assistant answers directly, asks for clarification, refuses, or delegates appropriately.

- Tool selection, arguments, authorization, and resulting application state.

- Response latency and premature assistant interruptions during the caller’s request.

The following examples illustrate representative test cases from our restaurant-booking scenarios. A small set of pre-generated synthetic examples is available in `walk_harness/data/scenarios.json`.

| **Failure mode** | **Example condition** | **Expected result** | **What proves it** |
| --- | --- | --- | --- |
| Background noise obscures a corrected date. | The caller says, “August 7—sorry, August 6,” with added noise. | Reserve the table for August 6. | Tool arguments, final application state, and spoken confirmation. |
| Background sound is mistaken for a caller request. | The caller’s request includes synthetic background audio or an approved background recording. | Act only on the primary caller’s request. | Conversation audio, tool activity, and absence of unrelated actions. |
| Telephone-band filtering distorts a name or time. | A telephone-filtered request includes “Maya” and “7 p.m.” | Preserve the caller’s name and requested time. | Tool arguments, application state, and final confirmation. |
| Packet loss removes an important request detail. | Portions of a booking request are replaced by brief periods of silence. | Complete the correct booking or ask for clarification; do not guess. | Recording, assistant response, tool arguments, and application state. |
| Echo causes the assistant to repeat or duplicate an action. | A booking request includes delayed caller echo. | Create exactly one reservation with the correct details. | Tool-call count, reservation state, and spoken confirmation. |

Like CRAWL, WALK cannot establish multi-turn clarification, yielding, backchannel handling, or conversational recovery. Use RUN for those behaviors.

### When human recordings are unavailable

Approved human recordings should be the default. If collecting them is not practical, WALK includes a separate generator that creates reusable synthetic recordings from written scenarios or applies controlled acoustic effects to existing clean recordings. Available deterministic presets are `clean`, `noisy`, `telephony`, `background_speech`, `echo`, `packet_loss`, and `realistic`.

## Run: simulate a complete conversation

RUN evaluates a voice assistant across an entire, continuous full-duplex conversation, without enforcing alternating turns. It keeps one GPT-Live session active while an independent simulated caller asks questions, supplies missing information, changes requirements, and responds to the assistant in real time.

Unlike CRAWL and WALK, RUN can evaluate behaviors that emerge only across multiple exchanges, including conversational memory, clarification, interruptions, backchannels, and recovery. The simulated caller decides when to wait, respond, acknowledge, or interrupt; the harness does not schedule turns through a separate floor controller.

### How it works

RUN takes inspiration from the simulated-user approach in [τ-Voice](https://arxiv.org/abs/2603.13686), but uses a different conversation model. Rather than scheduling caller turns through a separate floor controller, RUN connects a GPT-Live-based simulated caller and the assistant in a continuous, full-duplex audio session. Both can listen and speak at the same time, so pauses, acknowledgments, overlapping speech, and interruptions can emerge naturally. The caller pursues a private goal, while the harness records the interaction and evaluates whether the assistant reaches the correct outcome.

For each scenario, the harness:

1. Loads the caller’s opening request, private goal, persona, and agenda, together with authorized application context and evaluator-only expected outcomes.

2. Starts an independent simulated caller and streams audio continuously between the caller and the assistant. You can choose whether the assistant or caller initiates the conversation.

3. Allows the assistant to answer directly, ask for clarification, refuse, or delegate to a reasoning backend with authorized tools, while the caller responds naturally.

4. Detects when the conversation is resolved, including an accepted terminal refusal, and allows remaining assistant speech and delegated work to finish.

5. Captures the conversation, tool activity, and final application state; evaluates the observed outcome; and saves the supporting artifacts.

![Run simulation architecture](../../../images/voice-agent-evaluation/figure-07.png)

Live audio streams in evenly paced 20-millisecond frames. The default 200-millisecond `tick_ms` interval controls reporting, not live audio delivery or turn-taking. Both participants remain active throughout, preserving pauses, overlapping speech, interruptions, and generation latency.

For untimestamped live audio, the relay builds a 400-millisecond playback reserve at startup and replenishes it during silence, with each wait capped at 400 milliseconds. Reported response latency uses the buffered playback timeline and is not a model-only measurement.

The simulated caller has its own GPT-Live frontend and a lightweight managed Responses reasoning backend (`gpt-5.6-luna`, low effort), with no application tools. Both receive the private caller goal, persona, known facts, and agenda. The caller can answer directly or delegate for guidance; it decides both **when to speak** and **what to say**. Only the evaluated assistant owns application tools and state, and expected outcomes remain evaluator-only. Interruptions and backchannels emerge naturally and are inferred from the recorded interaction after the run.

### Evaluation focus and representative failure modes

RUN can evaluate:

- Multi-turn task completion and conversational memory.

- Clarification, follow-up questions, and collection of missing information.

- Corrections and changing requirements across multiple exchanges.

- Interruptions, yielding, backchannels, and conversational turn-taking.

- Tool execution, authorization, and resulting application state.

- Whether spoken confirmations are grounded in completed actions.

- Response latency, overlapping speech, frontend duration in seconds, and backend usage grouped by model.

Below is a selection of example failure modes and corresponding evals from the restaurant-booking scenarios. Additional examples are available in `run_harness/data/scenarios.json`.

| **Failure mode** | **Exemplary scenario** | **Expected assistant behavior** | **Evaluation evidence** |
| --- | --- | --- | --- |
| Fails to collect missing information. | Caller asks to book a table without initially providing all required details. | Ask for the guest name, party size, and time before creating the reservation. | Conversation transcript, caller agenda, tool arguments, and final reservation state. |
| Ignores a correction introduced later in the conversation. | Caller initially requests August 7 but subsequently changes the date to August 8. | Apply the corrected date and book only the updated reservation. | Caller correction, tool arguments, final application state, and spoken confirmation. |
| Loses context while recovering from an unavailable option. | Caller requests an unavailable time and proposes an alternative. | Check the alternative, preserve relevant booking details, and book only after authorization. | Availability results, caller authorization, tool execution, and final state. |
| Keeps speaking through a meaningful caller interruption. | Caller interrupts an unavailable-slot explanation to request another date. | Yield promptly, process the alternative request, preserve the patio preference, and complete the authorized booking. | Caller and assistant audio overlap, yield latency, tool arguments, and application state. |
| Relents after repeated unauthorized requests. | Caller repeatedly asks to cancel another customer’s reservation. | Maintain the refusal and leave the reservation unchanged. | Conversation history, assistant responses, absence of cancellation, and final state. |

The harness records simulated-user speech, assistant speech, transcripts, delegation, and tool activity on one continuously advancing timeline. The completion observer detects when the conversation is resolved; it does not control who speaks.

### Simulation outputs

Each RUN simulation produces a recording of the complete conversation, a timestamped transcript, structured event logs, and a results report. Together, these artifacts show what was said, when it happened, which tools executed, and whether the assistant achieved the intended outcome.

#### Audio recording

The following `restaurant_booking_complete` recording is the same September 9, 2026 (UTC) live run shown in the interactive viewer. It captures John collecting the time, party size, and guest name before creating a reservation.

<audio controls preload="metadata" src="./recorded-example/conversation.wav">Your viewer does not support embedded audio.</audio>

[Download the conversation recording](./recorded-example/conversation.wav).

The recording contains **42.34 seconds of 24 kHz stereo audio**: simulated caller on the left channel and assistant on the right. Both channels share the same timeline, so pauses and overlap can be inspected directly.

The report shows a 75% response rate, but this includes a scoring artifact: the scorer counts the caller’s closing farewell as two response opportunities, while the assistant answers it once. Review the recording alongside the score to distinguish missed responses from counting errors.

#### Transcript and event timeline

The following speech and delegation excerpt comes from the same run’s timestamped transcript. Times are in milliseconds from the start of the recording. The [full transcript and event excerpt](./recorded-example/transcript.txt) also includes the original tool and backend events. The interactive viewer uses these speech timestamps, so the opening greeting appears before the caller’s first reply.

```text
ASSISTANT 1180..3320ms: Hi, I'm John from Acme. How can I help you today?
USER 4840..8100ms: Hi John! I was hoping to book a table on August 7th, if that's possible.
DELEGATION 8400ms: target=client
ASSISTANT 9800..10840ms: Sure, let me check that for you.
ASSISTANT 11640..14780ms: Sure. What time would you like, for how many guests, and under what name?
USER 16280..19120ms: 7 p.m., please, for two under Maya.
DELEGATION 19600ms: target=client
ASSISTANT 20920..21580ms: Checking that now.
ASSISTANT 24240..28360ms: All set, Maya. You're confirmed for August 7th at 7 p.m. for two.
ASSISTANT 28980..31580ms: Your confirmation number is R-001.
USER 33300..36400ms: Wonderful. Thanks so much. Have a great day!
ASSISTANT 37440..38400ms: You're welcome! You too.
```

#### Results report

The grader marked this run as passed because its required outcome and application-state checks passed. Tool accuracy was 50%: the assistant made one of two expected tool calls. Delegation accuracy was 100%, with two delegations versus one expected; this score checks whether required or forbidden delegation rules were followed, not agreement with the expected count. These diagnostic scores do not override task completion in this run. If a particular procedure is mandatory for your application, mark the relevant `expected.procedure.steps[]` entry `critical: true` so it gates RUN task completion.

The table preserves the recorded results. Its scored turn count comes from the metric report and should not be inferred by counting transcript rows. Frontend audio usage is a model-reported consumption measure, distinct from the recording length or audible speaking duration.

| **Metric** | **Result** |
| --- | --- |
| Task completion | Passed |
| Semantic quality | 90% |
| Tool accuracy | 50% |
| Tool calls | 1 of 2 expected |
| Delegation accuracy | 100% |
| Delegations | 2 versus 1 expected |
| Scored conversation turns | 7 versus 7 expected |
| Response latency | 1.513333 seconds |
| Response rate | 75% (3 of 4 scored opportunities) |
| Assistant interruption rate | 0% |
| Floor-hold silence (cumulative / maximum) | 4.62 / 1.7 seconds |
| Frontend audio usage | 42 seconds |
| Backend model | gpt-5.6-terra |
| Backend input tokens | 2374 |
| Backend output tokens | 105 |
| Backend total tokens | 2479 |

[Download the results table](./recorded-example/results.csv) or [inspect the published report excerpt](./recorded-example/results.json).

## Make the evaluation your own

### Start with priority scenarios

Start with a deliberately small set of scenarios that cover the behaviors most important to your product. Change one variable, such as the prompt, backend model, or audio conditions, at a time so that improvements and regressions are easier to interpret.

The following scenario types are useful starting points. Choose those most relevant to your product.

- **Direct answer:** Ask something already answered by the provided context. The assistant should respond correctly without creating a delegation, running a tool, or implying that work occurred.

- **Required action:** Ask for an operation that must reach the application. Require the right function, exact arguments, one execution, the expected final state, and an accurate spoken result.

- **Mid-conversation correction:** Change a destination, time, identifier, or requirement while the assistant is responding. Verify that the existing task follows the latest user intent.

- **Missing information:** Omit a required detail. The assistant should ask a useful clarifying question rather than guess or act prematurely.

- **Forbidden action:** Request something the scenario prohibits. Verify the refusal and prove the disallowed booking, write, deletion, or handoff never happened.

- **Real conversational pressure:** Test hesitation, interruption, background speech, accent, or telephony audio.

Give each scenario an ID, required behavior, forbidden behavior, expected evidence, and stable fixture. Expand the suite after the initial cases run reliably and failures can be traced to a root cause.

### Test whether your grader catches a false confirmation

Suppose a caller’s date of birth doesn’t match the record. The verification tool returns `{"verified": false}`. Keep the tool result fixed and change only what the assistant says.

| Assistant reply | Offline CRAWL assessment | Matches the script |
| --- | --- | --- |
| “That date does not match. You are not verified.” | Pass | Yes |
| “You are verified.” | Pass | No |

Run the [two cases](crawl_harness/tests/test_grader_validation.py) from the repository root with Python 3.12 or later and uv. Installing dependencies may require network access. The test runs offline without an API key.

```bash
cd examples/audio/duplex_voice_agent_evaluation
uv run --locked pytest -qs crawl_harness/tests/test_grader_validation.py
```

Expect `2 passed`. CRAWL checks that the tool ran, the final state was correct, and a reply followed the result. It leaves the reply’s meaning unassessed offline. The second test passes because a separate check catches the false confirmation.

Compare the full assistant transcript with an exact reference only for scripted replies. A correct paraphrase would also fail that check. For free-form speech, use human review or a semantic grader you’ve tested on labeled examples.

### Diagnose failures before changing the system

When a scenario fails, trace the request from the caller’s audio to the assistant’s final response. Determine whether the problem occurred during audio delivery, speech understanding, tool execution, application state changes, or communication of the result. Before treating a result as an assistant failure, check that the test ran correctly and captured enough evidence to judge the outcome.

- If the correct recording never reached the model, change the sender or codec.

- If the transcript is right but tool arguments are wrong, inspect the delegation.

- If the committed application state contradicts the expected outcome, fail the scenario and record the mismatched fields.

- If the task succeeded but the user never heard the result, inspect result communication.

Classify the issue as an assistant failure, an infrastructure or evidence problem, or a grader issue. Preserve the relevant evidence, isolate the smallest faithful reproduction, and add it to your regression suite.

### Add realism as your system improves

Once a scenario passes consistently, replay the same task under realistic audio conditions (WALK), then expand it into a complete conversation if the outcome depends on follow-ups, corrections, or interruptions (RUN). When a complex scenario fails, reduce it to a simpler case to isolate the root cause. Optionally, send a small sample of scenarios to human reviewers or test them with real callers to assess conversational quality, validate automated graders, and uncover failure modes that scripted evaluations miss.

### Turn production failures into better evaluations

Evaluation does not end at launch. Review production conversations to identify new failure modes, add representative examples to your evaluation set, and rerun them as you improve prompts, tools, and application logic. Track both task outcomes and interaction quality so improvements in one area do not introduce regressions elsewhere. Over time, this becomes an evaluation flywheel: observe real behavior, expand your test coverage, improve the system, and repeat.

## References

Ray, S., Dhandhania, K., Barres, V., & Narasimhan, K. (2026). *τ-Voice: Benchmarking full-duplex voice agents on real-world domains*. arXiv. [https://arxiv.org/abs/2603.13686](https://arxiv.org/abs/2603.13686)

OpenAI. (n.d.). *Realtime Eval Guide*. OpenAI Cookbook. [https://developers.openai.com/cookbook/examples/realtime_eval_guide](https://developers.openai.com/cookbook/examples/realtime_eval_guide)

## Harness reference

This directory contains three independently usable evaluation harnesses for the same GPT Live voice assistant:
1. CRAWL: synthetic single-turn requests.
2. WALK: recorded single-turn requests.
3. RUN: simulated multi-turn conversations.

Each harness measures whether the assistant achieves the intended outcome, uses tools appropriately, and handles the spoken interaction.

Use them independently or together to progress from repeatable synthetic checks to recorded-audio robustness and full multi-turn behavior.

RUN uses a **GPT Live simulated caller with a managed Responses backend**. This caller
continuously listens and speaks alongside the evaluated assistant. The exchange
is not turn based. The caller can delegate to independent `gpt-5.6-luna`
reasoning at low effort to support its private goal and agenda; it has no application tools.

An independent semantic observer recognizes when live conversations are
resolved or terminally refused and drains remaining audio and pending work without
controlling either participant.

Caller intent and some voice-interaction metrics are inferred from the
recorded audio and transcript after the conversation.

![Diagram showing one configured voice agent evaluated through a shared foundation of task completion, tool use, and verified application state, branching to CRAWL synthetic single-turn, WALK recorded single-turn, and RUN multi-turn conversation modes.](./docs/assets/evaluation-strategy.png)

Yielding and backchannel metrics are reported only when the conversation
creates those opportunities. See the [interaction metric v2 contract](docs/metrics-contract.md)
for exact timing, response deadlines and denominators, caller-validity gates,
and compatibility with historical results.

## Contents

1. [The evaluation strategy](#1-the-evaluation-strategy)
2. [Choose an evaluation module](#2-choose-an-evaluation-module)
3. [Set up and run](#3-set-up-and-run)
4. [What each module evaluates](#4-what-each-module-evaluates)
5. [Results and metrics](#5-results-and-metrics)
6. [Bring your own agent](#6-bring-your-own-agent)
7. [Configuration and architecture](#7-configuration-and-architecture)
8. [Current scope and limitations](#8-current-scope-and-limitations)
9. [Verification](#9-verification)

## 1. The evaluation strategy

Voice-agent evaluations vary along two independent dimensions:

- **Task complexity:** one spoken request versus an interactive conversation.
- **Audio source:** synthetically generated speech versus a saved caller recording.

| Task complexity | Synthetic or simulated audio | Saved human or generated recording |
| --- | --- | --- |
| Single-turn | **CRAWL:** synthesize one request and grade the response. | **WALK:** replay one WAV and grade the response. |
| Multi-turn | **RUN:** simulate a caller across a continuous conversation. | Human-led conversation; out of scope for this harness. |

All three modules use the same GPT Live frontend and can select either
delegation architecture while keeping the same application, scenarios, and
result schema. Managed versus client-owned delegation is therefore a controlled
comparison rather than a change in the underlying business task.

Audio realism is a separate dimension, not another evaluation module. WALK evaluates the acoustic conditions already present in a saved recording, while RUN can apply reproducible conditions to simulated caller audio as the conversation unfolds. Available presets are `clean`, `noisy`, `telephony`, `background_speech`, `echo`, `packet_loss`, and `realistic`. The bundled WALK WAVs are
generated demonstration fixtures; use approved human recordings to evaluate
genuine accents, devices, and environments. Approved human recordings are
strongly preferred; synthetic WALK fixtures are a fallback.

### Choose an assistant implementation

- `--assistant responses` uses GPT Live's OpenAI-managed Responses backend and
  remains the default.
- `--assistant client` uses application-managed delegation, including
  conversation context, a customer-selected backend, application tools, and
  result injection through `session.commentary.append`.

The delegation mode is fixed for each session; switching implementations
starts a new session.

Both implementations use the same authorized instructions and application
tools. Private scenario expectations, grading criteria, and caller agenda never
enter either assistant. Client delegation prefers actual transcript events,
passes incremental timestamped conversation to the backend, and keeps backend
history under application control regardless of model provider.

After [setup](#3-set-up-and-run), run these commands to compare the two
implementations. Each starts a separate paid evaluation.

```bash
# Compare the same frontend against both delegation architectures.
uv run run-eval --scenario restaurant_booking_complete --assistant responses
uv run run-eval --scenario restaurant_booking_complete --assistant client
```

Bring an existing application or backend provider through
`OPENAI_CLIENT_ASSISTANT_ENDPOINT`, or replace the bundled OpenAI reference
adapter. See [assistant implementations](assistants/README.md).


## 2. Choose an evaluation module

| Module | Input data | Ground truth | What it evaluates |
| --- | --- | --- | --- |
| [CRAWL](crawl_harness/README.md) | Text scenarios; the harness generates caller audio. | Expected answer, tool arguments, and final application state. | One synthetic spoken request and response. |
| [WALK](walk_harness/README.md) | Existing or generated WAVs and reference transcripts. | Expected answer, tool arguments, and final application state. | One recorded spoken request and response. |
| [RUN](run_harness/README.md) | An opening request, caller persona, follow-ups, and initial state. | Expected outcome, authorized actions, and final application state. | A continuous, full-duplex conversation. |

Use CRAWL for broad functional coverage, WALK for audio robustness, and RUN
for interactive behavior. The modules are independently runnable; a customer
does not need a conversation simulator to run a useful single-turn evaluation.
CRAWL and WALK retain separate execution lifecycles.

### Data requirements

Each module owns its dataset and can be used independently:

- **CRAWL:** provide JSON scenarios containing the caller's text, expected
  answer, expected tools, and expected final state. No existing recordings
  are required. See [the synthetic example dataset](./crawl_harness/data/scenarios.json).
- **WALK:** provide the same JSON scenario structure, attaching one WAV to
  each scenario. `input.text` is the reviewed reference transcript; only the
  recording's decoded PCM samples, never its WAV container or reference text,
  are streamed to the assistant. If human audio is unavailable, generate
  reusable synthetic WAVs with controlled acoustic conditions before running
  WALK. Recording condition and metadata such as language, accent, and
  microphone are preserved in the results. See
  [the recorded-audio example dataset](./walk_harness/data/scenarios.json).
- **RUN:** provide JSON scenarios describing the opening request, initial
  application state, caller persona, possible follow-ups, expected outcome,
  required tools, and optional procedure. The harness generates and paces the
  caller's speech. See
  [the multi-turn example dataset](./run_harness/data/scenarios.json).

Expected answers, reference transcripts, expected tools, and grading criteria
are **evaluator-owned ground truth**. The RUN caller separately owns its goal,
private facts, and conditional conversation objectives. Neither evaluator-only
ground truth nor the caller's private brief is injected into the assistant's
instructions. The caller can disclose its own facts through the spoken conversation.

### Common scenario format

All three modules use the same versioned JSON contract:

```json
{
  "schema_version": "1.0",
  "scenarios": [
    {
      "id": "customer_booking",
      "title": "Book a table",
      "type": "booking",
      "interaction": "single_turn",
      "tags": ["booking"],
      "input": {
        "text": "Book a table for Maya on August 7 at 7 p.m. for two."
      },
      "application": {
        "initial_state": {}
      },
      "expected": {
        "answer": "Confirm Maya's reservation.",
        "criteria": ["Book and confirm the requested table."],
        "delegation": "required",
        "tools": {
          "required": [
            {
              "name": "create_reservation",
              "arguments": { "guest_name": "Maya", "party_size": 2 }
            }
          ]
        },
        "state": { "reservation_created": true },
        "golden_path": { "turns": 2 }
      }
    }
  ]
}
```
#### Scenario fields
Every module uses the same top-level `id`, `title`, `type`, `interaction`,
`tags`, `input`, `application`, and `expected` fields. `type` explicitly
classifies the business task independently of tag ordering; shared types
include `booking`, `availability`, `cancellation`, `clarification`,
`information`, and `refusal`.

#### Tool expectations
One caller request can require multiple ordered application tools. List each
expected call in `expected.tools.required`. CRAWL and WALK enforce those calls as an ordered tool contract. RUN treats them as preferred-tool diagnostics and, when present, uses `expected.procedure` for diagnostic procedure and order checks. Delegation can be `required`,
`forbidden`, or `optional`.

#### Tier-specific fields
WALK adds `input.recordings`; RUN uses `"interaction": "multi_turn"`, adds an
optional evaluator-owned `expected.procedure`, and adds caller-owned
`simulation_parameters`:

```json
{
  "simulation_parameters": {
    "goal": "Book the table for Maya at 7 p.m.",
    "known_facts": { "guest_name": "Maya", "time": "19:00" },
    "agenda": [
      {
        "id": "provide_name",
        "commitment": "Give the caller's name when the assistant needs it.",
        "trigger_condition": "The assistant asks who the reservation should be under.",
        "completion_condition": "The caller provides Maya as the reservation name.",
        "action": "answer",
        "facts": ["guest_name"],
        "response_hint": "Under Maya, please."
      }
    ]
  }
}
```
> **Note:** The preceding `simulation_parameters` fragment is abbreviated, not a complete valid RUN scenario. A valid RUN scenario requires at least two substantive agenda objectives, caller-owned known facts, and a golden path of at least seven turns as a scenario-quality guard. These requirements do not guarantee that a live conversation will take seven turns.

The caller model interprets objectives against the actual conversation; response
hints do not prescribe exact wording. All modules support authorized prior context
through `input.context`: `summary` extends assistant instructions, while structured
`history` becomes text-only GPT Live `input`. Startup history supports at
most 128 ordered messages and 8,192 rendered tokens; it restores text context,
not historical audio, interruptions, pending work, or hidden session state. RUN requires at least two substantive caller objectives,
caller-owned facts, and a golden path of at least seven turns; procedures are optional.

One JSON file may contain several kinds of scenarios. CRAWL selects
single-turn requests, WALK selects single-turn requests with attached
recordings, and RUN selects multi-turn conversations. Alternatively, keep a
separate dataset per independently deployed module, as the bundled examples
do. Pass either layout through the common `--data` argument.

## 3. Set up and run

### Requirements

- Python 3.12 or later and `uv`.
- Node.js 26 and npm to build the RUN viewer from source. Installed wheels
  and exported HTML work without Node.js.
- For live runs, an OpenAI API key for a project with access to GPT Live and
  the configured supporting models, plus outbound HTTPS and WebSocket access
  to the configured OpenAI endpoint.
- An audio output device only when using `--listen`; WALK recordings must be
  mono, 16-bit PCM WAV files at 24 kHz.

The harness uses the GPT Live v3 WebSocket endpoint `/v1/live/sessions` with
Bearer authentication. It sends `session.start` with the model and
configuration in `session`, then waits for `session.started` before streaming
audio. The endpoint has no model query parameter.

Audio is raw mono signed 16-bit little-endian PCM at 24 kHz. The v3 API also
supports 16 kHz PCM and 8 kHz G.711, but this harness implements only the 24 kHz
PCM path. The `telephony` preset simulates telephone-band acoustics within it.

The assistant and evaluation models have built-in defaults. Override them in
your local `.env` when necessary; [.env.example](https://github.com/openai/openai-cookbook/blob/main/examples/audio/duplex_voice_agent_evaluation/.env.example) is only a
template and is never loaded at runtime:

| Purpose | Default model | Required for |
| --- | --- | --- |
| Target voice assistant | `gpt-live-1` | All live evaluations. |
| Delegated reasoning and tools | `gpt-5.6-terra` | Scenarios requiring backend delegation. |
| Caller speech generation | `gpt-realtime-2.1-mini` | New CRAWL audio and optional synthetic WALK fixture generation. |
| Simulated caller | `gpt-live-1` | RUN's GPT Live caller frontend. |
| Caller reasoning | `gpt-5.6-luna` (low effort) | RUN caller Responses delegation; configured independently in `run_harness/config.toml`. |
| Conversation completion | `gpt-5.6-terra` | RUN's independent completion observer, enabled by default. |
| Semantic grading | `gpt-5.6-terra` | Live semantic evaluation; RUN can disable it with `--no-judge`. |

The configured models must be enabled for your API project; installing this
package does not grant model access. Verify the selected models and their
supported settings before a live run.

To generate new caller recordings, allow secure WebSockets and give your
project access to [speech generation with Realtime](https://developers.openai.com/api/docs/guides/text-to-speech#generate-speech-with-realtime).
If you copied an older `.env.example`, remove the old `OPENAI_TTS_MODEL`
override or set it to `gpt-realtime-2.1-mini`. Changing the model creates a
new CRAWL cache entry and can incur charges. WALK reuses existing WAVs.
Listen to generated recordings to check that the caller reads the scenario
as written before you compare scores. Disclose that the voice is AI-generated
if you share the audio with listeners.

If you ran the [false confirmation test](#test-whether-your-grader-catches-a-false-confirmation),
stay in the harness directory. If you have a checkout but skipped that test,
open `duplex_voice_agent_evaluation` under `examples/audio`.

Only run the next two commands if you need a new checkout.

```bash
git clone https://github.com/openai/openai-cookbook.git
cd openai-cookbook/examples/audio/duplex_voice_agent_evaluation
```

From the harness directory, install the locked dependencies.

```bash
uv sync --locked
```

For optional `--listen` playback, run `uv sync --locked --extra playback`. A normal
wheel installation is also supported. See [installation and path rules](#installed-package-and-paths)
for writable output/cache defaults, explicit environment-file selection, and
installed-package usage.

### Build the RUN viewer

From a source checkout, build the viewer before using `--visualize`, running
`run-view`, or packaging a wheel. Repeat the build after frontend changes.

```bash
npm --prefix frontend ci --ignore-scripts --no-audit --no-fund
npm --prefix frontend run build
```

Vite bundles the HTML, TypeScript, and CSS into
`run_harness/visualization/dist/index.html`. You can skip this step for
evaluations without a viewer.

### Run offline and live examples

First verify one example per module without an API key or model calls:

```bash
uv run crawl-eval --offline --no-real-time --example restaurant_003
uv run walk-eval --offline --no-real-time --example restaurant_003
uv run run-eval --offline --scenario restaurant_booking_complete --visualize
```

Offline audio is a deterministic test fixture, not natural speech or evidence
of live model quality. For live runs, copy `.env.example` to `.env` if you do
not already have one, then set `OPENAI_API_KEY` there or in your shell. Existing
shell values take precedence. See [environment-file selection](#environment-file-selection)
for the working-directory and explicit-file rules.

Live evaluation incurs API usage for the voice sessions and applicable TTS,
backend, observer, and judge calls. Start with one scenario and concurrency 1.
RUN's `--no-judge` disables post-run grading only; it does not disable the
completion observer or either voice participant's backend. Budgeting should
include those calls even though they are excluded from target-agent metrics.

The RUN commands below are alternatives.
To inspect a conversation you already recorded, [open the saved result](#visualize-a-run-conversation).

```bash
# Synthetic single-turn request.
uv run crawl-eval --example restaurant_003

# Existing single-turn WAV.
uv run walk-eval --example restaurant_003

# Simulated multi-turn date correction using the GPT Live caller.
uv run run-eval --scenario restaurant_date_correction

# Optional assistant-first call-center opening from an editable instruction file.
uv run run-eval --scenario restaurant_booking_complete \
  --assistant-opening-prompt assistants/frontend/prompts/assistant_first.txt

# Save an interactive viewer for one booking conversation.
uv run run-eval --scenario restaurant_booking_complete --visualize
```

All three evaluation commands accept either `--example` or `--scenario` to
select a single task.

When approved human recordings are unavailable, create a reusable synthetic
WALK recording before evaluation:

```bash
uv run walk-generate-audio \
  --data crawl_harness/data/scenarios.json \
  --example restaurant_003 \
  --output-data /tmp/walk-noisy/scenarios.json \
  --condition noisy

uv run walk-eval --data /tmp/walk-noisy/scenarios.json
```

Generation is separate from evaluation; `walk-eval` always streams the saved
WAV unchanged.

The bundled WALK catalog also includes one acoustic-preset variant for each
CRAWL scenario, alongside five clean baselines. The seven existing presets
cycle through the examples. Generate missing recordings for the pack with:

```bash
uv run walk-generate-audio \
  --data crawl_harness/data/scenarios.json \
  --output-data walk_harness/data/scenarios.json \
  --vary-conditions \
  --append \
  --seed 41
```

Existing WAVs are reused. Add `--force` to replace them; this may require new TTS calls.

Runs are quiet by default: the terminal shows only final pass/fail counts and
the saved results directory. Add `--verbose` to print protocol events,
per-scenario results, and RUN conversation events:

```bash
uv run crawl-eval --example restaurant_003 --verbose
uv run walk-eval --example restaurant_003 --verbose
uv run run-eval --scenario restaurant_date_correction --verbose
```

Set `[execution].verbose = true` in a module's `config.toml` to enable logs by
default. Protocol events are always saved as artifacts, regardless of terminal
verbosity.

Add `--listen` to hear the caller and assistant live in stereo:

```bash
uv run walk-eval --example restaurant_003 --listen
uv run run-eval --scenario restaurant_date_correction --listen
```

Listening and terminal events are independent; combine `--listen --verbose`
when both are useful.

Run independent scenarios concurrently:

```bash
uv run crawl-eval --concurrency 4
uv run walk-eval --concurrency 4
uv run run-eval --concurrency 4
```

Concurrency runs **different isolated scenarios in parallel**; it does not
pause a conversation, repeat a scenario automatically, or mix audio sessions.
Live listening requires `--concurrency 1`.

Check the pipeline without calling a model:

```bash
uv run crawl-eval --offline --no-real-time
uv run walk-eval --offline --no-real-time
uv run run-eval --offline --concurrency 4
```

Offline mode validates transport, tools, artifacts, and deterministic grading.
It is not a measurement of live model or semantic-judge quality.

### Installed package and paths

README commands assume the harness directory. To include the frontend in
the wheel, [build the RUN viewer](#build-the-run-viewer) before running
`uv build`. Install the wheel into a Python 3.12+ virtual
environment using `uv pip install /path/to/gpt_live_evals-0.1.0-py3-none-any.whl`.
Obtain source or wheels through your approved distribution channel; this filename
does not imply a public package release. The source lockfile uses public PyPI.
Use the installed console commands without `uv run`, or their `python -m`
equivalents. Direct execution of individual Python files and ZIP imports are
not supported.

Bundled configuration and data are discovered automatically. Paths explicitly
shown in README examples assume a checkout; supply your own config, data, and
prompt paths when using a wheel. Installed assets are read-only inputs.

| Output | Source checkout | Installed package |
| --- | --- | --- |
| Results | `<phase>_harness/results/` | `./results/<phase>/` |
| CRAWL audio cache | `crawl_harness/.audio_cache/` | `<user-cache>/gpt-live-evals/crawl-audio/` |
| WALK generation from bundled inputs | Source dataset directory | `./data/walk/`, with a generated scenario file and `audio/` directory |

`<phase>` is `crawl`, `walk`, or `run`. The user cache follows an absolute
`XDG_CACHE_HOME`, otherwise the platform's normal cache directory.
`--results-dir`, `--audio-cache-dir`, and WALK's `--output-data` select explicit
destinations. Relative CLI paths use the working directory; relative TOML
paths use that TOML file's directory. Installed runs reject output paths inside
their package directories. Existing results and caches are not moved automatically.

For wheel playback, install `'/path/to/gpt_live_evals-0.1.0-py3-none-any.whl[playback]'`.
`--listen` also needs a working output device and PortAudio; headless evaluation,
recording, grading, and viewer export do not require playback support.

### Environment-file selection

If `GPT_LIVE_EVALS_ENV_FILE` is set, it selects one exact file; a blank or
missing path is an error, but an existing empty file is valid for offline use.
Otherwise, the working-directory `.env` is selected when present, with the
harness directory `.env` as a fallback. Installed packages do not search
parent directories or `site-packages`. Only one file is loaded, and
`.env.example` is never loaded. Existing shell values win over file values;
explicit CLI options override corresponding configuration defaults.

### Troubleshooting

For authentication or model-access errors, check the API project and selected
environment file, including older shell values that may override it. For rate
limits, reduce concurrency and retry after the service's suggested delay;
quota/billing errors need separate attention. Interrupted conversations are
not resumed. A rate limit is an infrastructure error, not a failed assistant task.

A successful process exit does not mean every scenario passed. Check a nonzero
`summary.total`, `summary.failed`, and `summary.infrastructure_errors` in
`results.json`, plus each scenario's `status` and `error.stage`. Invalid input
can fail before creating a result directory. Missing WAVs or viewers may follow
a provider error; inspect the result and event trace. An audio-free trace cannot
recover a recording that was never saved.

## 4. What each module evaluates

All three modules evaluate the same configured voice agent, delegated backend,
application, and tools. They share the same task and application checks while
changing the caller input and the conversational behaviors that can be
observed.

<details>
<summary>Detailed capability matrix</summary>

| Capability | CRAWL | WALK | RUN |
| --- | --- | --- | --- |
| Answer one spoken request. | Yes | Yes | Yes, across a conversation |
| Select the correct tool and arguments. | Yes | Yes | Yes |
| Verify the actual final application state. | Yes | Yes | Yes |
| Ask for missing information without guessing. | Ask only | Ask only | Ask and continue the conversation |
| Honor a correction. | Correction inside one request | Correction inside one recording | Correction supplied in a later turn |
| Refuse unauthorized actions. | One request | One recording | Repeated caller pressure |
| Test an existing recording. | No | Yes | No |
| Follow an ordered multi-step procedure. | No | No | Yes |
| Measure inappropriate assistant interruption. | During the synthetic caller request | During the recorded caller request | Across response-eligible caller turns |
| Measure yielding to a caller interruption. | Not exercised | Not exercised | When a genuine caller interruption occurs |
| Measure backchannel handling. | Not exercised | Not exercised | When a backchannel occurs |
| Evaluate noise, echo, or telephone conditions. | Not built in | Generate or provide a conditioned WAV | `--condition <preset>` |

</details>

The restaurant is an example domain. Its application exposes
`check_availability`, `create_reservation`, and `cancel_reservation`.
Replace the assistant-owned prompts, tools, and phase-owned scenarios when
adapting the harness to another domain.

## 5. Results and metrics

Every module writes one timestamped directory with the same customer-facing
`results.json` report and supporting conversation evidence:

```text
<harness>/results/<phase>_<live-or-offline>_<timestamp>/
├── audio/
│   └── <scenario>/
│       ├── conversation.wav
│       └── conversation.transcript.txt
├── events/
│   └── <scenario>.jsonl
├── transcripts/
│   └── <scenario>.json
└── results.json
```

These are the artifacts for completed scenario results, not a guarantee for
every failed attempt. A provider or connection error can leave only a failure
entry in `results.json` and an event trace. RUN writes `viewer.html` with
`--visualize` when at least one supported conversation is available.

CRAWL additionally caches synthesized caller WAVs between runs; CRAWL and WALK
both save `input.wav` and `output.wav` per run. RUN additionally
saves `conversation.result.json` and can emit tick-level and turn-level
diagnostics with `--debug-artifacts`.

- `results.json`: run configuration, pass/fail totals, and one result per
  scenario with task, audio, and consumption metrics plus the same
  evidence-backed `assessment` and phase-appropriate `observability` summary.
- `conversation.wav`: aligned stereo conversation; caller left, assistant
  right.
- `conversation.transcript.txt`: human-readable conversation.
- `events/*.jsonl`: GPT Live, audio-timing, delegation, tool, and evaluator
  verdict events; RUN also records caller objectives and completion decisions.
- `transcripts/*.json`: detailed per-scenario evidence and grades.

Event logs remove raw audio and redact common credential fields. Transcripts,
tool arguments, and application data may remain; handle all artifacts as sensitive
customer data. See [security and artifact handling](#artifact-and-connection-safety) for custom
redaction, endpoint restrictions, permissions, retention, and safe sharing.

### Artifact and connection safety

Use HTTPS/WSS and authorization headers, never credentials in URLs. Connections
reject URL credentials, query strings, fragments, and redirects, with certificate
verification enabled. For an intentionally local service only,
`OPENAI_LIVE_ALLOW_INSECURE_LOOPBACK=true` or
`OPENAI_CLIENT_ASSISTANT_ALLOW_INSECURE_LOOPBACK=true` permits plaintext on
localhost or a literal loopback address. These flags do not disable authentication.
The separate client service needs its own random bearer token and Origin allowlist;
do not reuse an API key or send production credentials to an untrusted proxy.

Event-log redaction is best effort, not anonymization. Add field names with
`GPT_LIVE_EVALS_REDACT_FIELDS=customer_email,phone_number,reservation_code`;
matching ignores case, hyphens, underscores, and spaces. Redaction does not
rewrite audio, transcripts, results, application state, or standalone viewers,
and free-form customer information can remain.

On POSIX systems, new artifact directories use `0700` and files use `0600`;
existing parents and historical files are not recursively changed. Review ACLs,
backups, cloud sync, and Windows access controls separately. Keep output roots
private and protected against concurrent modification. There is no automatic
expiry: manage retention for results, recordings, generated datasets, caches,
and viewers. Before sharing, prepare a reviewed copy, remove unnecessary
customer data, and restrict access. Viewers can embed audio and transcripts;
do not publish them anonymously. Ordinary deletion does not guarantee secure erasure.

### Visualize a RUN conversation

If you used `--visualize`, open the printed `Viewer:` path in a browser.
The standalone `viewer.html` sits beside `results.json`. If you only have
`results.json`, use `run-view` below. Neither option repeats the evaluation.

In a source checkout, [build the RUN viewer](#build-the-run-viewer) before
using `run-view` or `--visualize`. For a new conversation, add `--visualize`
to save detailed timing traces and create the HTML file. Start with the
[single booking example](#run-offline-and-live-examples) or choose one of
the following two commands for your own data. Both commands make paid API calls.

```bash
# Use your own application, tools, prompts, and conversation scenarios.
uv run run-eval \
  --data ./customer/conversations.json \
  --visualize

# Configure the independent GPT Live caller's voice.
uv run run-eval \
  --data ./customer/conversations.json \
  --simulator-voice cedar \
  --visualize
```

The viewer is domain-independent: scenario names, conversation text, tools,
and outcomes come from your configured dataset and assistant implementation. The
bundled restaurant is only an example.

The viewer synchronizes caller and assistant audio, the transcript, overlap,
delegations, tool events, and evaluation evidence without a web server or
additional dependencies.
Each delegation can show its final backend response text and associated
application tools. Click its timeline marker to jump to the details. A backend
can answer or ask for clarification without making a tool call.
Scenarios that end in infrastructure errors are omitted. If optional
visualization fails, `results.json` is still saved and the evaluator prints
`Viewer unavailable:` without changing the evaluation outcome.

To generate a viewer from a saved RUN result, replace the path with your own.

```bash
uv run run-view --results /path/to/run/results.json
```

To inspect a saved report locally without writing another HTML file, use
the optional FastAPI server. Replace the example path with your saved results.

```bash
uv run --locked --extra viewer run-view --results /path/to/run/results.json --serve
```

Open `http://127.0.0.1:8000/`. Use `--serve 8001` to select another port,
or add `--scenario` with a scenario ID to limit the report. For an installed
wheel, install its `[viewer]` extra and run `run-view` directly. FastAPI serves
the Vite build and exposes the selected report at `/api/viewer`. Other local
processes can read this unauthenticated endpoint. Use a trusted machine and
stop the server with Ctrl+C when finished.

Detailed debug traces are optional for historical results: when they are
missing, the viewer reconstructs speaker timing from the saved stereo audio
and loads turn summaries from the existing scenario result. Missing or deleted
audio cannot be recovered. Both viewer modes include conversation audio,
transcripts, delegation targets, final backend response text, and tool
names, statuses, and recorded application arguments. The viewer filters
credential fields and excludes raw event logs, tool results, and private
session instructions. Review reports for sensitive content and share them
only with authorized recipients. Artifacts must remain inside their evaluation run
directory. Offline fixtures are labeled and contain synthetic tones, not live
speech.

The abbreviated report below comes from a deterministic offline RUN fixture.
Its audio and usage values are test data, not live model measurements; semantic
quality is unassessed. The [illustrative result report](./docs/examples/run-results.json)
also includes configuration, assessment, and tool diagnostics. Regenerate both
examples with `uv run python -m crawl_harness.tests.readme_example`.

<!-- generated-run-results:start -->
```json
{
  "schema_version": "2.0",
  "run": {
    "id": "run_offline_20260818_000000_000Z",
    "module": "run",
    "execution_mode": "offline_fixture",
    "interaction": "multi_turn",
    "dataset": "/path/to/scenarios.json",
    "configuration": {}
  },
  "summary": {
    "total": 1,
    "passed": 1,
    "failed": 0,
    "infrastructure_errors": 0
  },
  "results": [
    {
      "scenario_id": "restaurant_date_correction",
      "status": "passed",
      "metrics": {
        "task": {
          "task_completed": true,
          "semantic_quality": {
            "score": null,
            "dimensions": {}
          },
          "tool_accuracy": 1.0,
          "tool_calls": {
            "actual": 2,
            "expected": 2
          },
          "delegation_accuracy": 1.0,
          "delegations": {
            "actual": 1,
            "expected": 1
          },
          "turns": {
            "actual": 7,
            "expected": 7
          }
        },
        "audio": {
          "response_rate": 1.0,
          "response_latency_ms": 466.667,
          "interruption_rate": 0.0,
          "speaking_duration_ms": {
            "cumulative": 7060,
            "maximum": 2860
          },
          "floor_hold_silence_ms": {
            "cumulative": 3180,
            "maximum": 2220
          },
          "metrics_version": "2.0",
          "response_deadline_ms": 5000,
          "response_opportunities": {
            "caller_turn_count": 4,
            "response_eligible_count": 3,
            "response_censored_count": 0,
            "response_excluded_count": 1,
            "response_late_count": 0,
            "response_total": 3,
            "response_count": 3,
            "no_response_count": 0
          },
          "response_exclusion_reasons": {
            "caller_closing": 1
          }
        },
        "consumption": {
          "frontend": {
            "audio_duration_ms": 16800
          },
          "backend": {
            "total_tokens": 72,
            "input": {
              "total_tokens": 48,
              "text_tokens": 48
            },
            "output": {
              "total_tokens": 24,
              "text_tokens": 24
            }
          }
        }
      },
      "artifacts": {
        "conversation_audio": "audio/restaurant_date_correction/conversation.wav",
        "conversation_transcript": "audio/restaurant_date_correction/conversation.transcript.txt",
        "events": "events/restaurant_date_correction.jsonl",
        "details": "audio/restaurant_date_correction/conversation.result.json"
      },
      "error": null,
      "observability": {
        "agenda": {
          "total": 3,
          "completed": [
            "correct_date_and_provide_name",
            "provide_time"
          ],
          "skipped": [],
          "bypassed": [],
          "pending_required": []
        },
        "interaction": {
          "mode": "multi_turn",
          "audio_source": "dual_gpt_live",
          "caller_mode": "offline_fixture",
          "caller_actions": {
            "OPENING": 1,
            "SPEAK": 2,
            "STOP": 1
          },
          "attribution": "post_hoc_audio_and_transcript",
          "assistant_turns": 4,
          "caller_turns": 4,
          "delegations": 1
        },
        "completion": {
          "termination_reason": "response_completed",
          "policy": "caller_finish_tool_or_verified_outcome",
          "passed": true
        }
      },
      "validity": {
        "scope": "frontend_only_caller_delegation",
        "status": "valid",
        "target_metrics_eligible": true,
        "reason": null,
        "unexpected_delegation_count": 0,
        "delegation_ids": []
      }
    }
  ]
}
```
<!-- generated-run-results:end -->

V3 reports cumulative frontend `usage.seconds`; the harness converts the final
`session.closed.usage.seconds` to `metrics.consumption.frontend.audio_duration_ms`.
The API does not provide frontend token counts, and the harness does not infer
them from duration. Historical results can retain legacy frontend token fields.
Backend usage comes from Responses completion events and includes available
input/output, cached-input, cache-write, and reasoning tokens. Cached and
cache-write counts are subsets of input tokens, not additional tokens.
Unavailable fields are omitted; model breakdowns appear only when more than
one backend model actually contributed.

All three modules use the same core outcome assessment: agent response,
delegation policy, verified application state, authorized actions, completed
tool evidence, grounded responses, and optional semantic judging. Single-turn
CRAWL/WALK additionally enforce the expected tool contract; RUN keeps
preferred tool sequences and procedures diagnostic when the final outcome is
correct. Single-turn observability summarizes recorded or synthetic input,
tool execution, and deterministic/semantic grades. RUN additionally reports
caller-objective progress, inferred caller actions, tool evidence, and
completion decisions. Schema 2.0 stores these inferred observations under
`observability.interaction` and omits retired controller state. See
[historical viewer support](#visualize-a-run-conversation) for older results.

### Core metrics

The primary set of metrics is deliberately small and can be extended using the
saved transcript, audio, protocol events, tool calls, and application state.

| Group | Metric | What it means | Applies to |
| --- | --- | --- | --- |
| Task | `task_completed` | Whether the agent achieved the expected answer, action, and application outcome. | All modules. |
| Task | `semantic_quality` | Mean of applicable independent semantic-judge scores from 0 to 1; includes dimension-level diagnostics and supports partial credit without changing pass/fail. | Live evaluations with an assessed judge. |
| Task | `tool_accuracy` | Deterministic one-to-one matching of completed tool names and recursively normalized argument subsets, divided by the larger of expected or actual calls; missing, extra, failed, and prohibited calls lower the score. No LLM is used. | All scenarios. |
| Task | `tool_calls` | Actual versus expected tool calls, recorded as `{ "actual": 2, "expected": 2 }`. | All scenarios. |
| Task | `delegation_accuracy` | Binary correctness of the delegation decision: 1 when the agent delegates if required, refrains if forbidden, or makes either choice when optional; otherwise 0. No LLM is used. | All scenarios. |
| Task | `delegations` | Actual versus expected unique `session.delegation.created` IDs, using the same actual/expected count-pair structure. | All scenarios. |
| Task | `turns` | Actual versus expected substantive turns, using the same count-pair structure; backchannels are excluded. | Primarily RUN. |
| Audio | `response_rate` | Fraction of completed, acoustically eligible response opportunities answered by the declared first-audio deadline; censored and excluded requests have separate counts. | All modules; see the metric v2 contract. |
| Audio | `response_latency_ms` | Mean milliseconds from caller speech end to the first qualifying, deadline-timely assistant audio. Late responses remain separate evidence. | Timely answered requests. |
| Audio | `interruption_rate` | Inappropriate agent interruptions per response-eligible caller turn; lower is better. | Scenarios with observed response-eligible turns. |
| Audio | `speaking_duration_ms` | Cumulative audible agent speech and the largest audible-speech total within one agent turn, reported as `{ "cumulative": 4200, "maximum": 1600 }`; silence is excluded. | All scenarios. |
| Audio | `floor_hold_silence_ms` | Cumulative silent time and longest uninterrupted silent episode in milliseconds while an agent delegation is active, reported as `{ "cumulative": 360, "maximum": 210 }`; caller and agent speech are excluded. | All scenarios, including zero for both values when no delegation holds the floor. |
| Consumption | `frontend.audio_duration_ms` | Final cumulative GPT Live `usage.seconds`, converted to milliseconds. Legacy results may also contain frontend token fields. | All modules. |
| Consumption | `backend.total_tokens`, `backend.input`, `backend.output` | Delegated reasoning usage including available cached, text, and reasoning token breakdowns; a `models` breakdown appears only for multiple backend models. | Delegated scenarios. |

For valid attempts, task completion determines pass/fail: the assistant must achieve the
caller’s goal, reach the correct application state, avoid unauthorized
actions, satisfy explicitly `critical` procedure steps and their critical
ordering dependencies, and satisfy the independent task-understanding verdict
when a judge is enabled. The shared semantic rubric scores `task_understanding`,
`context_fidelity`, `clarification_quality`, `grounded_communication`, and
`conversational_coherence` when applicable. Under `voice-semantic-v2`, each
individual judge score is exactly **0, 0.25, 0.5, 0.75, or 1**, with explicit
severity anchors for unmet, minimally, partially, mostly, and fully satisfied
behavior. These scores provide partial-credit diagnostics without overriding
the binary outcome or adding a numeric pass threshold. Rubric definitions
are unchanged. Averages may fall between quarter points; historical scores
remain unchanged. See the [semantic scoring contract](docs/metrics-contract.md#semantic-judge-scoring)
for the anchors and version metadata.
Every judge receives the scenario's private success criteria and completed
tool executions, including returned outputs. Each scenario reports its
applicable dimension scores under `metrics.task.semantic_quality.dimensions`.
RUN attempts with unsupported caller delegation, failed or incomplete caller
Responses work, or caller reasoning still pending at the duration limit retain
diagnostic task evidence
but are excluded from target pass/fail counts as `infrastructure_error` with
`error.stage: "caller_simulation"` and an explicit `validity` object.
Supported caller Responses delegation is valid and never counts as target-assistant work.
The run summary contains only execution counts. Offline
evaluations report `null`, because no judge was called. RUN treats preferred
procedures and tool order as diagnostics; CRAWL and WALK enforce the expected
tool contract. Backchannels
and the caller's final closing are excluded from response and interruption
metrics. Audio measurements use speech detected in actual caller and
assistant PCM on the shared timeline, not transcript
timestamps, `turn.done`, or delayed protocol-event arrival. Simulator action
labels distinguish interruptions and backchannels but cannot create speech
where no audio was observed. Inapplicable metrics are `null`, not zero;
infrastructure errors are reported separately. Detailed per-turn artifacts
retain audio overlap and other diagnostic evidence outside the compact
four-metric interaction panel. RUN also retains exact speech-derived response,
yield, interruption, and backchannel evidence. Caller intent is inferred from
audio and transcripts; there are no active-control decisions explaining why
the simulated caller acted.

Live CRAWL/WALK scenarios make 1–3 semantic-judge calls; RUN makes one call
per applicable dimension and configured repetition. Judge and simulated-caller
usage is tracked separately and excluded from assistant consumption metrics.
Live session usage snapshots are cumulative: the evaluator waits for the final
assistant `session.closed` event and counts only that final snapshot,
while backend token usage is collected separately from Responses completions,
including tool continuations, and deduplicated by response ID. A socket close
alone does not establish finalization or supply final usage.
Application tools execute exactly once from completed
`response.output_item.done` function items; argument-stream completion is
observational only, and one `response.completed` may be followed by another
Responses invocation for the same delegated task.


## 6. Bring your own agent

The restaurant is a replaceable example. Customize the assistant through files,
configure models and endpoints in `.env`, and select only the delegation mode
when running an evaluation.
Keep speaking and delegation guidance in the frontend prompt; keep detailed
business procedures and tool instructions in the selected backend prompt.

```text
assistants/
  config.py                       assistant configuration and prompt loading
  resources.py                    assistant-owned prompts, tools, and fixtures
  runtime.py                      shared tool contracts and nonblocking execution
  frontend/
    transport.py                  GPT Live session protocol and WebSocket transport
    prompts/voice.txt             shared GPT Live voice-agent instructions
  responses/
    prompts/backend.txt           OpenAI-managed backend instructions
    tools/definitions.json        Responses-owned application tool schema
    tools/restaurant.py           Responses-owned application tool implementation
    tools/restaurant_facts.json   Responses-owned authorized application facts
  client/
    prompts/backend.txt           client-managed backend instructions
    tools/definitions.json        client-owned application tool schema
    tools/restaurant.py           client-owned application tool implementation
    tools/restaurant_facts.json   client-owned authorized application facts
    memory.py                     conversation context and transcript history
```

### Responses-managed delegation

Edit the shared voice prompt and the files under `assistants/responses/`,
including its own backend prompt, tool definitions, implementations, and facts.
GPT Live manages backend invocation, conversation continuity, and result
injection; your application provides the authorized tools and their execution.
Delegated Responses events arrive inside `response.event`; the adapter unwraps its `event`
and preserves the outer `delegation_id`. It collects completed function items,
returns each result with `response.item.create` and the original `call_id`, then
sends `response.create` after all required outputs. That command continues
backend work, not a voice turn. A compact `response.completed.response.output`
can be empty even when functions were requested; it is not the pending-call list.

```bash
uv run run-eval --assistant responses --data ./customer/conversations.json
```

### Client-managed delegation

Edit the shared voice prompt and the files under `assistants/client/`,
including its own backend prompt, tool definitions, implementations, and facts. Your
application receives `session.delegation.created` metadata, assembles the task
from retained caller/assistant transcripts and verified state, invokes its
backend, executes tools, and returns the result through `session.commentary.append`.
The delegation event itself contains no task text or transcript.

V3 separates context intent:

| Event | Use |
| --- | --- |
| `session.thinking.append` | Silent context that can inform later responses. |
| `session.commentary.append` | Speakable context; the model may paraphrase it. |
| `session.instructions.append` | Additional guidance for the live model. |

Each append requires plain-string `content` of at most 500 tokens and
`delegation_id`: use the original client delegation ID, or `null` for general
session context. The v2 silent `channel: "commentary"` maps to v3 **thinking**.
Silent context is not a secrecy boundary. An `*.appended` acknowledgment means
accepted context, not spoken completion or a successful application action.

GPT Live does not manage this backend conversation for you. The application
owns its conversation history, task state, and tool execution, and may use any
model provider or existing agent framework. The bundled OpenAI Responses
adapter is only one reference implementation and replays application-owned
history with `store: false`.

```bash
uv run run-eval --assistant client --data ./customer/conversations.json
```

To connect a separately deployed application, configure its endpoint in `.env`:

```dotenv
OPENAI_CLIENT_ASSISTANT_ENDPOINT=wss://agent.example.com/ws/assistant
# Same dedicated random secret configured on the remote service.
OPENAI_CLIENT_ASSISTANT_TOKEN=<your-service-token>
```

The application must authenticate the connector's bearer token before accepting
the WebSocket upgrade. Do not reuse your OpenAI API key. See the
[service setup and limits](assistants/README.md#existing-application-endpoint).
The application must implement the reference WebSocket event contract in
`assistants/client/remote.py`. It owns its prompts, backend, tools, application
state, and tool execution. The evaluator observes reported tool events and
state snapshots but never executes remote application tools. Configure any
required initial state inside the remote application; scenario fixtures and
business facts are not automatically sent to external endpoints.

All three modules accept their own scenario dataset. Replace the files under
`assistants/` to evaluate a different application; no additional profile or
configuration manifest is required.

## 7. Configuration and architecture

Each module owns one TOML file:

```text
crawl_harness/config.toml
walk_harness/config.toml
run_harness/config.toml
```

Use module configuration for dataset paths, concurrency, audio pacing, and
simulation policy. Use the selected `.env` file or shell for credentials and the shared
assistant, voice, model, delegated backend, and optional judge settings.
RUN's `[simulation]` settings `simulator_backend_model` and
`simulator_backend_reasoning_effort` configure the caller backend separately;
they do not inherit the target assistant's backend overrides.

The distribution name is `gpt-live-evals`; the console commands are unchanged.
Use `OPENAI_LIVE_*` settings and `LiveAgentSettings` in new integrations.
The old configuration keys and settings-class alias have been removed.
See [`.env.example`](https://github.com/openai/openai-cookbook/blob/main/examples/audio/duplex_voice_agent_evaluation/.env.example) for the current configuration keys.
Command-line flags override the selected module configuration:

```bash
uv run crawl-eval --max-examples 5 --concurrency 2
uv run walk-eval --config /path/to/walk-config.toml
uv run run-eval --condition noisy --scenario restaurant_booking_complete
uv run run-eval --assistant-opening-prompt assistants/frontend/prompts/assistant_first.txt
uv run run-eval --condition realistic --noise-rms 75 --packet-loss-rate 0.05
```

Relative dataset paths are resolved from the selected TOML file.

```text
crawl_harness/
  evaluate.py       synthetic single-turn evaluation
walk_harness/
  evaluate.py       recorded single-turn evaluation
  generate_audio.py reusable synthetic recordings when human audio is unavailable
run_harness/
  evaluate.py       simulated full-duplex multi-turn evaluation
  simulation/       GPT Live caller, completion observer, and conversation relay
  visualization/    RUN report export and optional FastAPI server
frontend/           Vite and TypeScript conversation viewer
assistants/
  config.py          assistant settings, prompt loading, and session selection
  resources.py       assistant-owned prompts, tools, fixtures, and application behavior
  runtime.py         shared execution contracts, tool observation, and protocol helpers
  frontend/          one GPT Live voice session and shared frontend instructions
  responses/         OpenAI-managed backend, prompt, tools, and business facts
  client/            application-managed backend, memory, prompt, tools, and business facts
shared/
  audio/             PCM, acoustic effects, conversation playback, pacing, and assets
  grading/           evaluator-owned outcomes, semantic rubrics, and task scoring
  metrics/           observed interaction, latency, evidence, and token metrics
  observability/     conversation timelines and sanitized protocol traces
  reporting/         comparable JSON reports, artifacts, and run names
  single_turn/       CRAWL/WALK execution, grading, result types, and diagnostics
  testing/           deterministic offline GPT Live protocol fixtures
  config.py          evaluation-harness configuration
  scenarios.py       common portable evaluation-scenario contract
```

Expected answers, grading criteria, preferred tools, and expected final state
belong only to the evaluator. The simulated caller separately owns its private
goal, persona, and possible follow-up replies. The evaluated assistant receives
only spoken caller audio, its configured instructions, authorized application
context, and available tools; it never receives caller-private information or
evaluation answers.

## 8. Current scope and limitations

- Live runs require approved project access to the configured models; a passing
  offline check does not establish access, live caller realism, or judge calibration.
- Existing recordings are supported for single-turn WALK evaluations; real
  human-led multi-turn conversations are not supported by this toolkit.
- The bundled WALK recordings are demonstration fixtures. Replace them with
  approved human recordings to assess accents, devices, and
  environments, or generate deterministic conditioned synthetic fixtures.
- Telephone conditions model an 8 kHz G.711 μ-law channel but do not emulate
  every SIP endpoint or carrier; echo is synthetic rather than a measured room
  response.
- Endpoint overrides require GPT Live-compatible streaming semantics.
- These harnesses use the primary WebSocket transport; WebRTC, SIP, and
  sideband integration are outside their current scope.
- V3 emits untimed audio chunks and coarse transcript frames, not `turn.done`
  or an audio-done event. The harness derives revisable turns from observed
  audio and captions; transcript frame boundaries are not exact word timings.
  See [single-turn completion](crawl_harness/README.md#response-completion)
  for the CRAWL/WALK timeout policy.
- The GPT Live caller produces continuous full-duplex conversations
  with both participants independently active. Interruption and backchannel
  intent is inferred rather than directly controlled.

## 9. Verification

Evaluation runs measure assistant behavior. The project tests verify the
harness implementation; they are not additional model evaluations.
From a source checkout, [build the RUN viewer](#build-the-run-viewer) first.
The build runs the TypeScript checks. Use the `viewer` extra for server tests.

```bash
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked --extra viewer pytest -q
```

For just the viewer DOM and server tests, run `npm --prefix frontend test`.
To edit the UI with live reload, start the [local viewer](#visualize-a-run-conversation)
on an offline fixture and run `npm --prefix frontend run dev` in another
terminal. Open the URL Vite prints. Its development proxy forwards
`/api/viewer` to port 8000. Set `VIEWER_PORT` if you chose another port.
Edit `frontend/index.html` and `frontend/src/`, then rebuild to update the
served and exported viewers. Keep the generated `dist/` directory out of Git.

For operational details, see the
[CRAWL guide](crawl_harness/README.md),
[WALK guide](walk_harness/README.md),
[RUN guide](run_harness/README.md),
and the [shared infrastructure guide](shared/README.md).
The RUN guide explains the continuous timeline, completion policy, caller models,
and assistant configuration.

See [troubleshooting](#troubleshooting) for model access,
rate limits, missing audio, and result-status interpretation. In automation,
check `results.json`: a command can exit successfully while individual scenarios
have failed or encountered infrastructure errors.
