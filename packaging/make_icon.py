"""Draws the app icon (a crosshair over a play button, in the app's amber) at every Windows icon size."""
import sys
from PIL import Image, ImageDraw

S = 512
im = Image.new("RGBA", (S, S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
d.rounded_rectangle((16, 16, S - 16, S - 16), radius=110, fill=(26, 29, 35, 255), outline=(46, 51, 61, 255), width=8)
amber = (232, 163, 61, 255)
c = S // 2
d.ellipse((c - 150, c - 150, c + 150, c + 150), outline=amber, width=34)
for x0, y0, x1, y1 in ((c - 17, 70, c + 17, 150), (c - 17, S - 150, c + 17, S - 70), (70, c - 17, 150, c + 17), (S - 150, c - 17, S - 70, c + 17)):
    d.rounded_rectangle((x0, y0, x1, y1), radius=10, fill=amber)
d.polygon([(c - 42, c - 66), (c - 42, c + 66), (c + 72, c)], fill=(243, 189, 99, 255))
im.save(sys.argv[1], sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
