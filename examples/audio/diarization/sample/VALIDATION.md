# Original sample validation

These results describe the earlier harness and dependency versions. Run the [current example](README.md#try-the-bundled-ami-worked-example) to measure the latest setup.

The sample was checked on macOS ARM64 with Python 3.12.13. These
checks establish that the application runs and preserves its data contracts;
they do not establish diarization accuracy.

| Check | Result |
| --- | --- |
| Seven offline integration tests | Passed: actual replay bytes, source-clock budgets, partial results, call limits, overlapping intervals, voice-example continuity, and recording offsets. |
| Fresh API run on a 16-second AMI IS1009a clip | Completed four model calls and two audio replays. Saved five initial segments and six final segments. |
| Audio delivery in that API run | Replay file hashes matched the clips attached before subsequent completed model responses. |
| Silero VAD on the same clip | Returned nine candidate speech intervals. |
| ECAPA speaker comparison | Returned evidence for six segments; also passed after downloading the pinned public weights into an empty cache. |
| Bounded wav2vec2 CTC alignment | Aligned six segments while preserving all words, speaker labels, and row order. |
| Source checks | Python lint checks and source-package inspection passed. |
| Fourteen evaluator checks | Passed: known WER/DER errors, arbitrary labels, label-independent WER tie ordering, overlapping speech, same-speaker interval unions, per-side collars, both standard DER graders on every run, collars removing all reference speech, zero denominators, partial runs, invalid timestamps, normalization, HTML escaping, and draft offsets. |
| Saved AMI IS1009a, original seconds 419–435 | Human word/utterance XML plus word-only RTTM: draft WER 40.48%, final WER 38.10%; draft strict DER 27.11%, final strict DER 28.00%. |
| Same AMI run, DER ±250 ms | Draft 17.13%, final 16.73%; 12.49 scored reference speaker-seconds after removing boundary collars. Both graders include overlap. |
| Independent DER comparison | Draft and final component times matched NIST md-eval-22 at zero and 250 ms collars to within 0.011 s (the scorer prints rounded times). Reference-versus-reference DER was zero. |
| Comparison viewer | Reference/draft/final columns, time filtering, and seeking into the matching 16-second WAV were verified in the browser. |

The live API run used an access-enabled audio understanding project. Model access
and supported request fields must be checked for the project and model you use.
The optional acoustic tools were exercised separately on the real clip; the
live API run exercised the replay workflow. Multi-window continuity was tested
with scripted API responses. Python 3.11, Linux, and Windows were not exercised
in this validation run.

The saved AMI walkthrough in the cookbook came from the earlier benchmark.
The fresh sample run used only its 16-second excerpt, without the earlier
window's voice examples, so its speaker IDs and first draft can differ. Neither
run is a general accuracy benchmark for this package. The evaluator check above
scores the saved fresh-run output on just 16 seconds, with 42 normalized reference
words and 18 reference speaker-seconds for exact DER (12.49 with the ±250 ms
collar). Overlapping speakers contribute separate
time. WER and DER ±250 ms improved while exact DER worsened; the final output is
not assumed correct.
This was offline scoring, with no additional inference calls.
The sample folder includes the four eight-minute AMI recordings used by the cookbook,
plus its 16-second worked-example clip and matching human reference JSON files.
The four long WAVs match the frozen benchmark input hashes. The short WAV is
byte-for-byte identical to the cookbook audio, and its reference matches the
one used for the scores above. All five WAVs preserve the original PCM samples
at the manifest's offsets. Request IDs, account configuration, and model-run
outputs are not bundled.
