"""Pinned, local CPU MiniLM encoder. Download is explicit; inference never networks."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import urllib.request

MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
DIMENSIONS = 384
MAX_TOKENS = 256
BATCH_SIZE = 16
MAX_DOCUMENTS = 10_000
MAX_CHARS = 8 * 1024 * 1024
# Local name: (upstream name, exact bytes, SHA-256). No arbitrary model/URL loading.
FILES = {
    "model.onnx": ("onnx/model.onnx", 90_405_214, "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452"),
    "tokenizer.json": ("tokenizer.json", 466_247, "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
}


def encoder_identity():
    return {"model_id": MODEL_ID, "revision": REVISION, "dimensions": DIMENSIONS,
        "max_tokens": MAX_TOKENS, "pooling": "attention-mask-mean-l2",
        "files": {name: {"bytes": size, "sha256": sha} for name, (_, size, sha) in FILES.items()}}


def checked_bytes(directory, name):
    path = Path(directory) / name
    _, size, sha = FILES[name]
    if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
        raise ValueError(f"Missing or incorrect pinned encoder file: {name}; run prepare-encoder")
    with path.open("rb") as handle:
        raw = handle.read(size + 1)
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError(f"Pinned encoder checksum mismatch: {name}")
    return raw


def verify_encoder(directory):
    for name in FILES:
        checked_bytes(directory, name)
    return encoder_identity()


def prepare_encoder(output):
    """Download only fixed public artifacts; never overwrite a previous directory."""
    output = Path(output)
    if output.exists():
        raise ValueError("Choose a new encoder directory; existing files are never overwritten")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docify-encoder-", dir=output.parent) as temporary:
        stage = Path(temporary)
        for name, (remote, size, sha) in FILES.items():
            request = urllib.request.Request(f"https://huggingface.co/{MODEL_ID}/resolve/{REVISION}/{remote}",
                headers={"User-Agent": "Docify/1.4 (pinned public encoder)"})
            checksum, count = hashlib.sha256(), 0
            with urllib.request.urlopen(request, timeout=60) as response, (stage / name).open("wb") as handle:
                while chunk := response.read(1024 * 1024):
                    count += len(chunk)
                    if count > size:
                        raise ValueError(f"Encoder download exceeds pinned size: {name}")
                    checksum.update(chunk); handle.write(chunk)
            if count != size or checksum.hexdigest() != sha:
                raise ValueError(f"Encoder download checksum mismatch: {name}")
        metadata = encoder_identity()
        (stage / "encoder.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        output.mkdir(mode=0o700, exist_ok=False)
        for file in stage.iterdir():
            file.replace(output / file.name)
    return metadata


class MiniLMEncoder:
    def __init__(self, directory):
        started = time.perf_counter()
        # Verify the actual bytes passed to the runtimes, not just a user-supplied manifest.
        model = checked_bytes(directory, "model.onnx")
        tokenizer = checked_bytes(directory, "tokenizer.json")
        # ORT 1.32's process-lifetime switch must precede its native initialization.
        # The API alone can be too late for the runtime's initialization event.
        if "onnxruntime" in sys.modules and os.environ.get("ORT_DISABLE_TELEMETRY") != "1":
            raise ValueError("Restart this process with ORT_DISABLE_TELEMETRY=1 before importing onnxruntime")
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as error:
            raise ValueError("Semantic matching needs: python3 -m pip install -e '.[semantic]'") from error
        ort.disable_telemetry_events()
        self.np = np
        try:
            self.tokenizer = Tokenizer.from_str(tokenizer.decode("utf-8"))
            self.tokenizer.enable_truncation(max_length=MAX_TOKENS)
            self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
            options = ort.SessionOptions()
            options.intra_op_num_threads = 1; options.inter_op_num_threads = 1
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            self.session = ort.InferenceSession(model, sess_options=options, providers=["CPUExecutionProvider"])
        except Exception as error:
            raise ValueError("Could not initialize the pinned CPU encoder") from error
        if {i.name for i in self.session.get_inputs()} != {"input_ids", "attention_mask", "token_type_ids"}:
            raise ValueError("Unexpected encoder inputs")
        self.details = {"identity": encoder_identity(), "load_seconds": time.perf_counter() - started,
            "embedding_seconds": 0., "encoded_documents": 0, "tokens_after_truncation": 0,
            "batch_size": BATCH_SIZE, "provider": "CPUExecutionProvider", "threads": 1,
            "telemetry_disabled_before_runtime_import": True,
            "environment": {name: importlib.metadata.version(name) for name in ("onnxruntime", "tokenizers", "numpy")}}

    def encode(self, documents):
        if (len(documents) > MAX_DOCUMENTS or sum(map(len, documents)) > MAX_CHARS or
                any(not isinstance(text, str) or len(text) > 4096 for text in documents)):
            raise ValueError("Semantic corpus exceeds bounded document/text budget")
        # A new encoder/session/cache is used for each scored model. Empty evidence is zero.
        np = self.np
        texts = sorted(set(documents) - {""})
        result = {"": (0.,) * DIMENSIONS}
        started = time.perf_counter()
        for offset in range(0, len(texts), BATCH_SIZE):
            batch = texts[offset:offset + BATCH_SIZE]
            tokens = [self.tokenizer.encode(text) for text in batch]
            length = max(len(t.ids) for t in tokens)
            ids = np.array([t.ids + [0] * (length - len(t.ids)) for t in tokens], dtype=np.int64)
            mask = np.array([t.attention_mask + [0] * (length - len(t.ids)) for t in tokens], dtype=np.int64)
            types = np.array([t.type_ids + [0] * (length - len(t.ids)) for t in tokens], dtype=np.int64)
            try:
                hidden = self.session.run(None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": types})[0]
            except Exception as error:
                raise ValueError("Pinned encoder inference failed") from error
            if hidden.shape != (*ids.shape, DIMENSIONS) or not np.isfinite(hidden).all():
                raise ValueError("Invalid encoder output shape or nonfinite embeddings")
            weights = mask[:, :, None].astype(np.float64)
            pooled = (hidden.astype(np.float64) * weights).sum(axis=1) / weights.sum(axis=1)
            norms = np.linalg.norm(pooled, axis=1, keepdims=True)
            if not np.isfinite(norms).all() or (norms <= 0).any():
                raise ValueError("Invalid zero/nonfinite encoder embedding")
            for text, values in zip(batch, pooled / norms):
                result[text] = tuple(float(v) for v in values)
            self.details["tokens_after_truncation"] += int(mask.sum())
        self.details["embedding_seconds"] += time.perf_counter() - started
        self.details["encoded_documents"] += len(texts)
        return result
