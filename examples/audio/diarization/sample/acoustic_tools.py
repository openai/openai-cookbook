"""Optional CPU tools. Results are evidence; only the audio understanding model edits the transcript."""

import io
import os
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
import torch

from common import duration

CACHE = Path(
    os.environ.get("AUDIO_TOOL_CACHE", Path(__file__).resolve().parent / ".cache")
)
# Keep the model downloader's transfer cache beside its weights.
os.environ.setdefault("HF_XET_CACHE", str(CACHE / "xet"))


def pcm(audio):
    with wave.open(io.BytesIO(audio)) as wav:
        return (
            np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(
                np.float32
            )
            / 32768
        )


@lru_cache
def vad_model():
    from silero_vad import load_silero_vad

    return load_silero_vad(onnx=True)


@lru_cache
def speaker_model():
    from huggingface_hub import snapshot_download
    from speechbrain.inference.speaker import EncoderClassifier

    source = CACHE / "ecapa"
    files = [
        "hyperparams.yaml",
        "embedding_model.ckpt",
        "mean_var_norm_emb.ckpt",
        "classifier.ckpt",
        "label_encoder.txt",
    ]
    if not all((source / name).is_file() for name in files):
        snapshot_download(
            repo_id="speechbrain/spkrec-ecapa-voxceleb",
            revision="0f99f2d0ebe89ac095bcc5903c4dd8f72b367286",
            local_dir=str(source),
            cache_dir=str(CACHE / "huggingface"),
            allow_patterns=files,
            token=False,
        )
    # Load from a complete local snapshot so every weight uses the chosen cache.
    return EncoderClassifier.from_hparams(
        source=str(source),
        savedir=str(CACHE / "ecapa-loaded"),
        overrides={"pretrained_path": str(source)},
        run_opts={"device": "cpu"},
    )


@lru_cache
def alignment_model():
    import torchaudio

    torch.hub.set_dir(str(CACHE / "torch"))
    bundle = torchaudio.pipelines.WAV2VEC2_ASR_BASE_960H
    return bundle.get_model().cpu().eval(), bundle.get_labels()


def vector(data, start, end):
    keep = (data["centers"] >= start + 0.35) & (data["centers"] <= end - 0.35)
    if not keep.any():
        if end - start < 0.7:
            return None
        keep = np.zeros(len(data["centers"]), dtype=bool)
        keep[np.argmin(abs(data["centers"] - (start + end) / 2))] = True
    value = data["embeddings"][keep].mean(axis=0)
    return value / max(np.linalg.norm(value), 1e-9)


class AcousticTools:
    def __init__(self, sources):
        torch.set_num_threads(4)
        self.sources = sources
        self.signal = pcm(sources["target"])
        self.length = duration(sources["target"])
        self.embeddings = {}
        self.emissions = None
        self.probabilities = None

    def detect_speech(self, start, end):
        if self.probabilities is None:
            detector = vad_model()
            detector.reset_states()
            values = []
            with torch.inference_mode():
                for left in range(0, len(self.signal), 512):
                    frame = self.signal[left : left + 512]
                    frame = np.pad(frame, (0, 512 - len(frame)))
                    values.append(
                        float(detector(torch.from_numpy(frame), 16000).item())
                    )
            self.probabilities = np.asarray(values)
        centers = np.arange(len(self.probabilities)) * 0.032 + 0.016
        mask = (centers >= start) & (centers < end)
        centers, probabilities = centers[mask], self.probabilities[mask]
        intervals, beginning = [], None
        for i, speech in enumerate(probabilities >= 0.5):
            if speech and beginning is None:
                beginning = i
            if beginning is not None and (not speech or i == len(probabilities) - 1):
                stop = i if not speech else i + 1
                intervals.append(
                    {
                        "start": round(max(start, centers[beginning] - 0.016), 3),
                        "end": round(min(end, centers[stop - 1] + 0.016), 3),
                        "mean_probability": round(
                            float(probabilities[beginning:stop].mean()), 3
                        ),
                    }
                )
                beginning = None
        return {
            "tool": "Silero VAD",
            "speech_intervals": intervals,
            "warning": "May miss quiet or overlapping speech; does not identify speakers.",
        }

    def _embeddings(self, source):
        if source not in self.embeddings:
            signal = pcm(self.sources[source])
            # Match the benchmark's two-second embedding windows, one second apart.
            starts = np.arange(0, max(0, len(signal) / 16000 - 2) + 1e-6, 1)
            batches = []
            with torch.inference_mode():
                for left in range(0, len(starts), 16):
                    frames = [
                        signal[round(s * 16000) : round((s + 2) * 16000)]
                        for s in starts[left : left + 16]
                    ]
                    frames = np.stack(
                        [np.pad(frame, (0, 32000 - len(frame))) for frame in frames]
                    )
                    values = (
                        speaker_model()
                        .encode_batch(torch.from_numpy(frames))
                        .squeeze(1)
                        .cpu()
                        .numpy()
                    )
                    values /= np.maximum(
                        np.linalg.norm(values, axis=1, keepdims=True), 1e-9
                    )
                    batches.append(values)
            centers = (
                starts + 1 if len(signal) >= 32000 else np.array([len(signal) / 32000])
            )
            self.embeddings[source] = {
                "embeddings": np.concatenate(batches),
                "centers": centers,
            }
        return self.embeddings[source]

    def compare_speakers(self, segments):
        prototypes, sources, examples = {}, {}, {}
        for label in self.sources:
            if label == "target":
                continue
            size = duration(self.sources[label])
            value = vector(self._embeddings(label), 0, size)
            if value is not None:
                prototypes[label], sources[label] = (
                    value,
                    "previous final voice example",
                )
                examples[label] = {"source": label, "start": 0, "end": size}
        target = self._embeddings("target")
        for label in sorted({s["speaker"] for s in segments}):
            candidates = [
                s
                for s in segments
                if s["speaker"] == label
                and s["end"] - s["start"] >= 1.5
                and not any(
                    t["speaker"] != label
                    and t["start"] < s["end"]
                    and t["end"] > s["start"]
                    for t in segments
                )
            ]
            if label in prototypes or not candidates:
                continue
            segment = max(candidates, key=lambda s: s["end"] - s["start"])
            end = min(segment["end"], segment["start"] + 5)
            value = vector(target, segment["start"], end)
            if value is not None:
                prototypes[label], sources[label] = (
                    value,
                    "tentative current draft example",
                )
                examples[label] = {
                    "source": "target",
                    "start": segment["start"],
                    "end": end,
                }
        evidence = []
        for i, segment in enumerate(segments):
            value = vector(target, segment["start"], segment["end"])
            scores = (
                {
                    label: round(float(value @ prototype), 4)
                    for label, prototype in prototypes.items()
                }
                if value is not None
                else {}
            )
            evidence.append(
                {
                    "segment": i,
                    "predicted_speaker": segment["speaker"],
                    "cosine_similarity": scores,
                }
            )
        return {
            "tool": "SpeechBrain ECAPA",
            "prototype_sources": sources,
            "prototype_examples": examples,
            "segment_evidence": evidence,
            "warning": "Similarities are not probabilities. Example labels can be wrong; short overlaps are unreliable.",
        }

    def align_words(self, segments):
        from alignment_core import align_emissions, assert_timestamp_only

        if self.emissions is None:
            model, self.labels = alignment_model()
            scores, times = [], []
            with torch.inference_mode():
                for left in range(0, len(self.signal), 20 * 16000):
                    right = min(left + 20 * 16000, len(self.signal))
                    start, end = (
                        max(0, left - 16000),
                        min(len(self.signal), right + 16000),
                    )
                    if end - start < 400:
                        continue
                    emission, _ = model(torch.from_numpy(self.signal[start:end])[None])
                    emission = emission[0].log_softmax(-1)
                    centers = (
                        torch.arange(len(emission), dtype=torch.float64) * 320
                        + 200
                        + start
                    ) / 16000
                    keep = (centers >= left / 16000) & (centers < right / 16000)
                    scores.append(emission[keep])
                    times.append(centers[keep])
            if not scores:
                raise ValueError("Audio is too short for wav2vec2 alignment.")
            self.emissions = torch.cat(scores), torch.cat(times)
        emission, centers = self.emissions
        result, audit = [], []
        for i, segment in enumerate(segments):
            lo, hi = max(0, segment["start"] - 2), min(self.length, segment["end"] + 2)
            mask = (centers >= lo) & (centers < hi)
            try:
                changed, words = align_emissions(
                    emission[mask], centers[mask], [segment], self.labels, self.length
                )
                item = changed[0]
                if not lo - 0.02 <= item["start"] < item["end"] <= hi + 0.02:
                    raise ValueError("Alignment escaped the requested interval.")
                result.append(item)
                audit.append(
                    {
                        "segment": i,
                        "aligned": True,
                        "low_score_words": sum(
                            w.get("low_score", False) for w in words
                        ),
                        "long_words": sum(w.get("long_span", False) for w in words),
                    }
                )
            except (ValueError, RuntimeError, AssertionError, IndexError):
                result.append(dict(segment))
                audit.append(
                    {"segment": i, "aligned": False, "fallback": "original timestamps"}
                )
        assert_timestamp_only(segments, result)
        return {
            "tool": "Bounded wav2vec2 CTC alignment",
            "segments": result,
            "audit": audit,
            "warning": "English only. Timing suggestions preserve words and speakers; incorrect words and overlap can distort alignment.",
        }
