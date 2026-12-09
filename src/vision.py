"""
Reading images people attach: the text in them, and a description when there is
little text (a diagram, a photo). Runs Florence-2 on the CPU, so it is free on
a HuggingFace Space.

Measured on two CPU threads: about 14 s to read a page-like screenshot line by
line, and about 20 s for a diagram (its labels plus a description), with
exact English text. It cannot read Arabic: it
returns Arabic-looking words that are made up, so attachments.py refuses an
image whose result is in Arabic script rather than pass invented text on.
"""

from __future__ import annotations

import io
import logging
import threading

import config

logger = logging.getLogger(__name__)

# Below this many words of text, the image is probably a diagram or a photo,
# and a description says more than the few labels it contains.
_DESCRIBE_BELOW_WORDS = 40
_MAX_PIXELS = 40_000_000   # refuse decompression bombs before decoding

_lock = threading.Lock()   # one image at a time: they share two CPUs
_model = None


def _load():
    """The processor and model, loaded once per process. Call with _lock held."""
    global _model
    if _model is None:
        import torch
        from transformers import AutoProcessor, Florence2ForConditionalGeneration

        processor = AutoProcessor.from_pretrained(config.VISION_MODEL)
        model = Florence2ForConditionalGeneration.from_pretrained(
            config.VISION_MODEL, dtype=torch.float32
        ).eval()
        _model = (processor, model)
        logger.info("Image reader loaded: %s", config.VISION_MODEL)
    return _model


def warm_up() -> None:
    """Load the model in the background, so the first image does not wait for it."""
    def load() -> None:
        try:
            with _lock:
                _load()
        except Exception as exc:
            logger.warning("Image reader could not be loaded: %s", exc)

    threading.Thread(target=load, name="vision-warm-up", daemon=True).start()


def _generate(task: str, image) -> str:
    import torch

    processor, model = _load()
    inputs = processor(text=task, images=image, return_tensors="pt")
    with torch.inference_mode():
        ids = model.generate(**inputs, max_new_tokens=600, num_beams=1, do_sample=False)
    if task == "<OCR_WITH_REGION>":
        # Line by line: plain "<OCR>" runs the words at each line break
        # together ("fundusphotographs"), which a reader of the answer would
        # then see quoted back.
        raw = processor.batch_decode(ids, skip_special_tokens=False)[0]
        found = processor.post_process_generation(raw, task=task, image_size=image.size)
        return "\n".join(line.strip() for line in found[task]["labels"] if line.strip())
    return processor.batch_decode(ids, skip_special_tokens=True)[0].strip()


def read_image(data: bytes) -> tuple[str, str]:
    """
    (text found in the image, description of it). The description is empty
    when the image is mostly text. Raises on an image that cannot be decoded.
    """
    from PIL import Image

    image = Image.open(io.BytesIO(data))
    if image.width * image.height > _MAX_PIXELS:
        raise ValueError("image too large")
    image = image.convert("RGB")
    with _lock:
        text = _generate("<OCR_WITH_REGION>", image)
        caption = (_generate("<MORE_DETAILED_CAPTION>", image)
                   if len(text.split()) < _DESCRIBE_BELOW_WORDS else "")
    return text, caption
