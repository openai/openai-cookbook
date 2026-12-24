"""Timestamp-only alignment functions extracted from the executed benchmark."""

import re
import unicodedata


def alignment_form(text):
    """Internal acoustic spelling only: source text is never replaced by this form."""
    from num2words import num2words

    text = text.replace("’", "'").replace("—", " ").replace("–", " ")
    value = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()

    def number(m):
        digits, suffix = m.group(1), m.group(2)
        n = float(digits) if "." in digits else int(digits)
        mode = (
            "ordinal"
            if suffix
            else ("year" if isinstance(n, int) and 1900 <= n <= 2099 else "cardinal")
        )
        return " " + num2words(n, to=mode, lang="en_GB") + " "

    value = re.sub(r"(\d+(?:\.\d+)?)(st|nd|rd|th)?", number, value, flags=re.I)
    return " ".join(re.sub("[^A-Z']+", " ", value.upper()).split())


def targets_for_segments(segments, labels):
    vocab = {c: i for i, c in enumerate(labels)}
    words = []
    tokens = []
    owners = []
    for si, s in enumerate(segments):
        for match in re.finditer(r"\S+", s["text"]):
            form = (
                ""
                if match.group().startswith("[") and match.group().endswith("]")
                else alignment_form(match.group())
            )
            wi = len(words)
            words.append(
                {
                    "segment_index": si,
                    "word_index": wi,
                    "text": match.group(),
                    "text_start": match.start(),
                    "text_end": match.end(),
                    "speaker": s["speaker"],
                    "alignment_form": form,
                }
            )
            if not form:
                continue
            if tokens:
                tokens.append(vocab["|"])
                owners.append(None)
            for char in form.replace(" ", "|"):
                tokens.append(vocab[char])
                owners.append(wi)
    if not tokens:
        raise ValueError("No acoustic tokens to align.")
    return words, tokens, owners


def align_emissions(emission, centers, segments, labels, duration):
    import torch
    import torchaudio.functional as F

    words, targets, owners = targets_for_segments(segments, labels)
    paths, scores = F.forced_align(
        emission[None], torch.tensor([targets], dtype=torch.int32), blank=0
    )
    spans = F.merge_tokens(paths[0], scores[0].exp(), blank=0)
    if [int(s.token) for s in spans] != targets:
        raise ValueError("Alignment changed the token sequence.")
    byword = {i: [] for i in range(len(words))}
    for span, owner in zip(spans, owners):
        if owner is not None:
            byword[owner].append(span)
    for i, w in enumerate(words):
        spans = byword[i]
        if not spans:
            w.update(
                status="no_acoustic_characters",
                start=None,
                end=None,
                acoustic_score=None,
            )
            continue
        start = max(0, float(centers[spans[0].start]) - 0.01)
        end = min(duration, float(centers[spans[-1].end - 1]) + 0.01)
        score = sum(s.score * (s.end - s.start) for s in spans) / sum(
            s.end - s.start for s in spans
        )
        w.update(
            status="aligned",
            start=start,
            end=end,
            acoustic_score=score,
            low_score=score < 0.2,
            long_span=end - start > 2.0,
        )
    aligned = []
    for i, s in enumerate(segments):
        ws = [w for w in words if w["segment_index"] == i and w["status"] == "aligned"]
        if not ws:
            raise ValueError(
                f"No alignable words in segment {i}; no original-timing fallback"
            )
        aligned.append({**s, "start": ws[0]["start"], "end": ws[-1]["end"]})
    assert_timestamp_only(segments, aligned)
    return aligned, words


def assert_timestamp_only(original, aligned):
    def strip(rows):
        return [{k: v for k, v in s.items() if k not in ("start", "end")} for s in rows]

    if strip(original) != strip(aligned):
        raise ValueError("Alignment changed content, order, or speaker labels")
    for s in aligned:
        if not 0 <= s["start"] < s["end"]:
            raise ValueError("Invalid aligned timestamp")
