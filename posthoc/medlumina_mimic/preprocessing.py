

from PIL import Image


def letterbox(image: Image.Image, fill: int = 0) -> Image.Image:
  
    w, h = image.size
    side = max(w, h)
    canvas = Image.new(image.mode, (side, side), fill)
    canvas.paste(image, ((side - w) // 2, (side - h) // 2))
    return canvas