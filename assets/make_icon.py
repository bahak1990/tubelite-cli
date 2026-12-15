"""Generate a sleek TubeWork .ico and .png logo."""

from pathlib import Path
from PIL import Image, ImageDraw

OUT_DIR = Path(__file__).resolve().parent
SIZE = 512

img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)

# Pure black squircle background with subtle dark border
pad = 24
draw.rounded_rectangle(
    [pad, pad, SIZE - pad, SIZE - pad],
    radius=110,
    fill=(8, 8, 10, 255),
    outline=(48, 48, 56, 255),
    width=10,
)

# Subtle inner highlight ring
draw.rounded_rectangle(
    [pad + 18, pad + 18, SIZE - pad - 18, SIZE - pad - 18],
    radius=92,
    outline=(26, 26, 32, 255),
    width=4,
)

# Crisp white play triangle
tri = [
    (194, 152),
    (194, 360),
    (368, 256),
]
draw.polygon(tri, fill=(255, 255, 255, 255))

# Emerald AI spark dot in top-right corner
cx, cy, r = 382, 130, 26
draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(16, 185, 129, 255))

img.resize((256, 256), Image.LANCZOS).save(OUT_DIR / "tubework.png")
img.save(
    OUT_DIR / "tubework.ico",
    format="ICO",
    sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)
print("ICON_OK", OUT_DIR / "tubework.ico")
