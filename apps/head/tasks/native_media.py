"""Local RGB batches, masks and previews using Pillow and NumPy."""


def image(frame):
    import numpy as np

    pixels = np.asarray(frame, dtype=np.float32)
    return (pixels[None] if pixels.ndim == 3 else pixels) / 255.0


def copy_input(value, kind):
    """Keep the original value in the run cache when adapting an outgoing edge."""
    if kind in {"IMAGE", "MASK"}:
        import numpy as np
        if isinstance(value, np.ndarray):
            return value.copy()
    return value


def load(path, name):
    import numpy as np
    from PIL import Image, ImageOps, ImageSequence

    with Image.open(path) as original:
        images, masks = [], []
        for frame in ImageSequence.Iterator(original):
            frame = ImageOps.exif_transpose(frame)
            images.append(image(frame.convert("RGB"))[0])
            if "A" in frame.getbands() or "transparency" in frame.info:
                alpha = np.asarray(frame.convert("RGBA").getchannel("A"), dtype=np.float32)
                masks.append(1.0 - alpha / 255.0)
            else:
                masks.append(None)
        shape = images[0].shape[:2] if any(m is not None for m in masks) else (64, 64)
        return np.stack(images), np.stack([m if m is not None else np.zeros(shape, np.float32) for m in masks])


def save(batch, folder, prefix, preview):
    import numpy as np
    from PIL import Image

    paths = []
    counter = 1
    for frame in batch:
        output = Image.fromarray(np.clip(frame * 255.0, 0, 255).astype(np.uint8))
        while True:
            path = folder / f"{prefix}_{counter:05}_.png"
            counter += 1
            try:
                handle = path.open("xb")
            except FileExistsError:
                continue
            with handle:
                output.save(handle, format="PNG", compress_level=1 if preview else 4)
            paths.append(path)
            break
    return paths
