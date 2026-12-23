# Where this sample comes from

The source harness was run on AMI meeting recordings. It saved an independent
first draft, returned requested audio clips to the model, exposed optional
acoustic checks, and retained the model's final transcript without automatic
postprocessing. This sample preserves that workflow.

| Executed component | Sample component |
| --- | --- |
| `core.py`: WAV clipping, audio input, validation, speaker examples | `common.py` |
| `transcribe.py`: verbatim transcription and diarization prompt | `diarize.py`: `PROMPT` |
| `engine.py`: draft capture, review loop, evidence delivery | `diarize.py`: Responses function-call loop |
| `audio_return_tool.py`: gain, speed, source clock, returned WAV | `audio_tools.py`: `replay()` |
| `tools_backend.py` and `features.py`: VAD and speaker comparisons | `acoustic_tools.py` |
| `postprocess.py` and `alignment_library.py`: bounded timestamp-only alignment | `acoustic_tools.py` and `alignment_core.py` |

The original run used a Codex relay and precomputed AMI features. This package
uses ordinary Python function handlers and computes acoustic evidence on demand.
It generalizes recording paths, window lengths, model configuration, output
locations, and speaker examples. It strengthens timestamp validation and skips
annotations such as `[inaudible]` during alignment.

Speaker examples are encoded from their extracted clips, and VAD state starts
fresh in each window. These changes can produce different evidence from the
original full-recording feature cache. The sample is not an exact reproduction
of the benchmark scores or its request budget. No reference annotations, known
speaker count, or benchmark transcripts are sent to the model.

`SOURCE_MANIFEST.json` records hashes of the upstream code used for extraction.
The sample folder contains application source and the AMI audio/reference samples
listed in `samples/ami/manifest.json`. The four eight-minute WAVs match the
executed harness's frozen input hashes; the 16-second clip is byte-for-byte
identical to the cookbook's worked-example audio. The manifest records original
timestamps, public source URLs, and file hashes. See
[sample attribution](samples/ami/ATTRIBUTION.md) for the data license and modifications.
The sample folder has no account IDs, private endpoints, checkpoint defaults,
credentials, or model-run traces.

## Evaluation

The optional evaluator is a new offline stage. It uses JiWER for word edit
distance and pyannote.metrics for DER. It does not call a model or expose
reference annotations to inference. The AMI converter follows the executed
benchmark's human-word/utterance parser and keeps separate RTTM intervals for DER.
The NIST scorer was used for validation locally; it is not bundled in this repo.
The three JSON files under examples/ are invented test fixtures.
