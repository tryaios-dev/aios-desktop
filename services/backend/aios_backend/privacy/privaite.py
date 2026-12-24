"""The names model of prompt masking: privaite-pii-minilm (Document masking specs v1.0, D7).

A small multilingual token classifier (BSD-3-Clause, 117M parameters, quantised for processors),
run with ONNX Runtime like the search model (``library.meaning``). Chosen on 18 December 2026
against spaCy and four others on 4,695 names in public Italian and English text: it hid 88% of
them, spaCy 61%, with fewer ordinary words hidden by mistake.

Two pinned files, downloaded when the person asks for them (Settings, Privacy) through the network
door; until then ``entities`` uses spaCy. Nothing here goes online or logs text.
"""

import re
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from aios_backend.library.meaning import PinnedFile

MODEL = "privaite-pii-minilm-int8"
FOLDER = "names-model"  # in the models folder
REVISION = "e5f6a01d465c9a2489a74a95ff1151359b759213"
_BASE = f"https://huggingface.co/crp4222/privaite-pii-minilm/resolve/{REVISION}"
FILES = (
    PinnedFile(
        "model.onnx",
        f"{_BASE}/onnx/model_int8.onnx",
        118_087_010,
        "35cb6a950f5b278e7e1b351a7a8b2c5abd568748b85cfdf86765bff4b5a81fe8",
    ),
    PinnedFile(
        "tokenizer.json",
        f"{_BASE}/tokenizer.json",
        17_098_185,
        "6a6f2c02b4616015a30796de35f617d6a0edfb7d7ab666732f31492c2ebcaebd",
    ),
)

# The model's kinds in its own order: label 0 is "nothing", then B- and I- for each kind.
_KINDS = (
    "PERSON", "CONTACT", "ADDRESS", "GOV_ID", "FINANCIAL", "SECRET", "NETWORK_ID", "RECORD_ID",
    "DATE_OF_BIRTH", "DATE", "LOCATION", "ORGANIZATION", "AGE", "DEMOGRAPHIC", "OTHER",
)  # fmt: skip
# What is used of it. Measured on the test documents: its addresses and dates of birth add to the
# patterns' and one wrong find in 18,500 words of ordinary text; the patterns find the other kinds.
CATEGORIES = {
    "PERSON": "PERSON",
    "ORGANIZATION": "COMPANY",
    "LOCATION": "PLACE",
    "ADDRESS": "ADDRESS",
    "DATE_OF_BIRTH": "DATE_OF_BIRTH",
}
# The windows the model was trained on: 256 tokens, 64 of them shared with the next.
WINDOW, STRIDE = 256, 64

_WORD = re.compile(r"[^\s,;|\"<>()\[\]{}*^]+")
_LEAD, _TRAIL = "([{<\"'«„", ")]}>\"'».,;:!?"


class Privaite:
    """The model from its two files. One kind per word, from the tokens' mean probabilities."""

    def __init__(self, folder: Path, threads: int = 2) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._tok = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._tok.no_padding()
        self._tok.enable_truncation(WINDOW, stride=STRIDE)
        options = ort.SessionOptions()
        # A few threads only: the local AI model needs the processor more than this does.
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = [i.name for i in self._session.get_inputs()]

    def __call__(self, text: str) -> list[tuple[int, int, str]]:
        """(start, end, category of ``CATEGORIES``) in text order."""
        found: list[tuple[int, int, str]] = []
        for start, end, kind in self._words(text):
            category = CATEGORIES.get(kind)
            if category is None:
                continue
            last = found[-1] if found else None
            if (
                last is not None
                and last[2] == category == "PERSON"
                and text[last[1] : start] in ("", " ")
            ):
                found[-1] = (last[0], end, category)  # "Marco" and "Bellini" are one name
            else:
                found.append((start, end, category))
        return found

    def _words(self, text: str) -> Iterator[tuple[int, int, str]]:
        kinds, begins, seen = self._read(text)
        current: tuple[int, int, int] | None = None
        for m in _WORD.finditer(text):
            start, end = m.span()
            while start < end and text[start] in _LEAD:
                start += 1
            while end > start and text[end - 1] in _TRAIL:
                end -= 1
            at = np.flatnonzero(seen[start:end]) + start
            if not len(at):
                continue
            kind = int(kinds[at].sum(0).argmax())
            if kind == len(_KINDS):  # nothing private
                continue
            gap = text[current[1] : start] if current is not None else ""
            if (
                current is not None
                and current[2] == kind
                and not gap.strip(" ,-/.()")
                and begins[at[0]] / seen[at[0]] < 0.5
            ):
                current = (current[0], end, kind)
                continue
            if current is not None:
                yield current[0], current[1], _KINDS[current[2]]
            current = (start, end, kind)
        if current is not None:
            yield current[0], current[1], _KINDS[current[2]]

    def _read(self, text: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """For each character a token starts at: the probability of each kind (the last column:
        nothing), of starting a new find, and how many windows read it."""
        kinds = np.zeros((len(text), len(_KINDS) + 1), np.float32)
        begins = np.zeros(len(text), np.float32)
        seen = np.zeros(len(text), np.float32)
        first = self._tok.encode(text)
        for window in (first, *first.overflowing):
            ids = np.array([window.ids], dtype=np.int64)
            feed = {
                name: ids
                if name == "input_ids"
                else (np.zeros_like(ids) if name == "token_type_ids" else np.ones_like(ids))
                for name in self._inputs
            }
            scores = np.asarray(self._session.run(None, feed)[0][0], dtype=np.float32)
            p = np.exp(scores - scores.max(1, keepdims=True))
            p /= p.sum(1, keepdims=True)
            for row, (start, end) in zip(p, window.offsets, strict=True):
                if end <= start:
                    continue
                while start < end - 1 and text[start].isspace():
                    start += 1
                kinds[start, :-1] += row[1::2] + row[2::2]
                kinds[start, -1] += row[0]
                begins[start] += row[1::2].sum()
                seen[start] += 1
        return kinds, begins, seen
