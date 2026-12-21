"""A small teletext (Ceefax-style) page model and renderer.

The screen is a 40-column grid of character cells. Each cell holds a character or a
2x3 "sextant" mosaic block, a foreground and background colour, and optional
double-height and flash attributes, just like a real teletext page.

Text is drawn from a 9x16 one-bit glyph and scaled up 3x with no smoothing, which
gives the chunky pixel look of a 1980s set-top decoder.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
FONT_PATH = REPO_ROOT / "assets" / "fonts" / "DejaVuSansMono-Bold.ttf"

# Output frame (vertical reel)
FRAME_W = 1080
FRAME_H = 1920

# Teletext grid
COLS = 40
ROWS = 28
SCALE = 3
BASE_W = 9
BASE_H = 16
CELL_W = BASE_W * SCALE  # 27
CELL_H = BASE_H * SCALE  # 48
GRID_W = COLS * CELL_W  # 1080
GRID_H = ROWS * CELL_H  # 1344

# Where the page sits in the 1080x1920 reel. Instagram shows reels in the feed and on the
# profile grid cropped to 4:5 (the middle 1080x1350, i.e. y 285-1635), and full-screen
# Reels cover the bottom with the caption and buttons. So the page is scaled down a little
# and placed in the band that survives both: y 330 to 1510.
SAFE_TOP = 330
SAFE_BOTTOM = 1510
PAGE_SCALE = (SAFE_BOTTOM - SAFE_TOP) / GRID_H  # about 0.88
PAGE_W = round(GRID_W * PAGE_SCALE)
PAGE_H = SAFE_BOTTOM - SAFE_TOP
PAGE_LEFT = (FRAME_W - PAGE_W) // 2

# The eight teletext colours
BLACK = (0, 0, 0)
RED = (255, 0, 0)
GREEN = (0, 255, 0)
YELLOW = (255, 255, 0)
BLUE = (0, 0, 255)
MAGENTA = (255, 0, 255)
CYAN = (0, 255, 255)
WHITE = (255, 255, 255)


@dataclass
class Cell:
    ch: str | int = " "  # str for text; int 0..63 for a sextant mosaic
    fg: tuple[int, int, int] = WHITE
    bg: tuple[int, int, int] = BLACK
    dh: str = ""  # "", "top" or "bottom" (double height halves)
    flash: bool = False


class Page:
    def __init__(self, number: int, subpage: tuple[int, int] | None = None) -> None:
        self.number = number
        self.subpage = subpage
        self.cells = [[Cell() for _ in range(COLS)] for _ in range(ROWS)]

    # ----- writing helpers -------------------------------------------------
    def put(
        self,
        row: int,
        col: int,
        text: str,
        fg=WHITE,
        bg=None,
        *,
        double: bool = False,
        flash: bool = False,
    ) -> None:
        if not (0 <= row < ROWS):
            return
        for i, ch in enumerate(text):
            c = col + i
            if not (0 <= c < COLS):
                break
            cell = self.cells[row][c]
            cell.ch = ch
            cell.fg = fg
            if bg is not None:
                cell.bg = bg
            cell.flash = flash
            cell.dh = "top" if double else ""
            if double and row + 1 < ROWS:
                below = self.cells[row + 1][c]
                below.ch = ch
                below.fg = fg
                if bg is not None:
                    below.bg = bg
                below.flash = flash
                below.dh = "bottom"

    def fill(self, row: int, bg, col0: int = 0, col1: int = COLS) -> None:
        if not (0 <= row < ROWS):
            return
        for c in range(max(0, col0), min(COLS, col1)):
            self.cells[row][c].bg = bg

    def mosaic(self, row: int, col: int, bits: int, fg=WHITE, bg=None) -> None:
        if 0 <= row < ROWS and 0 <= col < COLS:
            cell = self.cells[row][col]
            cell.ch = int(bits) & 63
            cell.fg = fg
            if bg is not None:
                cell.bg = bg
            cell.dh = ""

    def big_text(self, row: int, col: int, word: str, fg=YELLOW, bg=BLUE) -> int:
        """Draw a word in 5x7 block letters made of sextant mosaics (3 rows tall).

        Returns the number of columns used.
        """
        pixels: list[list[int]] = [[] for _ in range(9)]  # 7 rows + 1 pad top and bottom
        for i, ch in enumerate(word.upper()):
            glyph = BIG_FONT.get(ch, BIG_FONT[" "])
            width = len(glyph[0])
            for y in range(9):
                src = glyph[y - 1] if 1 <= y <= 7 else "." * width
                pixels[y].extend(1 if p == "#" else 0 for p in src)
                if i < len(word) - 1:
                    pixels[y].append(0)  # letter spacing
        width_px = len(pixels[0])
        if width_px % 2:
            for y in range(9):
                pixels[y].append(0)
            width_px += 1
        cols = width_px // 2
        for cy in range(3):
            for cx in range(cols):
                bits = 0
                for sy in range(3):
                    for sx in range(2):
                        if pixels[cy * 3 + sy][cx * 2 + sx]:
                            bits |= 1 << (sy * 2 + sx)
                self.mosaic(row + cy, col + cx, bits, fg=fg, bg=bg)
        return cols


    def pixels(self, row: int, col: int, bitmap: list[list[tuple[int, int, int]]]) -> None:
        """Draw a colour bitmap as sextant mosaics: 2 pixels per column, 3 pixels per row.

        Like real teletext, each cell can hold only two colours. When a cell's six pixels
        use more, the pair that matches them best is kept.
        """
        height = len(bitmap)
        width = len(bitmap[0]) if height else 0
        for cy in range((height + 2) // 3):
            for cx in range((width + 1) // 2):
                px = []
                for sy in range(3):
                    for sx in range(2):
                        y, x = cy * 3 + sy, cx * 2 + sx
                        px.append(bitmap[y][x] if y < height and x < width else BLACK)
                colours = sorted(set(px), key=lambda c: (-px.count(c), c != BLACK))
                if len(colours) > 2:
                    best = None
                    for i, a in enumerate(colours):
                        for b in colours[i + 1 :]:
                            err = sum(min(_dist(c, a), _dist(c, b)) for c in px)
                            if best is None or err < best[0]:
                                best = (err, a, b)
                    _, a, b = best
                    px = [a if _dist(c, a) <= _dist(c, b) else b for c in px]
                    colours = sorted(set(px), key=lambda c: (-px.count(c), c != BLACK))
                bg = colours[0]
                fg = colours[1] if len(colours) > 1 else bg
                bits = sum(1 << i for i, c in enumerate(px) if c != bg)
                self.mosaic(row + cy, col + cx, bits, fg=fg, bg=bg)


def _dist(a, b) -> int:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2


def big_text_width(word: str) -> int:
    """Columns that big_text() needs for this word."""
    px = sum(len(BIG_FONT.get(ch, BIG_FONT[" "])[0]) for ch in word.upper()) + max(0, len(word) - 1)
    return (px + 1) // 2


def letters_bitmap(word: str) -> list[list[int]]:
    """5x7 block letters with one pixel between them, as a 7-row 0/1 bitmap."""
    rows: list[list[int]] = [[] for _ in range(7)]
    for i, ch in enumerate(word.upper()):
        glyph = BIG_FONT.get(ch, BIG_FONT[" "])
        for y in range(7):
            rows[y].extend(1 if p == "#" else 0 for p in glyph[y])
            if i < len(word) - 1:
                rows[y].append(0)
    return rows


# 5x7 block letters for the masthead and section titles
BIG_FONT: dict[str, list[str]] = {
    " ": ["...", "...", "...", "...", "...", "...", "..."],
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "C": [".###.", "#...#", "#....", "#....", "#....", "#...#", ".###."],
    "D": ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".###."],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": ["###", ".#.", ".#.", ".#.", ".#.", ".#.", "###"],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "N": ["#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"],
    "X": ["#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "J": ["..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."],
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "Q": [".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"],
    "V": ["#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    "0": [".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": ["#####", "...#.", "..#..", "...#.", "....#", "#...#", ".###."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": ["..##.", ".#...", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "...#.", ".##.."],
    "-": [".....", ".....", ".....", "#####", ".....", ".....", "....."],
    "'": ["#", "#", ".", ".", ".", ".", "."],
    ".": [".", ".", ".", ".", ".", ".", "#"],
}


# ----- rendering --------------------------------------------------------------
@lru_cache(maxsize=1)
def _font() -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_PATH), 14)


@lru_cache(maxsize=512)
def _glyph_base(ch: str) -> np.ndarray:
    """One-bit 9x16 glyph."""
    img = Image.new("1", (BASE_W, BASE_H), 0)
    draw = ImageDraw.Draw(img)
    draw.fontmode = "1"
    font = _font()
    left, top, right, bottom = font.getbbox(ch)
    w = right - left
    x = (BASE_W - w) // 2 - left
    # At 14px DejaVu caps sit on rows 3-12 and descenders reach row 16, so lift by one row
    # to keep g, j, p, q and y whole inside the 16-row cell.
    y = -1
    draw.text((x, y), ch, font=font, fill=1)
    return np.array(img, dtype=bool)


@lru_cache(maxsize=1024)
def _glyph_mask(ch: str, dh: str) -> np.ndarray:
    base = _glyph_base(ch)
    if dh:
        tall = np.repeat(base, 2, axis=0)
        base = tall[:BASE_H] if dh == "top" else tall[BASE_H:]
    return np.repeat(np.repeat(base, SCALE, axis=0), SCALE, axis=1)


@lru_cache(maxsize=64)
def _mosaic_mask(bits: int) -> np.ndarray:
    mask = np.zeros((CELL_H, CELL_W), dtype=bool)
    xs = (0, 14, CELL_W)
    ys = (0, 16, 32, CELL_H)
    for sy in range(3):
        for sx in range(2):
            if bits & (1 << (sy * 2 + sx)):
                mask[ys[sy] : ys[sy + 1], xs[sx] : xs[sx + 1]] = True
    return mask


def render_grid(page: Page, *, flash_on: bool = True, rows_visible: int = ROWS) -> np.ndarray:
    """Render the page grid to an RGB array (GRID_H x GRID_W x 3)."""
    out = np.zeros((GRID_H, GRID_W, 3), dtype=np.uint8)
    for r in range(ROWS):
        y0 = r * CELL_H
        visible = r < rows_visible
        for c in range(COLS):
            cell = page.cells[r][c]
            x0 = c * CELL_W
            block = out[y0 : y0 + CELL_H, x0 : x0 + CELL_W]
            if not visible:
                continue
            block[:] = cell.bg
            if cell.flash and not flash_on:
                continue
            if isinstance(cell.ch, int):
                mask = _mosaic_mask(cell.ch)
            else:
                if cell.ch == " ":
                    continue
                mask = _glyph_mask(cell.ch, cell.dh)
            block[mask] = cell.fg
    return out


def compose_frame(grid: np.ndarray) -> np.ndarray:
    """Scale the page into the crop-safe band of a full 1080x1920 black frame."""
    page = np.asarray(Image.fromarray(grid).resize((PAGE_W, PAGE_H), Image.Resampling.BOX))
    frame = np.zeros((FRAME_H, FRAME_W, 3), dtype=np.uint8)
    frame[SAFE_TOP:SAFE_BOTTOM, PAGE_LEFT:PAGE_LEFT + PAGE_W] = page
    return frame


# ----- club badge -------------------------------------------------------------------------
MINI_DIGITS = {
    "0": ["###", "#.#", "#.#", "#.#", "###"],
    "1": [".#.", "##.", ".#.", ".#.", "###"],
    "9": ["###", "#.#", "###", "..#", "###"],
}


def badge_bitmap(fg=WHITE, bg=BLACK) -> list[list[tuple[int, int, int]]]:
    """The FFC badge drawn by hand on the block-graphics grid: a black shield with a thick
    white outline, FFC, the ball and line, and 1910. 28 x 30 block pixels (14 cols x 10 rows)."""
    W, H = 28, 30
    taper_from = H - 11
    px = [[0] * W for _ in range(H)]

    def inside(x, y):
        if y < taper_from:
            return 0 <= x < W
        inset = y - taper_from + 1
        return inset <= x < W - inset

    for y in range(H):
        for x in range(W):
            if not inside(x, y):
                continue
            # 2-pixel outline: on the edge if a neighbour within 2 px is outside the shield
            edge = y < 2 or any(not inside(x + dx, y + dy) for dx, dy in
                                ((-2, 0), (2, 0), (0, 2), (-1, 1), (1, 1), (-2, 1), (2, 1)))
            px[y][x] = 1 if edge else 0
    # FFC in 5x7 block letters
    letters = letters_bitmap("FFC")
    lx = (W - len(letters[0])) // 2
    for y, row in enumerate(letters):
        for x, v in enumerate(row):
            if v:
                px[3 + y][lx + x] = 1
    # line with the ball in the middle
    for x in range(4, W - 4):
        px[12][x] = 1
    for y in (11, 12, 13):
        for x in range(W // 2 - 2, W // 2 + 1):
            px[y][x] = 1
    # 1910
    digits = "1910"
    dx = (W - (len(digits) * 4 - 1)) // 2
    for i, ch in enumerate(digits):
        for y, row in enumerate(MINI_DIGITS[ch]):
            for x, c in enumerate(row):
                if c == "#":
                    px[15 + y][dx + i * 4 + x] = 1
    return [[fg if v else bg for v in row] for row in px]
