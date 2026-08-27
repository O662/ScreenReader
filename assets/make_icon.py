"""Generate assets/screenreader.ico.

Run with `python assets/make_icon.py` after changing the design. Drawn at 4x and
downscaled so the edges stay smooth, with deliberately heavy strokes - the icon
has to stay readable at 16 pixels in the Start menu.
"""

import os

from PIL import Image, ImageDraw

SCALE = 4
SIZE = 256 * SCALE
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]

BLUE = (59, 130, 246)
BLUE_DARK = (37, 99, 235)
WHITE = (255, 255, 255)


def rounded(draw, box, radius, fill):
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def build():
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    unit = SIZE / 256.0

    def u(value):
        return value * unit

    # Background tile with a soft vertical gradient.
    tile = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    tile_draw = ImageDraw.Draw(tile)
    for y in range(SIZE):
        blend = y / SIZE
        colour = tuple(
            int(BLUE[i] + (BLUE_DARK[i] - BLUE[i]) * blend) for i in range(3)
        )
        tile_draw.line([(0, y), (SIZE, y)], fill=colour + (255,))
    mask = Image.new("L", (SIZE, SIZE), 0)
    rounded(ImageDraw.Draw(mask), [0, 0, SIZE - 1, SIZE - 1], int(u(56)), 255)
    image.paste(tile, (0, 0), mask)

    # The page being read.
    page = [u(38), u(46), u(130), u(210)]
    rounded(draw, page, int(u(12)), WHITE)

    # Lines of text on it.
    line_x0, line_x1 = u(56), u(112)
    for index, y in enumerate((u(78), u(106), u(134), u(162))):
        end = line_x1 if index < 3 else u(94)
        rounded(draw, [line_x0, y, end, y + u(13)], int(u(6)), BLUE_DARK)

    # Sound coming off the page.
    centre_x, centre_y = u(126), u(128)
    for radius in (u(46), u(76), u(106)):
        box = [centre_x - radius, centre_y - radius,
               centre_x + radius, centre_y + radius]
        draw.arc(box, start=-52, end=52, fill=WHITE, width=int(u(13)))

    return image


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    icon = build()
    frames = [icon.resize((s, s), Image.LANCZOS) for s in SIZES]

    ico_path = os.path.join(here, "screenreader.ico")
    frames[-1].save(ico_path, format="ICO",
                    sizes=[(s, s) for s in SIZES])
    icon.resize((256, 256), Image.LANCZOS).save(
        os.path.join(here, "screenreader.png"))

    # A contact sheet, to eyeball the small sizes where detail breaks down.
    sheet = Image.new("RGBA", (560, 300), (28, 30, 34, 255))
    x = 20
    for size in (16, 24, 32, 48, 64, 128):
        sheet.paste(icon.resize((size, size), Image.LANCZOS), (x, 150 - size // 2))
        x += size + 26
    sheet.save(os.path.join(here, "preview.png"))
    print("wrote", ico_path)


if __name__ == "__main__":
    main()
