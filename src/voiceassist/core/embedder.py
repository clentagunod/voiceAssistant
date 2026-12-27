"""Turns sentences into vectors with MiniLM, a small neural network, running on the CPU."""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import onnxruntime
from tokenizers import Tokenizer


class Embedder:
    def __init__(self, folder: Path) -> None:
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        self._session = onnxruntime.InferenceSession(
            str(folder / "model_quantized.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._tokenizer.enable_truncation(128)
        self._tokenizer.no_padding()
        self._known: dict[str, np.ndarray] = {}

    def __call__(self, sentences: Sequence[str]) -> np.ndarray:
        """Return one unit-length row per sentence.

        Each sentence runs alone: the quantized model's output shifts slightly with padding,
        which would make scores depend on what else is in the batch.
        """
        return np.stack([self._embed(sentence) for sentence in sentences])

    def remember(self, phrases: Sequence[str]) -> np.ndarray:
        """The same for phrases to compare with. There may be thousands, so each is done once."""
        new = [phrase for phrase in dict.fromkeys(phrases) if phrase not in self._known]
        with ThreadPoolExecutor(max_workers=3) as pool:
            self._known.update(zip(new, pool.map(self._embed, new), strict=True))
        return np.stack([self._known[phrase] for phrase in phrases])

    def _embed(self, sentence: str) -> np.ndarray:
        ids = np.array([self._tokenizer.encode(sentence).ids], dtype=np.int64)
        tokens = self._session.run(
            None,
            {
                "input_ids": ids,
                "attention_mask": np.ones_like(ids),
                "token_type_ids": np.zeros_like(ids),
            },
        )[0][0]
        vector = tokens.mean(axis=0)
        return vector / np.linalg.norm(vector)
