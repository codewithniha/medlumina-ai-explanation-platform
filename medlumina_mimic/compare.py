"""
Module 5 -- Disease Prediction and Visual Explanation Module
FE-4: Support side-by-side comparison of original and annotated X-rays
for better understanding.

Deliberately simple: two images, a thin divider, and a caption under
each -- this is a comparison view for a person to look at, not another
data structure anything downstream parses.
"""

from typing import Tuple

from PIL import Image, ImageDraw, ImageFont

from .config5 import COMPARISON_GAP_PX, COMPARISON_CAPTION_HEIGHT, COMPARISON_BG


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def make_side_by_side(
    original: Image.Image,
    annotated: Image.Image,
    captions: Tuple[str, str] = ("Original X-ray", "Annotated -- Visual Explanation"),
) -> Image.Image:
    """
    :param original: the same padded image passed into
        annotate.draw_annotated_xray() (pre-annotation).
    :param annotated: the image returned by draw_annotated_xray() --
        already includes the label margin, which is fine; the two
        panels don't need to be the same width, only the same height.
    """
    orig = original.convert("RGB")
    ann = annotated.convert("RGB")

    # Match panel heights (scale the shorter one up) so both sit on one
    # row cleanly; width is whatever each panel's own aspect ratio gives.
    target_h = max(orig.height, ann.height)
    if orig.height != target_h:
        orig = orig.resize((int(orig.width * target_h / orig.height), target_h))
    if ann.height != target_h:
        ann = ann.resize((int(ann.width * target_h / ann.height), target_h))

    canvas_w = orig.width + COMPARISON_GAP_PX + ann.width
    canvas_h = target_h + COMPARISON_CAPTION_HEIGHT
    canvas = Image.new("RGB", (canvas_w, canvas_h), COMPARISON_BG)

    canvas.paste(orig, (0, COMPARISON_CAPTION_HEIGHT))
    canvas.paste(ann, (orig.width + COMPARISON_GAP_PX, COMPARISON_CAPTION_HEIGHT))

    draw = ImageDraw.Draw(canvas)
    font = _font(max(14, canvas_w // 60))
    draw.text((8, 8), captions[0], fill=(230, 230, 230), font=font)
    draw.text((orig.width + COMPARISON_GAP_PX + 8, 8), captions[1], fill=(230, 230, 230), font=font)
    draw.line(
        [(orig.width + COMPARISON_GAP_PX // 2, 0), (orig.width + COMPARISON_GAP_PX // 2, canvas_h)],
        fill=(90, 90, 90), width=1,
    )

    return canvas
