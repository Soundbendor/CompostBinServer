"""Shelved CV segmentation overlay hook for future FoodWasteDetect integration.

Automated computer-vision segmentation masks are intentionally disabled while
``FoodWasteDetect`` is being refactored into a versioned inference service.
This module defines the typed boundary so ``views/scan_explorer.py`` can pass
canonical RGB images through a stable no-op hook today and enable interactive
mask rendering later without rewriting the UI pipeline.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Optional

ENABLE_CV_SEGMENTATION: bool = False


@dataclass(frozen=True)
class SegmentationMask:
    """Typed mask payload expected from a future FoodWasteDetect inference API.

    Attributes:
        label: Predicted food item or waste class name (e.g. ``"banana_peel"``).
        waste_type: Coarse stream category (e.g. ``"compost"``, ``"trash"``).
        confidence: Model confidence score in ``[0.0, 1.0]``.
        polygon: Optional list of ``(x, y)`` vertices in pixel or normalized
            image coordinates defining the segmented region outline.
        rle_mask: Optional COCO-style run-length encoded bitmask dict
            (``{"size": [height, width], "counts": ...}``) for dense masks.
        bbox: Optional bounding box ``(x_min, y_min, x_max, y_max)``.
        model_version: Optional immutable model artifact or release identifier.
    """

    label: str
    waste_type: str
    confidence: float
    polygon: list[tuple[float, float]] = field(default_factory=list)
    rle_mask: Optional[dict[str, Any]] = None
    bbox: Optional[tuple[float, float, float, float]] = None
    model_version: Optional[str] = None


def render_segmentation_overlay(
    image_bytes: bytes,
    masks: Optional[Sequence[SegmentationMask]] = None,
    *,
    enabled: bool = ENABLE_CV_SEGMENTATION,
) -> bytes:
    """Composite CV segmentation masks onto canonical RGB bytes (currently a no-op).

    Future FoodWasteDetect Integration Contract:
        1. Canonical raw RGB media (``colorImage``) remains immutable on disk;
           derived predictions are stored separately as structured polygon or
           COCO RLE ``SegmentationMask`` records tied to a ``model_version``.
        2. When ``ENABLE_CV_SEGMENTATION`` is enabled and ``masks`` is
           non-empty, this function will decode ``image_bytes`` in memory with
           Pillow, draw translucent per-class polygon/RLE fills with crisp
           contours and confidence labels, and return the composited image
           bytes.
        3. While ``ENABLE_CV_SEGMENTATION`` is ``False`` (current state), this
           function unconditionally returns ``image_bytes`` untouched.
    """
    if not enabled or not masks:
        return image_bytes
    return image_bytes
