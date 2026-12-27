# Bundled AMI recordings

These are the four eight-minute excerpts used by the cookbook, plus its
16-second worked-example clip. All files are mono, 16 kHz, 16-bit PCM WAV.
Every WAV has a `.reference.json` file with the same stem.

| File | Original meeting time | Duration |
| --- | --- | --- |
| [EN2002a-13m51s-21m51s.wav](EN2002a-13m51s-21m51s.wav) | 13:51–21:51 | 8 minutes |
| [ES2004a-04m44s-12m44s.wav](ES2004a-04m44s-12m44s.wav) | 04:44–12:44 | 8 minutes |
| [IS1009a-02m59s-10m59s.wav](IS1009a-02m59s-10m59s.wav) | 02:59–10:59 | 8 minutes |
| [TS3003a-08m32s-16m32s.wav](TS3003a-08m32s-16m32s.wav) | 08:32–16:32 | 8 minutes |
| **[IS1009a-06m59s-07m15s.wav](IS1009a-06m59s-07m15s.wav)** | **06:59–07:15 — worked example** | **16 seconds** |

The short clip also appears at **240–256 seconds** in the longer IS1009a
excerpt. It is included separately for a quick first run. Running the longer
file lets the harness carry speaker examples from the first four-minute window
into the second; running the short file alone starts without that context.

Reference timestamps start at zero for their matching WAV. The `segments`
field contains human words grouped into annotated utterances for WER. The
`diarization_segments` field contains word-only RTTM speech intervals for DER.
Keep the references outside the model's input and use them only for evaluation.

See the [root README](../../README.md#try-the-bundled-ami-worked-example) for
commands. [manifest.json](manifest.json) records source offsets, URLs, and
SHA-256 hashes. [ATTRIBUTION.md](ATTRIBUTION.md) gives the credits, licenses,
and changes made to the corpus data.
