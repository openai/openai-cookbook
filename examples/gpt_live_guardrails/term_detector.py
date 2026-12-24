"""Term matching, text preparation, and streaming search lifecycle."""

import unicodedata

import ahocorasick
import regex


# Treat whitespace, punctuation, and symbols as separators, while keeping
# apostrophes and connector punctuation (such as underscores) inside words.
HARD_BOUNDARY = regex.compile(
    r"[\p{White_Space}\p{P}\p{S}--[\p{Pc}'‘’＇]]", regex.V1,
)
# Use the same separators for matching, including when a delta ends at one.
WORD_BOUNDARY = regex.compile(
    rf"\b|(?={HARD_BOUNDARY.pattern})|(?<={HARD_BOUNDARY.pattern})",
    regex.WORD | regex.V1,
)
WHITESPACE = regex.compile(r"\p{White_Space}+")
MAX_BUFFER_CHARACTERS = 65_536


def build_term_matcher(terms):
    """Build a matcher from normalized terms and their associated IDs."""
    # Register and search Unicode code-point sequences, including emoji.
    matcher = ahocorasick.Automaton(ahocorasick.STORE_ANY, ahocorasick.KEY_SEQUENCE)
    for term, term_ids in terms.items():
        matcher.add_word(tuple(map(ord, term)), (len(term), term_ids))
    matcher.make_automaton()
    return matcher


def find_term_matches(stream, text):
    """Search the next text chunk and return matching spans and term IDs."""
    # Preserve the search state to detect terms split across chunks.
    stream.set(tuple(map(ord, text)), False)
    # Return (start, end, term_ids), with an exclusive end position.
    return [(end - length + 1, end + 1, term_ids)
            for end, (length, term_ids) in stream]


class TermDetector:
    def __init__(self, *, terms, build_matcher, find_matches):
        if not isinstance(terms, list) or not terms:
            raise ValueError("Set OUTPUT_FORBIDDEN_TERMS to a nonempty list of strings.")
        if any(not isinstance(term, str) or not term.strip() for term in terms):
            raise ValueError("Forbidden terms must be nonempty strings.")
        self.forbidden_terms = tuple(dict.fromkeys(terms))
        self.build_matcher, self.find_matches = build_matcher, find_matches
        self.matcher = None
        self._clear()

    def _clear(self):
        self.pending = ""
        self.offset = 0
        self.safe_offset = 0
        self.source_offset = 0
        self.safe_source_offset = 0
        self.release_suffix = ""
        self.boundaries = {0}
        self.last_space = False
        self.stream = self.matcher.iter(()) if self.matcher is not None else None
        self.detected = set()

    async def start(self):
        """Validate and compile the dictionary before connecting to the API."""
        if self.matcher is not None:
            return
        terms = {}
        for original_term in self.forbidden_terms:
            term = self._normalize(original_term).strip()
            if not any(c.isalnum() for c in term):
                raise ValueError("Each forbidden term must contain a letter or number.")
            if len(term) > MAX_BUFFER_CHARACTERS:
                raise ValueError("A forbidden term exceeds the transcript buffer limit.")
            terms.setdefault(term, []).append(original_term)
        self.max_term_length = max(map(len, terms))
        self.term_prefixes = {term[:i] for term in terms for i in range(1, len(term))}
        # A boundary may still change after another delta, but a word that cannot
        # become any forbidden term does not need to hold already safe audio.
        self.release_terms = tuple({self._release_form(term) for term in terms})
        self.release_prefixes = {term[:i] for term in self.release_terms
                                 for i in range(1, len(term) + 1)}
        self.release_max_length = max(map(len, self.release_terms))
        self.matcher = self.build_matcher(terms)
        self._clear()

    @staticmethod
    def _normalize(text):
        value = unicodedata.normalize("NFKC", text).casefold()
        value = unicodedata.normalize("NFC", value).replace("‘", "'").replace("’", "'")
        return WHITESPACE.sub(" ", value)

    def _scan(self, text):
        if self.last_space and text.startswith(" "):
            text = text[1:]
        if not text:
            return []
        self.boundaries.update(self.offset + match.start()
                               for match in WORD_BOUNDARY.finditer(text))
        self.boundaries.update((self.offset, self.offset + len(text)))
        self.last_space = text.endswith(" ")
        found = set()
        # Continue the same search stream without rescanning earlier captions.
        for start, end, ids in self.find_matches(self.stream, text):
            if start in self.boundaries and end in self.boundaries:
                found.update(ids)
        self.offset += len(text)
        # Release gate only: retain possible beginnings of a term across deltas.
        # This does not re-run the Aho–Corasick search.
        size = self.max_term_length - 1
        self.release_suffix = (self.release_suffix + text)[-size:] if size else ""
        held = max((i for i in range(1, len(self.release_suffix) + 1)
                    if self.release_suffix[-i:] in self.term_prefixes), default=0)
        self.safe_offset = self.offset - held
        # Retain boundaries for phrases spanning committed ranges.
        self.boundaries = {pos for pos in self.boundaries if pos >= self.offset - self.max_term_length}
        hits = [term_id for term_id in self.forbidden_terms
                if term_id in found and term_id not in self.detected]
        self.detected.update(hits)
        return hits

    @staticmethod
    def _release_form(text):
        # Be conservative about combining marks arriving in a later delta:
        # e.g. pending "cafe" can still become a forbidden "café".
        return ''.join(c for c in unicodedata.normalize('NFD', text)
                       if not unicodedata.category(c).startswith('M'))

    def _pending_may_match(self):
        """Whether an unfinished English range can still contain a term.

        This is only an audio-release check. The persistent Aho–Corasick stream
        still performs detection once word boundaries are confirmed.
        """
        text = self._release_form(self.release_suffix + self._normalize(self.pending))
        boundaries = {m.start() for m in WORD_BOUNDARY.finditer(text)}
        # The retained suffix can start in the middle of a committed word.
        # Do not invent a new word boundary at the beginning of that slice.
        origin = self.offset - len(self.release_suffix)
        if origin not in self.boundaries:
            boundaries.discard(0)
        for term in self.release_terms:
            start = text.find(term)
            while start >= 0:
                if start in boundaries and start + len(term) in boundaries:
                    return True
                start = text.find(term, start + 1)
        for length in range(1, min(len(text), self.release_max_length) + 1):
            if (len(text) - length in boundaries
                    and text[-length:] in self.release_prefixes):
                return True
        return False

    async def push(self, delta):
        if self.matcher is None:
            raise RuntimeError("The term detector has not started.")
        if not isinstance(delta, str):
            raise TypeError("delta must be a string.")
        # Keep incomplete words until their boundaries can be checked.
        if len(self.pending) + len(delta) > MAX_BUFFER_CHARACTERS:
            raise RuntimeError("Transcript buffer limit exceeded.")
        self.pending += delta
        committed_end = 0
        for boundary in HARD_BOUNDARY.finditer(self.pending):
            committed_end = boundary.end()
        hits = []
        if committed_end:
            hits = self._scan(self._normalize(self.pending[:committed_end]))
            self.source_offset += committed_end
            # Use original characters: normalization can change search lengths.
            if self.safe_offset == self.offset:
                self.safe_source_offset = self.source_offset
            self.pending = self.pending[committed_end:]
        if not hits and not self._pending_may_match():
            # In particular, a lone "Hi." must not wait for another utterance.
            # Keep pending text for future boundary checks; do not finish/reset
            # the search stream on silence or a timer.
            self.safe_source_offset = self.source_offset + len(self.pending)
        return hits

    async def reset(self):
        self._clear()

    async def aclose(self):
        self.matcher = None
        self._clear()
