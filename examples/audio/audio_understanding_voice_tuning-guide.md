# Guide on Evaluating & Tuning GPT-Live Conversations with Audio Understanding

## Introduction

Testing a voice assistant across prompts, languages and longer conversations can produce more audio than you can manually review. Pronunciation errors, awkward pauses and changes in vocal character can be easy to miss, and reviewing the transcript alone may not reveal them.

Audio understanding lets developers send live or recorded audio directly to OpenAI’s frontier models. The models can understand what is said, how it is spoken and other sounds in the recording. This lets you evaluate the recordings themselves and automate listening checks for:

- Accent, regional fit and pronunciation
- Pacing, pauses, intonation and naturalness
- Voice consistency across turns
- Language changes and spoken accuracy
- Turn-taking and response timing
- Audio artifacts, such as clipping or broken words

This cookbook shows how to automate these listening checks, use the findings to revise a voice or prompt, and test whether the next recording improves. We use a fictional shopping assistant as the running example, with recordings in Hindi, Spanish and Arabic. The process can help you uncover issues and experiment with improvements even in languages you don’t speak.

The focus is spoken language, pronunciation, dialect and delivery. For evaluation of task completion, delegation and tool execution, see the broader [GPT-Live evaluation guide](https://developers.openai.com/cookbook/examples/audio/voice_agent_evaluation).

## Code

The [audio understanding notebook on GitHub](https://github.com/openai/openai-cookbook/blob/main/examples/audio/audio_understanding_voice_tuning/audio_understanding_voice_tuning.ipynb) puts this process into practice with runnable examples for conversation evaluation, voice design and pronunciation correction. You can run the saved examples without API calls; generating and evaluating new audio are separate opt-in steps. The [README](https://github.com/openai/openai-cookbook/blob/main/examples/audio/audio_understanding_voice_tuning/README.md#quick-start) explains installation, model access and credentials.

## The audio evaluation loop

The loop begins with a recording and a listening target. For the shopping assistant, that target might be natural phrasing or a name pronounced correctly throughout a reply. Audio understanding can identify a phrase that appears to miss the target, giving the next prompt revision a specific problem to address.

The process moves through four stages:

1. **Recording.** GPT-Live produces a passage or conversation with the current voice and system prompt, establishing the baseline.
2. **Evaluation.** Audio understanding assesses that recording against the rubric and returns an explanation, with timestamps for problems.
3. **Revision.** The listening evidence gives a prompt change a specific purpose, such as correcting a vowel or improving phrase rhythm.
4. **Comparison.** The original and revised configurations receive the same inputs. A promising version then moves on to material that was not used during tuning.

The revision takes a different form depending on the problem. A voice-design change produces another saved voice from a revised description. A pronunciation cue can be tested in the GPT-Live instructions while the existing voice stays fixed. In both cases, the next recording reveals whether the intended change is audible.

<!-- Native HTML keeps the workflow responsive in the Cookbook Markdown renderer.
     All styles are scoped to this figure; theme colors inherit from the page.
     Keep the figure HTML contiguous: blank lines can turn indented HTML into code blocks. -->
<figure
  class="voice-workflow"
  id="voice-workflow"
  aria-label="Voice design and pronunciation correction workflow"
>
  <div class="flow">
    <div class="pair start">
      <div class="step">
        <strong>Design a new voice</strong>
        <p>Use prompt-to-voice to create a candidate from a description.</p>
      </div>
      <div class="step">
        <strong>Correct pronunciation</strong>
        <p>Keep the existing voice. Choose a word and how it should sound.</p>
      </div>
    </div>
    <div class="join" aria-hidden="true">
      <span class="down"></span><span class="down"></span>
    </div>
    <div class="record">
      <div class="step shared">
        <strong>GPT-Live</strong>
        <p>Record a passage or reply.</p>
      </div>
      <span class="return left" aria-hidden="true"><span>Retry</span></span>
      <span class="return right" aria-hidden="true"><span>Retry</span></span>
    </div>
    <div class="evaluate">
      <span class="retry-label" aria-hidden="true"
        >Retry</span
      >
      <div class="down" aria-hidden="true"></div>
      <div class="step shared">
        <strong>Audio understanding</strong>
        <p>Listen for the target quality. Keep the result or test an edit.</p>
      </div>
      <div class="fork" aria-hidden="true">
        <span class="down"></span><span class="down"></span>
      </div>
    </div>
    <div class="pair changes">
      <div class="step">
        <strong>Revise the description</strong>
        <p>Create a new voice ID. Compare both voices on a fresh passage.</p>
      </div>
      <div class="step">
        <strong>Add a session cue</strong>
        <p>Keep the same voice ID. Reread the original passage with the cue.</p>
      </div>
    </div>
    <p class="sr-only">
      After either edit, return to GPT-Live to record again and compare the
      results.
    </p>
  </div>
</figure>

<style>
.voice-workflow {
    container-type: inline-size;
    margin: 2rem 0;
    width: 100%;
    color: var(--color-text, inherit);
    font-size: 0.9375rem;
    font-family: inherit;
    line-height: 1.5;
    --wire: color-mix(in srgb, currentColor 57%, transparent);
    --rule: color-mix(in srgb, currentColor 19%, transparent);
    --rail: 1.5rem;
    --space: 2.25rem;
  }
  .voice-workflow .flow {
    margin-inline: 1px;
  }
  .voice-workflow .pair {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1.25rem;
    padding-inline: var(--rail);
  }
  .voice-workflow .step {
    position: relative;
    border: 1px solid var(--rule);
    border-radius: 6px;
    padding: 1rem 1.25rem;
  }
  .voice-workflow .step strong {
    display: block;
    font-weight: 550;
    font-size: 1rem;
    letter-spacing: -0.015em;
    color: inherit;
  }
  .voice-workflow .step p {
    margin: 0.25rem 0 0;
    color: var(--color-text-secondary, color-mix(in srgb, currentColor 75%, transparent));
    text-wrap: pretty;
  }
  .voice-workflow .shared {
    width: 60%;
    margin-inline: auto;
    background: var(--color-surface-secondary, color-mix(in srgb, currentColor 5%, transparent));
    text-align: center;
  }
  .voice-workflow .shared p {
    text-wrap: balance;
  }
  .voice-workflow .record,
  .voice-workflow .evaluate,
  .voice-workflow .fork,
  .voice-workflow .changes {
    position: relative;
  }
  .voice-workflow .down {
    position: relative;
    display: block;
    width: 1px;
    height: var(--space);
    margin-inline: auto;
    background: var(--wire);
  }
  .voice-workflow .down::after,
  .voice-workflow .return::after {
    content: "";
    position: absolute;
    width: 8px;
    height: 8px;
    border-right: 1.5px solid var(--wire);
    border-bottom: 1.5px solid var(--wire);
  }
  .voice-workflow .down::after {
    left: 50%;
    bottom: 1px;
    transform: translateX(-50%) rotate(45deg);
  }
  .voice-workflow .join,
  .voice-workflow .fork {
    display: flex;
    justify-content: space-between;
    width: calc(50% - var(--rail) + 0.625rem);
    margin-inline: auto;
  }
  .voice-workflow .join .down,
  .voice-workflow .fork .down {
    margin: 0;
  }
  .voice-workflow .fork {
    height: calc(var(--space) + 0.625rem);
    align-items: flex-end;
  }
  .voice-workflow .fork::before,
  .voice-workflow .fork::after {
    content: "";
    position: absolute;
    inset: 0 50% 50% auto;
    border-right: 1px solid var(--wire);
  }
  .voice-workflow .fork::after {
    inset: 50% 0 auto;
    border-top: 1px solid var(--wire);
    height: 0;
  }
  .voice-workflow .fork .down {
    height: 50%;
  }
  .voice-workflow .return {
    position: absolute;
    top: 50%;
    bottom: 0;
    width: 20%;
    border-top: 1px solid var(--wire);
    display: flex;
    justify-content: center;
  }
  .voice-workflow .return span {
    position: absolute;
    bottom: calc(100% + 0.375rem);
    color: var(--color-text-secondary, color-mix(in srgb, currentColor 75%, transparent));
    font-size: 0.8125rem;
  }
  .voice-workflow .return.left {
    left: 0;
    border-left: 1px solid var(--wire);
    border-top-left-radius: 7px;
  }
  .voice-workflow .return.right {
    right: 0;
    border-right: 1px solid var(--wire);
    border-top-right-radius: 7px;
  }
  .voice-workflow .return.left::after {
    top: -4.5px;
    right: 2px;
    transform: rotate(-45deg);
  }
  .voice-workflow .return.right::after {
    top: -4.5px;
    left: 2px;
    transform: rotate(135deg);
  }
  .voice-workflow .evaluate::before,
  .voice-workflow .changes::before,
  .voice-workflow .changes::after {
    content: "";
    position: absolute;
    inset: 0;
    border-inline: 1px solid var(--wire);
    pointer-events: none;
  }
  .voice-workflow .changes::before,
  .voice-workflow .changes::after {
    bottom: 50%;
    width: var(--rail);
    border-bottom: 1px solid var(--wire);
  }
  .voice-workflow .changes::before {
    right: auto;
    border-right: none;
    border-bottom-left-radius: 7px;
  }
  .voice-workflow .changes::after {
    left: auto;
    border-left: none;
    border-bottom-right-radius: 7px;
  }

  .voice-workflow .retry-label {
    display: none;
  }

  /* On small screens the alternatives share a divider and one return path. */
  @container (max-width: 575px) {
    .voice-workflow .flow {
      --rail: 1.625rem;
      --space: 1.75rem;
      padding-right: calc(var(--rail) + 0.75rem);
    }
    .voice-workflow .pair {
      display: block;
      padding: 0;
      border: 1px solid var(--rule);
      border-radius: 6px;
    }
    .voice-workflow .step {
      padding: 0.8rem 0.9rem;
      font-size: 0.875rem;
    }
    .voice-workflow .pair .step {
      border: 0;
      border-radius: 0;
    }
    .voice-workflow .pair .step + .step {
      border-top: 1px solid var(--rule);
    }
    .voice-workflow .step strong {
      font-size: 0.9375rem;
    }
    .voice-workflow .shared {
      width: 100%;
    }
    .voice-workflow .join,
    .voice-workflow .fork {
      width: 1px;
      height: var(--space);
    }
    .voice-workflow .fork .down {
      height: 100%;
    }
    .voice-workflow .join .down + .down,
    .voice-workflow .fork .down + .down,
    .voice-workflow .fork::before,
    .voice-workflow .fork::after,
    .voice-workflow .return.left,
    .voice-workflow .changes::before {
      display: none;
    }
    .voice-workflow .return.right {
      width: var(--rail);
      right: calc(-1 * var(--rail));
    }
    .voice-workflow .return span {
      display: none;
    }
    .voice-workflow .evaluate::before {
      left: auto;
      right: calc(-1 * var(--rail));
      border-left: none;
    }
    .voice-workflow .changes::after {
      right: calc(-1 * var(--rail) - 1px);
      top: -1px;
      bottom: 0;
      height: 50%;
    }
    .voice-workflow .retry-label {
      display: block;
      position: absolute;
      right: calc(-1 * var(--rail));
      top: 50%;
      transform: translate(50%, -50%);
      writing-mode: vertical-rl;
      color: var(--color-text-secondary, color-mix(in srgb, currentColor 75%, transparent));
      font-size: 0.75rem;
      padding-block: 0.125rem;
      padding-inline: 0.375rem;
    }
  }

  .voice-workflow,
  .voice-workflow *,
  .voice-workflow *::before,
  .voice-workflow *::after {
    box-sizing: border-box;
  }
  .voice-workflow .retry-label {
    background: light-dark(#fff, #000);
  }
  .voice-workflow .sr-only {
    position: absolute;
    width: 1px;
    height: 1px;
    padding: 0;
    margin: -1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
    border: 0;
  }
</style>

<a id="choose-what-belongs-in-each-prompt"></a>

### Voice selection and session instructions

The voice a caller hears comes from the voice you choose and the instructions you give it. A [built-in voice](https://developers.openai.com/api/docs/guides/live-conversations#voice-options) provides a useful starting point for testing the experience and a baseline for comparing alternatives.

Eligible customers can also [create a custom voice from a recording](https://developers.openai.com/api/docs/guides/custom-voices#create-a-voice-from-a-recording), using a consent recording and a short reference sample of the speaker’s voice. The **reference sample must be 60 seconds or less**. An hour-long catalogue of medical pronunciations cannot be uploaded as that sample. This limit applies to the recording used to create the voice. Pronunciation cues can still be tested in the GPT-Live session instructions, with representative names and terms in the evaluation cases.

[Prompt-to-voice](https://developers.openai.com/api/docs/guides/custom-voices#create-a-voice-from-a-description) offers another route: describe the vocal character, pitch, texture, accent and rhythm you want, and create a saved voice from that description. No reference speaker recording is needed. This suits an application that needs an original persona or wants to explore different voice designs.

An optional `script_hint` supplies up to 2,000 characters of representative speech for voice creation. For a bilingual voice, it can include both languages. This sample text stays separate from the GPT-Live session instructions. [Creation parameters](https://developers.openai.com/api/docs/guides/custom-voices#create-and-save-the-voice)

Whichever voice you choose, the [GPT-Live session instructions](https://developers.openai.com/api/docs/guides/live-prompting#personality) guide its role, interaction rules, language choices and delivery. For the prompt-to-voice workflow used here, the two prompts have these responsibilities:

| Input | What to describe | Example for the shopping assistant |
| :--- | :--- | :--- |
| Prompt-to-voice description | Vocal character, pitch, texture, accent and usual rhythm in each supported language. | A warm adult voice that speaks connected Khaleeji Arabic and fluent English, with the same vocal character in both languages. |
| GPT-Live system prompt | The assistant's role, language policy, answer length, interaction rules and delivery instructions. | Continue in the selected language through acknowledgments, answers and closing phrases. |

Some qualities, such as pace, tone and expressiveness, are influenced by both the voice and the session instructions. The actual combination needs to be heard in the conversations the application will handle.

Audio understanding provides listening evidence for choosing the next edit. If the voice fits the brief but mispronounces a name, a session cue is a useful experiment while keeping the voice fixed. If the overall accent or rhythm misses the target, a revised voice description is another control to test. Voice and system-prompt changes can be evaluated separately, then together, using the same test inputs and rubric.

This is why the cookbook pairs prompt-to-voice with audio understanding: the voice description gives us something to revise, and the recorded speech gives us something to assess. Each new creation returns a new voice ID, so the candidate still needs repeated comparisons and fresh conversation tests. Saving its description, sample text, voice ID and session instructions keeps the evidence attached to the configuration that produced it.

## Examples

Our shopping assistant gives us three ways to explore voice tuning. We start small by adjusting how an existing voice pronounces certain words through the session instructions. We then work on the voice prompt to create a Spanish voice with the regional pronunciation we want. Finally, we evaluate whether a bilingual assistant maintains its Arabic dialect across a multi-turn conversation.

<a id="example-2-correct-a-hindi-pronunciation"></a>

### Example 1: Correct a Hindi pronunciation

In this first example, we test the correct pronunciation of the Hindi word Lakshmi (लक्ष्मी). The intended ending is “mee,” but the audio understanding model hears something closer to “my” in the first recording. We use this feedback to test a pronunciation cue in the session instructions, keeping the same voice.

<iframe id="hindi-comparison" src="audio_understanding_voice_tuning/recorded-listening-examples/hindi.html" title="Hindi pronunciation comparison" width="100%" height="590" style="border:0; display:block; margin-bottom:24px;" loading="lazy" sandbox="allow-scripts"></iframe>

While iterating, preserve the original instructions and change only the pronunciation cue. Validate the audio understanding model’s judgments with human review, and test varied scenarios to check that the pronunciation holds across sessions.

<a id="example-1-design-a-spanish-voice"></a>

### Example 2: Design a Spanish voice

For our Spanish customers, our shopping assistant needs a warm, natural voice with central/northern Peninsular Spanish pronunciation. Three candidates read the same shopping passage using different prompt-to-voice descriptions: general Spanish, a named region, and specific pronunciation cues.

#### Findings

The comparison below shows the model’s findings, changes to the voice description and resulting recordings.

<iframe id="spanish-comparison" src="audio_understanding_voice_tuning/recorded-spanish-voice-design/comparison.html" title="Compare three Spanish voices: prompts, recordings and audio understanding judgments" width="100%" height="1050" style="border: 1px solid #dedce1; border-radius: 8px; display: block; margin-bottom: 24px;" loading="lazy" sandbox="allow-scripts"></iframe>

**Takeaway:** The candidate with specific cues receives 5/5 for regional fit in all three excerpts, compared with 2/5 for the region-only candidate. Naturalness remains 4/5 across all three voices. Codex can run these comparisons and surface the relevant moments; listeners familiar with the target variety should review the model’s judgments and test fresh passages.

### Example 3: Assess Arabic dialect consistency in a bilingual assistant

GPT-Live is natively multilingual: it can understand and respond in multiple languages and switch between them during a conversation. [System instructions](https://developers.openai.com/api/docs/guides/live-prompting#personality) guide when a language switch is appropriate and which speaking style the assistant should maintain.

Khaleeji Arabic, also called Gulf Arabic, is a group of closely related Arabic varieties spoken in the Gulf region.

Our shopping assistant should understand callers using Egyptian, Levantine or other Arabic varieties while keeping its own Arabic speech consistently Khaleeji. Longer calls test whether this holds through follow-ups, corrections, mixed phrasing, unfamiliar terms and late-call acknowledgments or closings.

Each replay uses the same caller recordings, facts and rubric in a fresh GPT-Live session for the full call. Audio understanding checks complete replies for Khaleeji word choice, pronunciation and rhythm, with timestamps for review by listeners familiar with Khaleeji Arabic. Comprehension and factual accuracy remain separate checks.

In these two five-turn calls, the same tuned GPT-Live 1.1 voice helps a caller choose coffee, change to decaf, check the price of two bags, plan for delivery and recap the order. The synthetic caller speaks Egyptian Arabic in one call and Levantine Arabic in the other.

#### Findings

<iframe id="arabic-comparison" src="audio_understanding_voice_tuning/recorded-listening-examples/arabic.html" title="Khaleeji Arabic conversation comparison" width="100%" height="740" style="border:0; display:block; margin-bottom:24px;" loading="lazy" sandbox="allow-scripts"></iframe>

<!-- Keep each comparison's existing styling while following its content height. -->
<script id="audio-comparison-resize">
(() => {
  const frames = new Map(['hindi-comparison', 'spanish-comparison', 'arabic-comparison']
    .map(id => [id, document.getElementById(id)]));
  window.addEventListener('message', event => {
    const frame = frames.get(event.data?.viewer);
    if (!frame || event.source !== frame.contentWindow ||
        event.data?.type !== 'audio-perception-viewer-resize') return;
    const height = event.data.height;
    if (!Number.isFinite(height) || height < 100 || height > 30000) return;
    const style = getComputedStyle(frame);
    const borders = style.boxSizing === 'border-box'
      ? parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth)
      : 0;
    frame.style.height = Math.ceil(height + borders) + 'px';
  });
  frames.forEach(frame => {
    if (!frame) return;
    const requestHeight = () => frame.contentWindow.postMessage(
      {type: 'audio-perception-request-resize'}, '*');
    frame.addEventListener('load', requestHeight);
    requestHeight();
  });
})();
</script>

## Evaluation strategy

Start with a clear definition of what good pronunciation, accent and voice quality sound like for your application.

### 1. Create a rubric for your use case

A useful rubric describes what your listeners need from the assistant. For customer support, that might mean accurate details and a clear next step. For tutoring, pronunciation and speaking pace may matter more. A multilingual service may also need explicit rules for choosing a language and maintaining a regional variety.

Each selected criterion needs an observable definition of success and, where relevant, a target description or reference.

| Criterion | What to assess |
| :--- | :--- |
| Task and instruction fidelity | Whether the reply preserves required facts, names, quantities and units, and follows the requested scope. Application records establish which actions were completed. |
| Pronunciation and intelligibility | Whether important words match an accepted pronunciation and are understandable to the intended audience, allowing valid variants. |
| Naturalness and pacing | Connected phrases, suitable rhythm, meaningful pauses and complete endings. |
| Speaker consistency | How consistently the generated voice maintains its vocal character across available comparison recordings. This concerns vocal presentation, not a real person's identity. |
| Audio quality | Audible problems such as clipping, echo, metallic sounds or broken words. |
| Interaction behavior | Appropriate acknowledgments, yielding and recovery, with event and playback timing for checks that depend on when speech occurred. |
| Language policy, when applicable | Whether the whole reply follows the application's rules for selecting and changing languages. |
| Regional or style fit, when required | How wording, pronunciation and register match the specified regional or stylistic target. |

For example, naturalness might receive a Full pass for connected phrases and meaningful pauses, a Partial pass for one awkward pause, and a Fail for repeated breaks that make the speech hard to follow. The acceptance rule also belongs in the rubric, so it is clear from the outset which criteria must receive a Full pass.

Two other labels handle cases where a verdict would be misleading. **Insufficient evidence** means the recording or reference is too limited to support a judgment. **Not applicable** means the criterion does not apply. Neither counts as a pass. A short generic phrase, for example, may reveal little about a specific dialect, while speaker consistency depends on suitable comparison speech.

### 2. Set up and calibrate the judge

- **What the judge receives.** The judge receives the recordings in conversation order, together with the expected behavior and reference facts or pronunciations.

- **What stays hidden.** Candidate names, generation prompts and earlier grades are withheld because they could influence the listening assessment.

- **What makes judgments reviewable.** Its explanation and timestamps give a human reviewer a way to check each judgment against the recording.

**Calibrate against human listening.** Recordings that include clear successes, failures and ambiguous cases reveal where the judge and listeners familiar with the task disagree. Replaying those cases often exposes an unclear criterion or a missing reference.

> **Keep the comparison consistent.** Once the rubric and evaluator settings are settled, they stay fixed for the comparison. A later rubric change requires both baseline and candidate to be graded again.

In our example, the shopping assistant’s [profile](audio_understanding_voice_tuning/fixtures/evaluation_profile.json) supplies its language policy and Khaleeji target. The [judge instructions](https://github.com/openai/openai-cookbook/blob/main/examples/audio/audio_understanding_voice_tuning/prompts/conversation_judge.md) connect that profile to the evaluation.

### 3. Diagnose audible failures and choose a prompt edit

- **An unexpected language switch.** Suppose an English answer gives the right information but ends with an Arabic phrase. This suggests a language-policy experiment.

- **Delivery or pronunciation problems.** In another recording, the Arabic wording may be appropriate while the phrasing sounds broken up or the vowels differ from the intended regional pronunciation. This calls for a closer look at delivery or voice design.

When both issues occur, **test the voice and system-prompt edits separately** before trying them together. Keep the saved voice fixed for each system-prompt comparison and use the same caller recordings and reference facts. The notebook provides the [comparison matrix](https://github.com/openai/openai-cookbook/blob/main/examples/audio/audio_understanding_voice_tuning/audio_understanding_voice_tuning.ipynb#7-compare-voice--prompt-candidates-on-development-conversations).

> **Keep the listening assessment separate from prompt revision.** The first judge hears the audio with the listening target and reference facts. A later proposal step sees the generation prompts and suggests an edit grounded in the reported turn and phrase.

### 4. Compare results and validate

#### Read the results

Once both versions have been evaluated on the same cases and repeats with the same rubric, the scorecard shows where a revision helped and where it introduced a tradeoff.

A reply might stay in the right language but lose the pronunciation or rhythm that made the original voice work well. Language behavior, factual accuracy and voice quality should therefore remain separate. The totals also need to be read alongside individual failures: fewer wrong-language replies overall could still mean worse performance in one language. [Scorecard definitions](https://github.com/openai/openai-cookbook/blob/main/examples/audio/audio_understanding_voice_tuning/audio_understanding_voice_tuning.ipynb#9-build-the-final-evaluation-comparison-table)

#### Validate on fresh conversations

Held-out evaluation tests whether the selected voice and prompts hold up on conversations kept out of tuning. The configuration should remain fixed, and the test set should include longer calls to check whether language choice, pronunciation or vocal character changes over time. [Held-out calls and stress tests](https://github.com/openai/openai-cookbook/blob/main/examples/audio/audio_understanding_voice_tuning/audio_understanding_voice_tuning.ipynb#8-validate-frozen-candidates-with-human-review-held-out-calls-and-stress-tests)

**Human listeners** familiar with the languages and regional variety should assess representative recordings using the same rubric. Disagreements with the automated judge can then be investigated through playback. When a validation failure leads to another prompt edit, that material becomes part of tuning, and the next validation needs fresh conversations.

## Iterate on prompts with Codex

Codex can carry this process through successive development experiments. The rubric, test cases and allowed prompt changes define the work, while a limit on the number or cost of runs keeps it bounded. In goal mode, Codex can continue toward a specified result until it reaches the target or the run budget. An example request is:

> Use goal mode to tune this bilingual assistant's GPT-Live system prompt and prompt-to-voice description. Continue until every applicable development criterion receives a Full pass. Preserve language consistency in both directions, pronunciation, dialect quality and facts. Save every configuration, recording and assessment. Stop after ten comparison rounds if the target remains unmet, and report the failures and unknowns.

Reaching that development target leads back to the [validation process above](#4-compare-results-and-validate), where the selected configuration is tested on material kept out of tuning. [Using Goals in Codex](https://developers.openai.com/cookbook/examples/codex/using_goals_in_codex)

<!-- Embedded comparison assets (build-only; not displayed).
The Cookbook website copies assets referenced in this Markdown, but does not
follow dependencies inside iframe HTML. Keep these references when changing the
viewers. Image-reference syntax also includes their shared CSS and JavaScript in
the asset copy; the HTML comment keeps them out of the rendered article.

![Listening example stylesheet](audio_understanding_voice_tuning/recorded-listening-examples/listening.css)
![Listening example script](audio_understanding_voice_tuning/recorded-listening-examples/listening.js)
[Hindi baseline recording](audio_understanding_voice_tuning/fixtures/audio/lakshmi-before.wav)
[Hindi pronunciation cue recording](audio_understanding_voice_tuning/fixtures/audio/lakshmi-after.wav)
[Spanish baseline recording](audio_understanding_voice_tuning/fixtures/audio/spanish-baseline.wav)
[Spanish Peninsular recording](audio_understanding_voice_tuning/fixtures/audio/spanish-peninsular.wav)
[Spanish Madrid recording](audio_understanding_voice_tuning/fixtures/audio/spanish-madrid.wav)
[Arabic Egyptian caller recording](audio_understanding_voice_tuning/fixtures/audio/khaleeji-egyptian-caller.mp3)
[Arabic Levantine caller recording](audio_understanding_voice_tuning/fixtures/audio/khaleeji-levantine-caller.mp3)
-->
