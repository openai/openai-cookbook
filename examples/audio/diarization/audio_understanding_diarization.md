# Review speaker labels and timing with audio understanding

When two people talk at once, a transcript can get the words right and still assign them to the wrong speaker. Speaker diarization tells you who spoke when. Use the [Responses API](https://developers.openai.com/api/docs/guides/audio-understanding) to draft a transcript, replay uncertain passages, and score the words and speaker assignments separately.

![A speaker returns with the same label, and two people speak at once between 4 and 5 seconds.](assets/diarization.webp)

This example includes four eight-minute recordings and a 16-second clip from the [AMI Meeting Corpus](https://groups.inf.ed.ac.uk/ami/corpus/). The [recording inventory](https://github.com/openai/openai-cookbook/blob/main/examples/audio/diarization/sample/samples/ami/README.md) lists the sources and human reference annotations. The model receives audio and instructions. Only the local evaluator reads the reference.

## Inspect the scores offline

Use a Cookbook checkout with Python 3.14 and [uv](https://docs.astral.sh/uv/). Start with synthetic transcripts. You can see how a changed speaker label affects the score without an API key.

```bash
cd examples/audio/diarization/sample
uv run --no-env-file --python 3.14 --with-requirements requirements.txt --with-requirements requirements-eval.txt python evaluate.py --reference examples/reference.json --prediction examples/final.json --draft examples/draft.json --out outputs/evaluation-demo
```

Open `outputs/evaluation-demo/report.html`. The draft has a word error rate of about 28.57% and a strict diarization error rate of 60%. The final fixture matches the reference. These scores demonstrate the evaluator on known inputs. They tell you nothing about model performance on a meeting.

## Send a short recording for review

Install [FFmpeg](https://ffmpeg.org/download.html) on your `PATH`. Set `OPENAI_API_KEY` in the environment for a project with access to `gpt-6.3-astra`. Stay in the sample directory. This command sends the bundled 16-second recording and replay clips to the API. It can make up to five paid requests. Only process recordings you have permission to share.

When you finish reviewing the results, delete the output directories you created. The commands below save local audio, transcripts, traces and scores in `outputs/ami-worked-example` and `outputs/ami-worked-example-review`.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python diarize.py samples/ami/IS1009a-06m59s-07m15s.wav --out outputs/ami-worked-example --max-calls 5 --max-tool-calls 3 --max-replay-seconds 48 --reasoning-effort low --max-output-tokens 4096
```

Look for `complete` and `outputs/ami-worked-example/transcript.json`. A successful run saves an initial draft, replays at least one span from the target, and saves a final transcript. Inspect `window-000/trace.jsonl` for the replay evidence. Keep these files private. Use a fresh output directory if you run the command again.

### How the model reviews a draft

![The app sends the audio, runs requested tools and returns evidence before saving the transcript.](assets/harness.webp)

1. [diarize.py](https://github.com/openai/openai-cookbook/blob/main/examples/audio/diarization/sample/diarize.py) converts the recording to mono 16 kHz PCM WAV. For each window, it sends the WAV as an `input_audio` data URL alongside the transcription prompt. The first response includes anonymous speaker labels, timestamps in seconds, and text.
2. The application saves the draft and asks the model to replay an uncertain span. [audio_tools.py](https://github.com/openai/openai-cookbook/blob/main/examples/audio/diarization/sample/audio_tools.py) checks the source, times, gain, and speed. A clip played at half speed still counts against the replay budget in seconds of source audio.
3. The application sends the tool result with the matching call ID and attaches the actual WAV in a separate message. It keeps the model's output items in the conversation. When the next response arrives, the application writes the hashes of the clips it sent to the local `window-000/trace.jsonl` file.
4. The model can ask for more evidence or return a revised transcript. The application validates speaker IDs, nonempty text and intervals inside the window. It allows overlapping speech. A failed review exits with an error and retains any usable partial transcript.

The [sample README](https://github.com/openai/openai-cookbook/blob/main/examples/audio/diarization/sample/README.md) explains how to enable optional local voice activity detection, speaker comparison and word alignment. Their outputs are suggestions. The model decides which changes to make.

### Keep speakers consistent across windows

For a longer file, the application processes up to four minutes at a time by default. It carries short, isolated voice examples forward so the model can reuse labels. The application shifts timestamps from each window to the recording's timeline. A mistaken label can persist into the next window. Check transitions and overlapping speakers when you review the result.

## Compare the draft with the human reference

Run the [evaluator](https://github.com/openai/openai-cookbook/blob/main/examples/audio/diarization/sample/evaluate.py) on the same 16 seconds. It makes no model requests.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt --with-requirements requirements-eval.txt python evaluate.py --run outputs/ami-worked-example --reference samples/ami/IS1009a-06m59s-07m15s.reference.json --audio samples/ami/IS1009a-06m59s-07m15s.wav --out outputs/ami-worked-example-review
```

Open `outputs/ami-worked-example-review/report.html`. Compare each speaker's timeline and the highlighted word differences. The report folder contains audio and transcripts. The accompanying `metrics.json` records the scores, counts and evaluation settings.

### Word error rate

Word error rate (WER) divides substitutions, deletions and insertions by the reference word count. The evaluator ignores speaker labels when it scores words. Spelling and the order of overlapping words can still matter.

![One substitution, one deletion and one insertion over six reference words give 50 percent word error rate.](assets/wer.webp)

### Diarization error rate

Diarization error rate (DER) divides missed speech, false alarms and speaker confusion time by reference speaker time. The evaluator maps arbitrary speaker labels before scoring. If two people speak through the same second, that second contributes two reference speaker-seconds.

![One second each of missed speech, speaker confusion and false alarms over eight reference speaker-seconds.](assets/der.webp)

The strict score includes the boundaries. The second score excludes 250 milliseconds on either side of each reference boundary. Both include overlapping speech by default. Compare each version of the transcript under the same scoring rules. A revision can improve WER and make DER worse.

## Inspect a saved benchmark run

This earlier run used the longer recording. The tables show the first 16 seconds of its second four-minute window, starting at 06:59 in the original meeting. Timestamps start at zero for this window. Running the short clip alone omits the earlier voice examples, so your predictions can differ.

[Listen to the excerpt](https://github.com/openai/openai-cookbook/blob/main/examples/audio/diarization/sample/samples/ami/IS1009a-06m59s-07m15s.wav) and inspect the [initial transcript](https://github.com/openai/openai-cookbook/blob/main/examples/audio/diarization/assets/worked-window-initial.json) and [final transcript](https://github.com/openai/openai-cookbook/blob/main/examples/audio/diarization/assets/worked-window-final.json).

<audio controls preload="metadata" src="assets/is1009a-worked-example.wav" aria-label="AMI IS1009a meeting excerpt, 16 seconds"></audio>

The AMI Consortium created the recording and released it under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The excerpt preserves the original PCM samples. See the [attribution](https://github.com/openai/openai-cookbook/blob/main/examples/audio/diarization/assets/AMI-ATTRIBUTION.txt).

### Initial transcript

| **Time (s)** | **Speaker** | **Transcript** |
| --- | --- | --- |
| 0.0–9.5 | S1 | Now, uh, the discussion I guess is, um, does any one of you have experience with remote control? |
| 9.5–10.6 | S3 | Yeah, of course. |
| 10.6–15.0 | S1 | Because we, we use them, we use them, right, every day. And, um, |

### Audio tools used

Across the full four-minute window, the model requested 21 replays, two alignments and one speaker comparison. For this passage, the model replayed the audio near the interruption, including a slower replay at 0.85× speed. The alignment tool proposed timings for the text it received. The speaker comparison supplied voice similarities.

### Final transcript

| **Time (s)** | **Speaker** | **Transcript** |
| --- | --- | --- |
| 0.2–3.7 | S1 | Now, uh, the discussion I guess is, um, |
| 4.3–8.5 | S1 | does any one of you have experience with remote control? |
| 9.6–10.5 | S2 | Yeah, of course. |
| 10.6–11.9 | S3 | I use remote control. |
| 10.6–13.4 | S1 | Because we, we use them, we use them, right, every day. |
| 14.3–15.7 | S1 | And, um, |

### What changed

The revised transcript assigns “Yeah, of course.” to S2 and adds an overlapping S3 turn at 10.6–11.9 seconds. It also splits S1's opening turn. Check each change against the audio and the human annotation. You can't tell whether a tool caused a change from the final transcript alone.
