"""TensorFlow-based face embedding comparison using MobileNetV2 (ImageNet)."""
import io
import threading
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image

_model = None
_preprocess = None
_model_lock = threading.Lock()


def _get_model():
    global _model, _preprocess
    if _model is not None:
        return _model, _preprocess
    with _model_lock:
        if _model is None:
            import tensorflow as tf
            from tensorflow.keras.applications.mobilenet_v2 import MobileNetV2, preprocess_input

            base = MobileNetV2(
                include_top=False,
                weights="imagenet",
                input_shape=(224, 224, 3),
                pooling="avg",
            )
            _model = base
            _preprocess = preprocess_input
    return _model, _preprocess


def _load_image_array(data: bytes) -> Optional[np.ndarray]:
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
        img = img.resize((224, 224), Image.Resampling.LANCZOS)
        return np.asarray(img, dtype=np.float32)
    except Exception:
        return None


def embedding_from_bytes(image_bytes: bytes) -> Optional[np.ndarray]:
    arr = _load_image_array(image_bytes)
    if arr is None:
        return None
    model, preprocess = _get_model()
    batch = np.expand_dims(arr, axis=0)
    batch = preprocess(batch)
    vec = model.predict(batch, verbose=0)[0]
    n = np.linalg.norm(vec) or 1.0
    return vec / n


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b))


def compare_embeddings(live: np.ndarray, registered_list: List[np.ndarray]) -> Tuple[float, bool]:
    if not registered_list:
        return 0.0, False
    best = max(cosine_similarity(live, r) for r in registered_list)
    return best, True


def verify_face_against_files(
    live_bytes: bytes,
    file_paths: List[str],
    threshold: float,
) -> Tuple[bool, float]:
    live_emb = embedding_from_bytes(live_bytes)
    if live_emb is None:
        return False, 0.0
    reg_embs: List[np.ndarray] = []
    for path in file_paths:
        try:
            with open(path, "rb") as f:
                e = embedding_from_bytes(f.read())
            if e is not None:
                reg_embs.append(e)
        except OSError:
            continue
    if not reg_embs:
        return False, 0.0
    score, _ = compare_embeddings(live_emb, reg_embs)
    return score >= threshold, score
