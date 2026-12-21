"""Animate the Ceefax pages into a 1080x1920 MP4 reel with background music."""
from __future__ import annotations

import hashlib
import subprocess
from datetime import datetime
from pathlib import Path


from pages import ReelPage
from teletext import (
    BLACK,
    COLS,
    FRAME_H,
    FRAME_W,
    GREEN,
    ROWS,
    WHITE,
    YELLOW,
    Page,
    compose_frame,
    render_grid,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SOUNDS_DIR = REPO_ROOT / "assets" / "sounds"

FPS = 25  # PAL, as Ceefax was
SEARCH_SECONDS = 0.5  # header page number rolls while "searching"
REVEAL_SECONDS = 0.6  # page draws in row by row
FLASH_PERIOD = 1.0
FLASH_ON = 0.7


def _ffmpeg() -> str:
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return "ffmpeg"


def _header(page: Page, *, requested: int, rolling: int, clock: datetime, searching: bool) -> None:
    """Row 0: ' P392  BROCHFAX 392 Sun 20 Dec 19:00/07'. Green while searching, like a real set."""
    text = (
        f" P{requested:03d}  BROCHFAX {rolling:03d} {clock.strftime('%a')} "
        f"{clock.day:>2} {clock.strftime('%b')} {clock.strftime('%H:%M/%S')}"
    )
    text = text.ljust(COLS)[:COLS]
    fg = GREEN if searching else WHITE
    for c in range(COLS):
        page.cells[0][c].bg = BLACK
    page.put(0, 0, text[:7], WHITE)
    page.put(0, 7, text[7:16], fg)
    page.put(0, 16, text[16:], YELLOW if not searching else fg)


def _with_header(src: Page, **kw) -> Page:
    p = Page(src.number, src.subpage)
    p.cells = [[type(c)(c.ch, c.fg, c.bg, c.dh, c.flash) for c in row] for row in src.cells]
    _header(p, **kw)
    return p


def pick_track(key: str) -> Path | None:
    if not SOUNDS_DIR.exists():
        return None
    tracks = sorted(
        (p for p in SOUNDS_DIR.iterdir() if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg", ".flac"}),
        key=lambda p: p.name.lower(),
    )
    if not tracks:
        return None
    return max(tracks, key=lambda p: hashlib.sha1(f"weekly|{key}|{p.name.lower()}".encode()).hexdigest())


def build_reel(seq: list[ReelPage], output: Path, *, start_clock: datetime, music_key: str) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)

    # Timeline: (page, start_time, search?, hold)
    seq = [item for item in seq if not item.carousel_only]
    timeline = []
    t = 0.0
    for item in seq:
        search = SEARCH_SECONDS if item.search else 0.0
        dur = search + REVEAL_SECONDS + item.hold
        timeline.append((item, t, search, dur))
        t += dur
    total = t
    n_frames = int(round(total * FPS))

    track = pick_track(music_key)
    cmd = [
        _ffmpeg(), "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{FRAME_W}x{FRAME_H}", "-r", str(FPS), "-i", "-",
    ]
    if track:
        cmd += ["-stream_loop", "-1", "-i", str(track)]
        fade_start = max(0.0, total - 2.0)
        cmd += [
            "-filter_complex", f"[1:a]atrim=0:{total:.3f},afade=t=in:d=0.5,afade=t=out:st={fade_start:.3f}:d=2,volume=0.8[a]",
            "-map", "0:v", "-map", "[a]", "-c:a", "aac", "-b:a", "192k",
        ]
    cmd += [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-r", str(FPS), "-t", f"{total:.3f}", "-movflags", "+faststart", str(output),
    ]
    print(f"Encoding {n_frames} frames ({total:.1f}s) with music: {track.name if track else 'none'}")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    cache: dict[tuple, bytes] = {}
    prev_page: Page | None = None
    seg_idx = 0
    for f in range(n_frames):
        now = f / FPS
        while seg_idx + 1 < len(timeline) and now >= timeline[seg_idx + 1][1]:
            prev_page = timeline[seg_idx][0].page
            seg_idx += 1
        item, start, search, _dur = timeline[seg_idx]
        local = now - start
        clock = start_clock.replace(microsecond=0) + _seconds(now)
        target = item.page

        if local < search:
            # Old page stays up while the header rolls through page numbers
            frac = local / search
            prev_num = prev_page.number if prev_page else 100
            span = (target.number - prev_num) % 1000 or 1000
            rolling = (prev_num + max(1, int(frac * span * 3))) % 1000
            if rolling == target.number:
                rolling = (rolling + 1) % 1000
            base = prev_page if prev_page else Page(target.number)
            rows_visible = ROWS
            key = ("search", id(base), rolling, clock.second, target.number)
            header = dict(requested=target.number, rolling=rolling or 100, clock=clock, searching=True)
        else:
            base = target
            reveal = (local - search) / REVEAL_SECONDS
            rows_visible = ROWS if (reveal >= 1 or seg_idx == 0) else max(1, int(reveal * ROWS))
            key = ("show", id(base), rows_visible, clock.second)
            header = dict(requested=target.number, rolling=target.number, clock=clock, searching=False)

        flash_on = (now % FLASH_PERIOD) < FLASH_ON
        key = key + (flash_on,)
        data = cache.get(key)
        if data is None:
            page = _with_header(base, **header)
            grid = render_grid(page, flash_on=flash_on, rows_visible=rows_visible)
            if rows_visible < ROWS:
                # Header row is always live
                grid[: grid.shape[0] // ROWS] = render_grid(page, flash_on=flash_on)[: grid.shape[0] // ROWS]
            data = compose_frame(grid).tobytes()
            if len(cache) > 400:
                cache.clear()
            cache[key] = data
        proc.stdin.write(data)  # type: ignore[union-attr]

    proc.stdin.close()  # type: ignore[union-attr]
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed to encode the reel")
    print(f"Wrote {output}")
    return output


def _seconds(s: float):
    from datetime import timedelta

    return timedelta(seconds=int(s))


def render_still(page: Page, path: Path, clock: datetime) -> Path:
    from PIL import Image

    p = _with_header(page, requested=page.number, rolling=page.number, clock=clock, searching=False)
    Image.fromarray(compose_frame(render_grid(p))).save(path)
    return path


SLIDE_W, SLIDE_H = 1080, 1350  # Instagram's 4:5 portrait


def render_slide(page: Page, path: Path, clock: datetime) -> Path:
    """A carousel slide: the page at full size (1080x1344) on a 1080x1350 4:5 JPEG."""
    import numpy as np
    from PIL import Image

    from teletext import GRID_H, GRID_W

    p = _with_header(page, requested=page.number, rolling=page.number, clock=clock, searching=False)
    slide = np.zeros((SLIDE_H, SLIDE_W, 3), dtype=np.uint8)
    top = (SLIDE_H - GRID_H) // 2
    slide[top:top + GRID_H, (SLIDE_W - GRID_W) // 2:(SLIDE_W - GRID_W) // 2 + GRID_W] = render_grid(p)
    Image.fromarray(slide).save(path, "JPEG", quality=92, subsampling=0)
    return path
