# -*- coding: utf-8 -*-
"""
Quick Image Compression & Resizing  |  ضغط وتغيير أبعاد الصور السريع
=====================================================================
Offline Windows desktop app (Python 3.10+).

    pip install customtkinter tkinterdnd2 pillow
    python main.py

Structure of this file
  1) USER SETTINGS  (name / links / version)       <- edit the links here
  2) Theme, helpers, gradient renderer
  3) Image engine   (pure Pillow, no GUI)          <- compress / resize / EXIF
  4) Custom widgets (gradient canvases, drop zone)
  5) The App        (3 pages + background worker)

Note about Arabic: on Windows, Tk draws Arabic natively (letter joining and
right-to-left). So no extra reshaping libraries are needed or wanted here.
"""
from __future__ import annotations

import io
import math
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageOps, ImageTk
from tkinterdnd2 import DND_FILES, TkinterDnD

Image.MAX_IMAGE_PIXELS = 400_000_000  # allow very large scans/panoramas

# ============================================================================
# 1) USER SETTINGS
# ============================================================================
# [EDIT HERE: PUT YOUR X AND GITHUB LINKS]
DEVELOPER_NAME = "IBRAHIM MOHAMMED ALHMMOD"
DEVELOPER_TITLE = "مطور برمجيات"
X_URL = "https://x.com/ub_5l"
GITHUB_URL = "https://github.com/ub5l"
APP_VERSION = "v1.0.0"

# ============================================================================
# 2) THEME + HELPERS
# ============================================================================
NAVY, NAVY_2, ROYAL = "#0A192F", "#112240", "#1E3A8A"
ROYAL_HOVER = "#27489F"
ICE, WHITE = "#F8FAFC", "#FFFFFF"
BORDER, TEXT, MUTED = "#D5DDEC", "#0F1B33", "#64748B"
GREEN, RED, ORANGE = "#15803D", "#B91C1C", "#B45309"
SOFT_BLUE, SOFT_BLUE_HOVER = "#EAF0FB", "#D8E3F8"

SUPPORTED = {".jpg", ".jpeg", ".png", ".webp"}
EXT_FOR = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
OUT_NAME = "Compressed_Images"

FONT_FAMILY = "Segoe UI"  # replaced at start-up by the best installed font
UI_SCALE = 1.0            # replaced at start-up (Windows display scaling)

ctk.set_appearance_mode("Light")
ctk.set_default_color_theme("blue")


def px(v: float) -> int:
    """Logical pixels -> real pixels (for raw tk.Canvas widgets)."""
    return int(round(v * UI_SCALE))


def cfont(size: int, bold: bool = False) -> tuple:
    """Font tuple for raw Tk widgets / canvas text (pixel-sized)."""
    return (FONT_FAMILY, -px(size), "bold" if bold else "normal")


_font_cache: dict = {}


def F(size: int, bold: bool = False) -> ctk.CTkFont:
    key = (FONT_FAMILY, size, bold)
    if key not in _font_cache:
        _font_cache[key] = ctk.CTkFont(family=FONT_FAMILY, size=size,
                                       weight="bold" if bold else "normal")
    return _font_cache[key]


_AR = re.compile(r"[\u0600-\u06FF]")
_LAT = re.compile(r"[A-Za-z]")


def ar(text: str) -> str:
    """Strings that mix Arabic and Latin letters are wrapped in an RTL embedding
    so words such as JPG / KB keep the correct visual order inside the sentence."""
    if _AR.search(text) and _LAT.search(text):
        return "\u202B" + text + "\u202C"
    return text


def pick_font(root) -> str:
    available = set(tkfont.families(root))
    for name in ("Cairo", "Segoe UI", "Tahoma", "Arial"):
        if name in available:
            return name
    return "Segoe UI"


def hex_to_rgb(h: str) -> tuple:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(c) -> str:
    return "#%02x%02x%02x" % tuple(int(v) for v in c)


def color_at(stops, t: float) -> tuple:
    """stops = [(0..1, (r,g,b)), ...] sorted by position."""
    for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
        if t <= p1:
            u = 0.0 if p1 == p0 else min(1.0, max(0.0, (t - p0) / (p1 - p0)))
            return tuple(a + (b - a) * u for a, b in zip(c0, c1))
    return stops[-1][1]


def blend(c1, c2, t: float) -> str:
    return rgb_to_hex(tuple(a + (b - a) * t for a, b in zip(c1, c2)))


def make_gradient(w: int, h: int, stops, vertical=False, radius=0, bg=WHITE) -> Image.Image:
    """Smooth multi-stop linear gradient, optionally with rounded corners."""
    stops = [(p, c if isinstance(c, tuple) else hex_to_rgb(c)) for p, c in stops]
    n = h if vertical else w
    strip = Image.new("RGB", (1, n) if vertical else (n, 1))
    pix = strip.load()
    for i in range(n):
        col = tuple(int(v) for v in color_at(stops, i / max(1, n - 1)))
        if vertical:
            pix[0, i] = col
        else:
            pix[i, 0] = col
    img = strip.resize((w, h), Image.Resampling.NEAREST)
    if radius > 0:
        ss = 4  # supersample for anti-aliased corners
        mask = Image.new("L", (w * ss, h * ss), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1),
                                               radius=radius * ss, fill=255)
        mask = mask.resize((w, h), Image.Resampling.LANCZOS)
        base = Image.new("RGB", (w, h), bg)
        base.paste(img, (0, 0), mask)
        img = base
    return img


def fmt_size(b: float) -> str:
    if b < 1024 * 1024:
        return f"{b / 1024:.1f} KB" if b < 10 * 1024 else f"{b / 1024:.0f} KB"
    return f"{b / 1024 / 1024:.2f} MB"


def shorten(name: str, limit: int) -> str:
    if len(name) <= limit:
        return name
    stem, ext = os.path.splitext(name)
    return stem[:max(4, limit - len(ext) - 1)] + "…" + ext


def open_path(path: str):
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as exc:  # pragma: no cover
        messagebox.showerror("خطأ", f"تعذّر فتح المجلد:\n{exc}")


def make_avatar(size=220) -> Image.Image:
    S = size * 2
    base = make_gradient(S, S, [(0, ROYAL), (1, NAVY)])
    d = ImageDraw.Draw(base)
    d.ellipse((S * .33, S * .20, S * .67, S * .54), fill=WHITE)
    d.ellipse((S * .17, S * .60, S * .83, S * 1.25), fill=WHITE)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, S - 1, S - 1), fill=255)
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.paste(base, (0, 0), mask)
    return out.resize((size, size), Image.Resampling.LANCZOS)


def make_icon(kind: str, bg: str, size=48) -> Image.Image:
    """Tiny brand-style glyphs drawn with Pillow (X logo, GitHub-style mark)."""
    S = size * 4
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if kind == "x":
        d.polygon([(.10 * S, .08 * S), (.30 * S, .08 * S), (.90 * S, .92 * S), (.70 * S, .92 * S)], fill="white")
        d.line([(.88 * S, .08 * S), (.12 * S, .92 * S)], fill="white", width=int(.075 * S))
    else:
        d.ellipse((.08 * S, .16 * S, .92 * S, .94 * S), fill="white")
        d.polygon([(.12 * S, .40 * S), (.18 * S, .06 * S), (.46 * S, .20 * S)], fill="white")
        d.polygon([(.88 * S, .40 * S), (.82 * S, .06 * S), (.54 * S, .20 * S)], fill="white")
        for cx in (.34, .66):
            d.ellipse(((cx - .07) * S, .46 * S, (cx + .07) * S, .60 * S), fill=bg)
        d.polygon([(.44 * S, .70 * S), (.56 * S, .70 * S), (.50 * S, .78 * S)], fill=bg)
    return img.resize((size, size), Image.Resampling.LANCZOS)


# ============================================================================
# 3) IMAGE ENGINE (no GUI code in here)
# ============================================================================
@dataclass
class Settings:
    mode: str = "target"            # "target" (smart size) | "manual"
    target_kb: float = 500
    quality: int = 80
    width: int | None = None
    height: int | None = None
    keep_ratio: bool = True
    crop: bool = False              # crop-to-fill when both width & height given
    out_format: str = "same"        # same | JPEG | WEBP | PNG
    strip_exif: bool = True
    out_dir: str | None = None
    dpi: int | None = None


@dataclass
class Result:
    src: str
    ok: bool = True
    dst: str = ""
    orig_size: int = 0
    new_size: int = 0
    dims: tuple = (0, 0)
    note: str = ""
    error: str = ""


def has_alpha(img: Image.Image) -> bool:
    return img.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in img.info


def flatten_on_white(img: Image.Image) -> Image.Image:
    """Transparent PNG -> JPEG: fill the transparent area with white (no crash)."""
    if has_alpha(img):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return img if img.mode == "RGB" else img.convert("RGB")


def prepare_for_format(img: Image.Image, fmt: str) -> Image.Image:
    if fmt == "JPEG":
        return flatten_on_white(img)
    want = "RGBA" if has_alpha(img) else "RGB"
    if fmt == "PNG" and img.mode in ("L", "LA"):
        return img
    return img if img.mode == want else img.convert(want)


def apply_resize(img: Image.Image, s: Settings) -> Image.Image:
    w, h = s.width, s.height
    if not w and not h:
        return img
    if img.mode == "P":
        img = img.convert("RGBA" if has_alpha(img) else "RGB")
    ow, oh = img.size
    if s.crop and w and h:  # exact size, centre crop (slightly biased to the top for faces)
        return ImageOps.fit(img, (w, h), Image.Resampling.LANCZOS, centering=(0.5, 0.4))
    if s.keep_ratio:
        scales = [v for v in (w / ow if w else None, h / oh if h else None) if v]
        sc = min(min(scales), 1.0)  # never upscale when the ratio is locked
        nw, nh = max(1, round(ow * sc)), max(1, round(oh * sc))
    else:
        nw, nh = w or ow, h or oh
    if (nw, nh) == (ow, oh):
        return img
    return img.resize((nw, nh), Image.Resampling.LANCZOS)


def quantize_png(img: Image.Image, colors: int) -> Image.Image:
    if img.mode in ("RGBA",):
        return img.quantize(colors=colors, method=Image.Quantize.FASTOCTREE)
    if img.mode == "RGB":
        return img.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
    return img  # L / LA are already compact


def encode(img: Image.Image, fmt: str, quality: int, meta: dict) -> bytes:
    """Encode to memory. Metadata is only written if present in `meta`
    (Pillow drops EXIF by default, which is exactly the privacy behaviour)."""
    buf = io.BytesIO()
    if fmt == "JPEG":
        img.save(buf, "JPEG", quality=int(quality), optimize=True, **meta)
    elif fmt == "WEBP":
        img.save(buf, "WEBP", quality=int(quality), method=4,
                 **{k: v for k, v in meta.items() if k != "dpi"})
    else:  # PNG is lossless; quality < 96 means "reduce colours" (palette)
        work = img
        if quality < 96:
            work = quantize_png(img, int(max(16, min(256, quality * 2.56))))
        work.save(buf, "PNG", optimize=True, **meta)
    return buf.getvalue()


def fit_quality(img, fmt, cap, lo, hi, meta):
    """Highest quality in [lo, hi] with size <= cap.
    Returns (data|None, quality, size_at_lo)."""
    data = encode(img, fmt, lo, meta)
    lo_len = len(data)
    if lo_len > cap:
        return None, lo, lo_len
    top = encode(img, fmt, hi, meta)
    if len(top) <= cap:
        return top, hi, lo_len
    best, best_q = data, lo
    l, h = lo + 1, hi - 1
    while l <= h:
        mid = (l + h) // 2
        d = encode(img, fmt, mid, meta)
        if len(d) <= cap:
            best, best_q, l = d, mid, mid + 1
        else:
            h = mid - 1
    return best, best_q, lo_len


def compress_to_target(img, fmt, cap, meta):
    """Smart size mode: search the best quality; if even the lowest acceptable
    quality is too big, shrink the dimensions and search again."""
    lo, hi = 40, (100 if fmt == "PNG" else 95)
    work, scale = img, 1.0
    for _ in range(16):
        data, q, lo_len = fit_quality(work, fmt, cap, lo, hi, meta)
        if data is not None:
            return data, work, q
        factor = max(0.5, min(0.95, math.sqrt(cap / lo_len) * 0.97))
        scale *= factor
        nw, nh = round(img.width * scale), round(img.height * scale)
        if min(nw, nh) < 48:
            break
        work = img.resize((nw, nh), Image.Resampling.LANCZOS)
    return encode(work, fmt, lo, meta), work, lo  # best effort


def write_unique(path: str, data: bytes) -> str:
    """Atomic 'never overwrite' write: name.jpg, name_1.jpg, name_2.jpg ..."""
    base, ext = os.path.splitext(path)
    n = 0
    while True:
        cand = path if n == 0 else f"{base}_{n}{ext}"
        try:
            with open(cand, "xb") as f:
                f.write(data)
            return cand
        except FileExistsError:
            n += 1


def process_image(src: str, s: Settings) -> Result:
    orig_size = os.path.getsize(src)
    with Image.open(src) as im:
        src_fmt = {"MPO": "JPEG"}.get(im.format, im.format or "JPEG")
        im.load()  # first frame only (animations are flattened to frame 1)
        had_exif = len(im.getexif()) > 0
        icc = im.info.get("icc_profile")
        try:
            img = ImageOps.exif_transpose(im)  # bake rotation in before EXIF is dropped
        except Exception:
            img = im
        if img is im:
            img = im.copy()

    fmt = src_fmt if s.out_format == "same" else s.out_format
    if fmt not in EXT_FOR:
        fmt = "JPEG"
    if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
        icc = None  # e.g. CMYK profile would be wrong after conversion
    meta: dict = {}
    if icc:
        meta["icc_profile"] = icc
    if not s.strip_exif:
        ex = img.getexif()
        if len(ex):
            meta["exif"] = ex.tobytes()
    if s.dpi and fmt in ("JPEG", "PNG"):
        meta["dpi"] = (s.dpi, s.dpi)

    note = ""
    data: bytes | None = None
    if s.mode == "target":
        img = prepare_for_format(img, fmt)
        target = int(s.target_kb * 1000)  # 1 KB = 1000 B -> safe for both KB/KiB portals
        if orig_size <= target and fmt == src_fmt:
            # Already small enough: never make it bigger, only strip metadata if needed.
            if not (s.strip_exif and had_exif):
                data, note = _read(src), "unchanged"
            else:
                hit, _, _ = fit_quality(img, fmt, orig_size, 40, 100 if fmt == "PNG" else 95, meta)
                data = hit if hit is not None else _read(src)
                note = "" if hit is not None else "unchanged"
        if data is None:
            data, img, _ = compress_to_target(img, fmt, target, meta)
    else:
        img = prepare_for_format(apply_resize(img, s), fmt)
        data = encode(img, fmt, s.quality, meta)

    src_dir = os.path.dirname(os.path.abspath(src))
    if s.out_dir:
        out_dir = s.out_dir
    elif os.path.basename(src_dir) == OUT_NAME:
        out_dir = src_dir
    else:
        out_dir = os.path.join(src_dir, OUT_NAME)
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(src))[0]
    dst = write_unique(os.path.join(out_dir, stem + EXT_FOR[fmt]), data)
    return Result(src=src, dst=dst, orig_size=orig_size, new_size=len(data),
                  dims=img.size, note=note)


def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


# ============================================================================
# 4) CUSTOM WIDGETS
# ============================================================================
def rounded_points(x0, y0, x1, y1, r):
    return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
            x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]


class GradientCanvas(tk.Canvas):
    """A canvas whose background is a PIL-rendered gradient (re-rendered on resize).
    Subclasses draw their content (tag 'fg') inside on_redraw()."""

    def __init__(self, master, stops, vertical=False, radius=0, base_bg=WHITE, **kw):
        kw.setdefault("highlightthickness", 0)
        kw.setdefault("bd", 0)
        super().__init__(master, bg=base_bg, **kw)
        self._stops, self._vertical, self._radius, self._base_bg = stops, vertical, radius, base_bg
        self._photo = None
        self._img_item = None
        self._size = None
        self.bind("<Configure>", lambda e: self._render(e.width, e.height))

    def _render(self, w=None, h=None, force=False):
        w = w or self.winfo_width()
        h = h or self.winfo_height()
        if w < 4 or h < 4 or (not force and self._size == (w, h)):
            return
        self._size = (w, h)
        img = make_gradient(w, h, self._stops, self._vertical, self._radius, self._base_bg)
        self._photo = ImageTk.PhotoImage(img)
        if self._img_item is None:
            self._img_item = self.create_image(0, 0, image=self._photo, anchor="nw", tags="bg")
        else:
            self.itemconfigure(self._img_item, image=self._photo)
        self.tag_lower("bg")
        self.on_redraw(w, h)

    def set_stops(self, stops):
        self._stops = stops
        self._render(force=True)

    def redraw_fg(self):
        if self._size:
            self.on_redraw(*self._size)

    def on_redraw(self, w, h):  # pragma: no cover - overridden
        pass

    def round_rect(self, x0, y0, x1, y1, r, **kw):
        return self.create_polygon(rounded_points(x0, y0, x1, y1, r), smooth=True, **kw)


class Header(GradientCanvas):
    def __init__(self, master):
        super().__init__(master, [(0, ROYAL), (0.55, "#14307A"), (1, NAVY)], height=px(88))
        self.title_text, self.sub_text = "", ""

    def set_text(self, title, sub):
        self.title_text, self.sub_text = title, sub
        self.redraw_fg()

    def on_redraw(self, w, h):
        self.delete("fg")
        self.create_text(w - px(32), px(34), text=ar(self.title_text), anchor="e",
                         fill="white", font=cfont(24, True), tags="fg")
        self.create_text(w - px(32), px(63), text=ar(self.sub_text), anchor="e",
                         fill="#BFD0F7", font=cfont(13), tags="fg")


class Sidebar(GradientCanvas):
    """Right-hand navigation (RTL layout) drawn on a navy -> royal gradient."""

    def __init__(self, master, items, on_select):
        super().__init__(master, [(0, NAVY), (0.55, "#14307A"), (1, ROYAL)], vertical=True,
                         width=px(250), height=px(640))
        self.items, self.on_select = items, on_select
        self.active, self.hover = items[0][0], None
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", self._leave)
        self.bind("<Button-1>", self._click)

    def set_active(self, key):
        self.active = key
        self.redraw_fg()

    def _geom(self, i):
        top = px(150) + i * px(62)
        return top, top + px(50)

    def _index_at(self, y):
        for i in range(len(self.items)):
            y0, y1 = self._geom(i)
            if y0 <= y <= y1:
                return i
        return None

    def _motion(self, e):
        i = self._index_at(e.y)
        key = self.items[i][0] if i is not None else None
        self.configure(cursor="hand2" if key else "")
        if key != self.hover:
            self.hover = key
            self.redraw_fg()

    def _leave(self, _e):
        if self.hover is not None:
            self.hover = None
            self.redraw_fg()

    def _click(self, e):
        i = self._index_at(e.y)
        if i is not None:
            self.on_select(self.items[i][0])

    def on_redraw(self, w, h):
        self.delete("fg")
        stops = [(p, hex_to_rgb(c) if isinstance(c, str) else c) for p, c in self._stops]
        self.create_text(w - px(26), px(52), text=ar("ضغط الصور"), anchor="e", fill="white",
                         font=cfont(26, True), tags="fg")
        self.create_text(w - px(26), px(84), text=ar("سريع • خفيف • بدون إنترنت"), anchor="e",
                         fill="#9FB3E8", font=cfont(13), tags="fg")
        self.create_line(w - px(26), px(108), w - px(86), px(108), fill="#7C93D6", width=px(3), tags="fg")
        for i, (key, icon, title) in enumerate(self.items):
            y0, y1 = self._geom(i)
            x0, x1 = px(16), w - px(16)
            active, hover = key == self.active, key == self.hover
            if active:
                self.round_rect(x0, y0, x1, y1, px(12), fill=ICE, outline="", tags="fg")
                fg, icon_fg = NAVY, ROYAL
            elif hover:
                base = color_at(stops, ((y0 + y1) / 2) / max(1, h))
                self.round_rect(x0, y0, x1, y1, px(12), fill=blend(base, (255, 255, 255), .14),
                                outline="", tags="fg")
                fg = icon_fg = "white"
            else:
                fg = icon_fg = "#DCE6FF"
            ym = (y0 + y1) / 2
            self.create_text(x1 - px(18), ym, text=icon, anchor="e", fill=icon_fg, font=cfont(18, True), tags="fg")
            self.create_text(x1 - px(54), ym, text=ar(title), anchor="e", fill=fg,
                             font=cfont(15, active), tags="fg")
        self.create_text(w - px(26), h - px(58), text=ar(f"الإصدار {APP_VERSION}"), anchor="e",
                         fill="#9FB3E8", font=cfont(12), tags="fg")
        self.create_text(w - px(26), h - px(34), text="جميع المعالجة تتم على جهازك", anchor="e",
                         fill="#9FB3E8", font=cfont(12), tags="fg")


class GradientButton(GradientCanvas):
    NORMAL = [(0, ROYAL), (1, NAVY)]
    HOVER = [(0, "#2A4FB5"), (1, "#14306B")]
    OFF = [(0, "#A9B5CF"), (1, "#97A4C2")]

    def __init__(self, master, text, command, width=190, height=46, base_bg=ICE):
        super().__init__(master, self.NORMAL, radius=px(12), base_bg=base_bg,
                         width=px(width), height=px(height), cursor="hand2")
        self._text, self._command, self._enabled = text, command, True
        self.bind("<Enter>", lambda e: self._enabled and self.set_stops(self.HOVER))
        self.bind("<Leave>", lambda e: self._enabled and self.set_stops(self.NORMAL))
        self.bind("<ButtonRelease-1>", self._release)

    def _release(self, e):
        if self._enabled and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self._command()

    def set_enabled(self, on: bool):
        self._enabled = on
        self.configure(cursor="hand2" if on else "arrow")
        self.set_stops(self.NORMAL if on else self.OFF)

    def on_redraw(self, w, h):
        self.delete("fg")
        self.create_text(w / 2, h / 2, text=ar(self._text), fill="white", font=cfont(16, True), tags="fg")


class DropZone(tk.Canvas):
    """Large dashed-border drop target (click = browse)."""

    def __init__(self, master, on_click):
        super().__init__(master, bg=ICE, highlightthickness=0, bd=0, height=px(104), cursor="hand2")
        self.count, self.hover, self.drag = 0, False, False
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Button-1>", lambda e: on_click())
        self.bind("<Enter>", lambda e: self._set("hover", True))
        self.bind("<Leave>", lambda e: self._set("hover", False))

    def _set(self, name, value):
        setattr(self, name, value)
        self.redraw()

    def set_drag(self, on: bool):
        self._set("drag", on)

    def set_count(self, n: int):
        self.count = n
        self.redraw()

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 40:
            return
        hot = self.hover or self.drag
        m = px(3)
        self.create_polygon(rounded_points(m, m, w - m, h - m, px(14)), smooth=True,
                            fill="#EAF0FF" if hot else WHITE, outline=ROYAL if hot else "#8FA2D4",
                            width=2, dash=(7, 5))
        cx, cy, r, a = w - px(64), h / 2, px(24), px(11)
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#DDE6FB", outline="")
        k = a * 0.42
        self.create_polygon(cx, cy - a, cx + a, cy, cx + k, cy, cx + k, cy + a,
                            cx - k, cy + a, cx - k, cy, cx - a, cy, fill=ROYAL, outline="")
        x = w - px(116)
        self.create_text(x, h / 2 - px(22), text="اسحب الصور وأفلتها هنا", anchor="e", fill=NAVY, font=cfont(18, True))
        self.create_text(x, h / 2 + px(3), text="أو اضغط هنا لاختيار الصور من جهازك", anchor="e", fill=TEXT, font=cfont(13))
        self.create_text(x, h / 2 + px(26), text="JPG  •  PNG  •  WEBP", anchor="e", fill=MUTED, font=cfont(12))
        if self.count:
            self.create_text(px(80), h / 2 - px(8), text=str(self.count), fill=ROYAL, font=cfont(30, True))
            self.create_text(px(80), h / 2 + px(24), text="صورة جاهزة", fill=MUTED, font=cfont(12))


def make_card(parent, accent=True):
    card = ctk.CTkFrame(parent, fg_color=WHITE, corner_radius=12, border_width=1, border_color=BORDER)
    if accent:  # thin navy -> royal -> ice gradient accent line
        GradientCanvas(card, [(0, "#C9D6F5"), (0.5, ROYAL), (1, NAVY)], radius=px(2),
                       base_bg=WHITE, height=px(4)).pack(fill="x", padx=18, pady=(10, 0))
    return card


# ----- results table layout (listed right -> left, as the UI is RTL) -------
COLS = [  # (title, weight, min width, anchor)
    ("الملف", 1, 190, "e"), ("الحجم الأصلي", 0, 96, "center"), ("", 0, 26, "center"),
    ("الحجم الجديد", 0, 96, "center"), ("التوفير", 0, 74, "center"),
    ("الأبعاد", 0, 104, "center"), ("الحالة", 0, 112, "center"),
]
CELL_KEYS = ["name", "orig", "arrow", "new", "saved", "dims", "status"]


def grid_cols(frame):
    n = len(COLS)
    for i, (_, weight, minw, _) in enumerate(COLS):
        frame.grid_columnconfigure(n - 1 - i, weight=weight, minsize=px(minw))


def make_cells(parent, texts, bg, fg, bold=False):
    cells = []
    for i, (text, col) in enumerate(zip(texts, COLS)):
        anchor = col[3]
        lbl = tk.Label(parent, text=ar(text), bg=bg, fg=fg, font=cfont(13, bold), anchor=anchor,
                       justify="right" if anchor == "e" else "center", padx=6, pady=6)
        lbl.grid(row=0, column=len(COLS) - 1 - i, sticky="ew")
        cells.append(lbl)
    return cells


# ============================================================================
# 5) THE APP
# ============================================================================
MODE_LABELS = {"smart": "الضغط الذكي حسب الحجم", "manual": "التحكم اليدوي", "preset": "أوضاع جاهزة"}
FORMAT_CHOICES = {"نفس الصيغة الأصلية": "same", "JPEG": "JPEG", "WEBP": "WEBP", "PNG": "PNG"}

PRESETS = {  # shown as a 3 x 2 grid (first = right-most)
    "gov": dict(title="منصات حكومية < 1MB", mode="target", target_kb=1000, out_format="JPEG",
                desc="ضغط ذكي إلى أقل من 1 MB وبصيغة JPEG (مناسب لأغلب المنصات الحكومية)."),
    "uni": dict(title="جامعات وتقديم < 500KB", mode="target", target_kb=500, out_format="JPEG",
                desc="ضغط ذكي إلى أقل من 500 KB وبصيغة JPEG (مناسب لبوابات القبول والتسجيل)."),
    "mail": dict(title="مرفق بريد < 200KB", mode="target", target_kb=200, out_format="JPEG",
                 desc="ضغط ذكي إلى أقل من 200 KB لإرفاقها بالبريد أو النماذج الإلكترونية."),
    "photo": dict(title="صورة شخصية 4×6", mode="manual", quality=92, width=472, height=709, crop=True,
                  out_format="JPEG", dpi=300,
                  desc="قص وتحجيم إلى 4×6 سم بدقة 300 DPI (472×709 بكسل) وجودة 92%."),
    "share": dict(title="مشاركة سريعة", mode="manual", quality=70, width=1280, height=1280,
                  keep_ratio=True, out_format="JPEG",
                  desc="أطول ضلع 1280 بكسل وجودة 70% لمشاركتها بسرعة عبر واتساب وغيره."),
    "web": dict(title="للويب بصيغة WEBP", mode="manual", quality=82, width=1920, height=1920,
                keep_ratio=True, out_format="WEBP",
                desc="أطول ضلع 1920 بكسل بصيغة WEBP وجودة 82% (أصغر حجمًا بنفس الوضوح)."),
}

PAGE_INFO = {
    "compress": ("الصفحة الرئيسية — ضغط الصور", "اضغط صورك وغيّر أبعادها في ثوانٍ، دون إنترنت ودون رفع أي ملف"),
    "help": ("تعليمات الاستخدام", "دليل سريع وأسئلة شائعة"),
    "about": ("عن المطور", "تعرّف على صانع التطبيق وتواصل معه"),
}

GUIDE = [
    ("1", "كيف تضيف الصور؟", [
        "اسحب صورة أو عدة صور من جهازك وأفلتها داخل المربع المنقّط في الصفحة الرئيسية.",
        "أو اضغط على المربع نفسه واختر الصور التي تريدها من نافذة الاختيار.",
        "يمكنك أيضًا سحب مجلد كامل وسيضيف البرنامج الصور الموجودة بداخله.",
        "الصيغ المدعومة: JPG وPNG وWEBP.",
    ]),
    ("2", "الفرق بين الضغط حسب الحجم والضغط اليدوي", [
        "الضغط الذكي حسب الحجم: اكتب الحجم الأقصى بالكيلوبايت (مثل 500 أو 1000) وسيجرّب البرنامج مستويات الجودة والأبعاد تلقائيًا حتى يصل إلى أعلى جودة ممكنة تحت هذا الحجم. هو الأنسب للمنصات الحكومية والجامعية التي تحدد حدًّا أقصى لحجم الملف.",
        "التحكم اليدوي: أنت تحدد الجودة (من 10% إلى 100%) والأبعاد (العرض والارتفاع). فعّل «الحفاظ على أبعاد الصورة» حتى لا تتشوه الصورة عند تغيير المقاس.",
        "الأوضاع الجاهزة: ضغطة واحدة تطبّق إعدادات مناسبة لحالات شائعة مثل المنصات الحكومية والصور الشخصية والمشاركة السريعة.",
        "النتيجة تُحفظ دائمًا في مجلد Compressed_Images بجانب الصور الأصلية، ولا يتم تعديل الأصل أبدًا.",
    ]),
    ("3", "نصائح لأقل حجم مع أعلى وضوح", [
        "للصور الفوتوغرافية اختر JPEG أو WEBP؛ فهما أصغر بكثير من PNG بوضوح مماثل تقريبًا.",
        "إذا طلبت المنصة صيغة JPG فاختر JPEG من قائمة صيغة الحفظ؛ وستُملأ أي خلفية شفافة باللون الأبيض تلقائيًا.",
        "تصغير الأبعاد (مثلًا 1920 بكسل للعرض) يوفّر حجمًا أكبر من خفض الجودة، ولن تلاحظ فرقًا على الشاشة.",
        "الجودة بين 70% و85% هي النقطة الذهبية: وضوح ممتاز وحجم أصغر بكثير.",
        "أبقِ خيار حذف بيانات الخصوصية مفعّلًا؛ فهو يزيل موقع التصوير وبيانات الكاميرا ويقلل الحجم قليلًا.",
        "للصور الشخصية في المنصات الرسمية استخدم الوضع الجاهز «صورة شخصية 4×6».",
    ]),
]

FAQ = [
    ("هل يحتاج البرنامج إلى اتصال بالإنترنت؟",
     "لا إطلاقًا. تتم كل المعالجة على جهازك ولا تُرفع أي صورة إلى أي خادم، لذلك تبقى صورك ووثائقك الشخصية آمنة."),
    ("ما الصيغ المدعومة؟",
     "يقبل البرنامج صور JPG وJPEG وPNG وWEBP، ويمكنك حفظ النتيجة بأي صيغة منها."),
    ("هل تتأثر الصور الأصلية؟",
     "لا. تُحفظ النسخ المضغوطة في مجلد Compressed_Images ولا يُكتب فوق أي ملف موجود."),
    ("ما المقصود ببيانات الخصوصية؟",
     "هي بيانات EXIF المخفية داخل الصورة مثل موقع التصوير ونوع الجهاز وتاريخ الالتقاط. حذفها يحمي خصوصيتك قبل رفع الصور أو مشاركتها."),
    ("لماذا لا يطابق الناتج الحجم المطلوب تمامًا؟",
     "يبحث البرنامج عن أعلى جودة ممكنة تحت الحجم المطلوب، فيكون الناتج أقل منه أو قريبًا منه. وإذا كان الحجم صغيرًا جدًا فسيصغّر الأبعاد تلقائيًا."),
    ("ماذا يحدث لشفافية صور PNG؟",
     "عند الحفظ بصيغة JPEG تُستبدل الشفافية بخلفية بيضاء. وللإبقاء على الشفافية احفظ بصيغة PNG أو WEBP."),
    ("هل أستطيع معالجة عشرات الصور مرة واحدة؟",
     "نعم. تتم المعالجة في الخلفية دون تجمّد النافذة، مع شريط تقدّم، ويمكنك إيقافها في أي وقت."),
]


class App(ctk.CTk, TkinterDnD.DnDWrapper):
    def __init__(self):
        super().__init__()
        global FONT_FAMILY, UI_SCALE
        self.dnd_ok = True
        try:
            self.TkdndVersion = TkinterDnD._require(self)
        except Exception:
            self.dnd_ok = False  # drag & drop unavailable -> browse button still works
        FONT_FAMILY = pick_font(self)
        UI_SCALE = max(1.0, self.winfo_fpixels("1i") / 96.0)
        try:
            ctk.ThemeManager.theme["CTkFont"]["family"] = FONT_FAMILY
        except Exception:
            pass

        self.title("ضغط الصور السريع  |  Quick Image Compressor")
        sw, sh = self.winfo_screenwidth() / UI_SCALE, self.winfo_screenheight() / UI_SCALE
        w, h = int(min(1180, sw * 0.92)), int(min(830, sh * 0.90))
        self.geometry(f"{w}x{h}+{int((sw - w) / 2)}+{max(0, int((sh - h) / 2) - 20)}")
        self.minsize(min(1020, w), min(730, h))
        self.configure(fg_color=ICE)

        # state
        self.rows: dict[str, dict] = {}
        self.out_dir: str | None = None
        self.last_out_dir: str | None = None
        self.mode_key = "smart"
        self.preset_key: str | None = None
        self.running = False
        self.batch_done = False
        self.cancel = threading.Event()
        self.q: queue.Queue = queue.Queue()
        self.totals = dict(ok=0, fail=0, orig=0, new=0)
        self.errors: list[str] = []

        self._build_layout()
        self._set_mode("smart")
        self.show_page("compress")
        self._update_out_label()

        if self.dnd_ok:
            for widget in (self, self.dropzone):
                try:
                    widget.drop_target_register(DND_FILES)
                    widget.dnd_bind("<<Drop>>", self._on_drop)
                    widget.dnd_bind("<<DropEnter>>", self._on_drag_enter)
                    widget.dnd_bind("<<DropLeave>>", self._on_drag_leave)
                except Exception:
                    pass
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ layout
    def _build_layout(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=0)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = Sidebar(self, [("compress", "✂", "ضغط الصور"), ("help", "☰", "تعليمات الاستخدام"),
                                      ("about", "☺", "عن المطور")], self.show_page)
        self.sidebar.grid(row=0, column=1, sticky="ns")  # right side = RTL

        right = ctk.CTkFrame(self, fg_color=ICE, corner_radius=0)
        right.grid(row=0, column=0, sticky="nsew")
        self.header = Header(right)
        self.header.pack(fill="x")
        area = ctk.CTkFrame(right, fg_color=ICE, corner_radius=0)
        area.pack(fill="both", expand=True)

        self.pages = {
            "compress": ctk.CTkFrame(area, fg_color=ICE, corner_radius=0),
            "help": ctk.CTkScrollableFrame(area, fg_color=ICE, corner_radius=0),
            "about": ctk.CTkScrollableFrame(area, fg_color=ICE, corner_radius=0),
        }
        self._build_compress_page(self.pages["compress"])
        self._build_help_page(self.pages["help"])
        self._build_about_page(self.pages["about"])

    def show_page(self, key):
        for k, page in self.pages.items():
            if k == key:
                page.place(relx=0, rely=0, relwidth=1, relheight=1)
            else:
                page.place_forget()
        self.header.set_text(*PAGE_INFO[key])
        self.sidebar.set_active(key)

    # ------------------------------------------------------------ main page
    def _build_compress_page(self, page):
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(3, weight=1)

        self.dropzone = DropZone(page, self.browse_files)
        self.dropzone.grid(row=0, column=0, sticky="ew", padx=22, pady=(16, 8))

        self._build_settings_card(page)
        self._build_action_bar(page)
        self._build_results(page)

    def _build_settings_card(self, page):
        card = make_card(page)
        card.grid(row=1, column=0, sticky="ew", padx=22, pady=6)
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=18, pady=(8, 12))

        # RTL: segmented buttons are laid out left->right, so reverse the list
        self.seg = ctk.CTkSegmentedButton(
            inner, values=[MODE_LABELS[k] for k in ("preset", "manual", "smart")],
            command=self._on_mode_label, font=F(14, True), height=38, dynamic_resizing=False,
            fg_color="#DCE5F7", selected_color=WHITE, selected_hover_color=WHITE,
            unselected_color="#DCE5F7", unselected_hover_color="#CBD8F2", text_color=NAVY)
        self.seg.pack(fill="x")

        box = ctk.CTkFrame(inner, fg_color="transparent", height=108)
        box.pack(fill="x", pady=(10, 0))
        box.pack_propagate(False)
        self.mode_frames = {k: ctk.CTkFrame(box, fg_color="transparent") for k in MODE_LABELS}
        self._build_smart_mode(self.mode_frames["smart"])
        self._build_manual_mode(self.mode_frames["manual"])
        self._build_preset_mode(self.mode_frames["preset"])

        ctk.CTkFrame(inner, height=1, fg_color=BORDER).pack(fill="x", pady=8)

        row1 = ctk.CTkFrame(inner, fg_color="transparent")
        row1.pack(fill="x")
        self.strip_var = tk.BooleanVar(value=True)
        ctk.CTkSwitch(row1, text=ar("حذف بيانات الخصوصية والموقع (EXIF)"), variable=self.strip_var,
                      onvalue=True, offvalue=False, font=F(14, True), text_color=TEXT,
                      progress_color=ROYAL, button_color=NAVY, button_hover_color=NAVY_2).pack(side="right")
        self.fmt_var = tk.StringVar(value="نفس الصيغة الأصلية")
        ctk.CTkOptionMenu(row1, values=list(FORMAT_CHOICES), variable=self.fmt_var, width=170, height=32,
                          font=F(13), dropdown_font=F(13), fg_color=SOFT_BLUE, text_color=NAVY,
                          button_color=ROYAL, button_hover_color=ROYAL_HOVER, dropdown_text_color=TEXT,
                          dropdown_fg_color=WHITE, dropdown_hover_color=SOFT_BLUE).pack(side="left")
        ctk.CTkLabel(row1, text="صيغة الحفظ:", font=F(14, True), text_color=TEXT).pack(side="left", padx=8)

        row2 = ctk.CTkFrame(inner, fg_color="transparent")
        row2.pack(fill="x", pady=(8, 0))
        for text, cmd in (("تلقائي", self.reset_out_dir), ("تغيير", self.choose_out_dir)):
            ctk.CTkButton(row2, text=text, width=70, height=30, font=F(13, True), fg_color=SOFT_BLUE,
                          text_color=ROYAL, hover_color=SOFT_BLUE_HOVER, command=cmd).pack(side="left", padx=(0, 6))
        ctk.CTkLabel(row2, text="مجلد الحفظ:", font=F(14, True), text_color=TEXT).pack(side="right")
        self.out_label = ctk.CTkLabel(row2, text="", font=F(13), text_color=MUTED, anchor="e")
        self.out_label.pack(side="right", fill="x", expand=True, padx=8)

    def _build_smart_mode(self, f):
        r = ctk.CTkFrame(f, fg_color="transparent")
        r.pack(fill="x", pady=(6, 0))
        ctk.CTkLabel(r, text="الحجم الأقصى لكل صورة:", font=F(14, True), text_color=TEXT).pack(side="right")
        self.target_var = tk.StringVar(value="500")
        ctk.CTkEntry(r, width=96, height=36, justify="center", textvariable=self.target_var, font=F(15, True),
                     fg_color=WHITE, border_color=BORDER, text_color=TEXT).pack(side="right", padx=8)
        ctk.CTkLabel(r, text="KB", font=F(14, True), text_color=MUTED).pack(side="right")
        for label, kb in (("200 KB", 200), ("500 KB", 500), ("1 MB", 1000), ("2 MB", 2000)):
            ctk.CTkButton(r, text=label, width=68, height=30, font=F(13, True), fg_color=SOFT_BLUE,
                          text_color=ROYAL, hover_color=SOFT_BLUE_HOVER,
                          command=lambda v=kb: self.target_var.set(str(v))).pack(side="right", padx=(8, 0))
        ctk.CTkLabel(f, text="سيجرّب البرنامج الجودة والأبعاد تلقائيًا حتى يصبح حجم كل صورة أقل من الرقم المُدخل "
                             "(مناسب للمنصات الحكومية والجامعية).",
                     font=F(12), text_color=MUTED, anchor="e", justify="right", wraplength=640).pack(fill="x", pady=(12, 0))

    def _build_manual_mode(self, f):
        r1 = ctk.CTkFrame(f, fg_color="transparent")
        r1.pack(fill="x", pady=(4, 0))
        ctk.CTkLabel(r1, text="الجودة:", font=F(14, True), text_color=TEXT).pack(side="right")
        self.quality_var = tk.DoubleVar(value=80)
        self.q_label = ctk.CTkLabel(r1, text="80%", width=50, font=F(14, True), text_color=ROYAL)
        self.q_label.pack(side="left", padx=(0, 10))
        ctk.CTkSlider(r1, from_=10, to=100, number_of_steps=90, variable=self.quality_var,
                      command=lambda v: self.q_label.configure(text=f"{int(v)}%"), progress_color=ROYAL,
                      button_color=NAVY, button_hover_color=NAVY_2).pack(side="right", fill="x", expand=True, padx=12)

        r2 = ctk.CTkFrame(f, fg_color="transparent")
        r2.pack(fill="x", pady=(8, 0))
        self.w_var, self.h_var = tk.StringVar(), tk.StringVar()
        self.keep_ratio_var = tk.BooleanVar(value=True)
        ctk.CTkLabel(r2, text="العرض:", font=F(14, True), text_color=TEXT).pack(side="right")
        ctk.CTkEntry(r2, width=84, height=34, justify="center", textvariable=self.w_var, placeholder_text="px",
                     fg_color=WHITE, border_color=BORDER, text_color=TEXT).pack(side="right", padx=6)
        ctk.CTkLabel(r2, text="الارتفاع:", font=F(14, True), text_color=TEXT).pack(side="right", padx=(14, 0))
        ctk.CTkEntry(r2, width=84, height=34, justify="center", textvariable=self.h_var, placeholder_text="px",
                     fg_color=WHITE, border_color=BORDER, text_color=TEXT).pack(side="right", padx=6)
        ctk.CTkCheckBox(r2, text="الحفاظ على أبعاد الصورة", variable=self.keep_ratio_var, onvalue=True,
                        offvalue=False, font=F(14), text_color=TEXT, fg_color=ROYAL, hover_color=ROYAL_HOVER,
                        border_color=ROYAL).pack(side="right", padx=18)
        ctk.CTkLabel(f, text=ar("اترك العرض والارتفاع فارغين للإبقاء على الأبعاد الأصلية. في PNG تعني الجودة 100% ضغطًا بلا فقدان."),
                     font=F(12), text_color=MUTED, anchor="e", justify="right", wraplength=640).pack(fill="x", pady=(8, 0))

    def _build_preset_mode(self, f):
        grid = ctk.CTkFrame(f, fg_color="transparent")
        grid.pack(fill="x", pady=(2, 0))
        for c in range(3):
            grid.grid_columnconfigure(c, weight=1, uniform="p")
        self.preset_buttons = {}
        for i, (key, p) in enumerate(PRESETS.items()):
            b = ctk.CTkButton(grid, text=ar(p["title"]), height=36, font=F(14, True), fg_color=SOFT_BLUE,
                              text_color=NAVY, hover_color=SOFT_BLUE_HOVER, corner_radius=10,
                              command=lambda k=key: self._select_preset(k))
            b.grid(row=i // 3, column=2 - i % 3, padx=4, pady=3, sticky="ew")  # first preset on the right
            self.preset_buttons[key] = b
        self.preset_desc = ctk.CTkLabel(f, text="اختر وضعًا جاهزًا بضغطة واحدة ثم اضغط «ابدأ الضغط».", font=F(13),
                                        text_color=MUTED, anchor="e", justify="right", wraplength=640)
        self.preset_desc.pack(fill="x", pady=(6, 0))

    def _build_action_bar(self, page):
        bar = ctk.CTkFrame(page, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", padx=22, pady=(6, 4))
        self.start_btn = GradientButton(bar, "ابدأ الضغط", self.start, width=190, height=46)
        self.start_btn.pack(side="right")
        self.prog_box = ctk.CTkFrame(bar, fg_color="transparent")
        self.prog_box.pack(side="right", fill="x", expand=True, padx=16)
        self.status_lbl = ctk.CTkLabel(self.prog_box, text="أضف صورًا للبدء", anchor="e", font=F(13), text_color=MUTED)
        self.status_lbl.pack(fill="x")
        self.progress = ctk.CTkProgressBar(self.prog_box, height=10, progress_color=ROYAL, fg_color="#DCE5F7")
        self.progress.pack(fill="x", pady=(4, 0))
        self.progress.set(0)
        self.stop_btn = ctk.CTkButton(bar, text="إيقاف", width=84, height=46, font=F(14, True), fg_color="#FDECEC",
                                      text_color=RED, hover_color="#FBD5D5", corner_radius=12, command=self.stop)

    def _build_results(self, page):
        card = make_card(page, accent=False)
        card.grid(row=3, column=0, sticky="nsew", padx=22, pady=(6, 16))
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(head, text="النتائج", font=F(16, True), text_color=NAVY).pack(side="right")
        ctk.CTkButton(head, text="فتح مجلد الحفظ", width=130, height=32, font=F(13, True), fg_color=ROYAL,
                      hover_color=ROYAL_HOVER, command=self.open_output_folder).pack(side="left")
        ctk.CTkButton(head, text="مسح القائمة", width=100, height=32, font=F(13, True), fg_color=SOFT_BLUE,
                      text_color=ROYAL, hover_color=SOFT_BLUE_HOVER, command=self.clear_files).pack(side="left", padx=6)
        self.summary_lbl = ctk.CTkLabel(head, text="", font=F(13, True), text_color=GREEN, anchor="e")
        self.summary_lbl.pack(side="right", fill="x", expand=True, padx=12)

        colhead = tk.Frame(card, bg="#EAF0FB")
        colhead.pack(fill="x", padx=(14, 14 + 18))  # +18: room for the list's scrollbar
        grid_cols(colhead)
        make_cells(colhead, [c[0] for c in COLS], "#EAF0FB", NAVY, bold=True)

        self.list_frame = ctk.CTkScrollableFrame(card, fg_color="transparent", corner_radius=0)
        self.list_frame.pack(fill="both", expand=True, padx=(14, 8), pady=(2, 8))
        self.empty_lbl = ctk.CTkLabel(self.list_frame, text="لم تُضف أي صور بعد", font=F(14), text_color=MUTED)
        self.empty_lbl.pack(pady=24)

    # ------------------------------------------------------------ help page
    def _build_help_page(self, page):
        wrap_labels = []

        def text_label(parent, text, **kw):
            lbl = ctk.CTkLabel(parent, text=ar(text), anchor="e", justify="right", wraplength=700,
                               font=kw.pop("font", F(14)), text_color=kw.pop("color", TEXT))
            wrap_labels.append(lbl)
            return lbl

        def bullet(parent, text):
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x", pady=3)
            ctk.CTkLabel(row, text="●", width=18, font=F(10), text_color=ROYAL).pack(side="right", anchor="n", pady=(6, 0))
            text_label(row, text).pack(side="right", fill="x", expand=True)

        for num, title, items in GUIDE:
            card = make_card(page)
            card.pack(fill="x", padx=24, pady=(14, 0))
            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(fill="x", padx=20, pady=(10, 14))
            head = ctk.CTkFrame(inner, fg_color="transparent")
            head.pack(fill="x", pady=(0, 6))
            ctk.CTkLabel(head, text=num, width=34, height=34, corner_radius=17, fg_color=ROYAL, text_color="white",
                         font=F(16, True)).pack(side="right")
            ctk.CTkLabel(head, text=f"الخطوة {num}: {title}", font=F(17, True), text_color=NAVY, anchor="e").pack(side="right", padx=10)
            for it in items:
                bullet(inner, it)

        card = make_card(page)
        card.pack(fill="x", padx=24, pady=14)
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=20, pady=(10, 14))
        ctk.CTkLabel(inner, text="الأسئلة الشائعة", font=F(17, True), text_color=NAVY, anchor="e").pack(fill="x", pady=(0, 6))
        for q, a in FAQ:
            qa = ctk.CTkFrame(inner, fg_color=SOFT_BLUE, corner_radius=10)
            qa.pack(fill="x", pady=4)
            text_label(qa, q, font=F(14, True), color=NAVY).pack(fill="x", padx=14, pady=(8, 0))
            text_label(qa, a, color=TEXT).pack(fill="x", padx=14, pady=(2, 10))

        def rewrap(e):
            for lbl in wrap_labels:
                lbl.configure(wraplength=max(260, int((e.width - 170) / UI_SCALE)))
        page.bind("<Configure>", rewrap)

    # ----------------------------------------------------------- about page
    def _build_about_page(self, page):
        card = make_card(page)
        card.pack(fill="x", padx=24, pady=24)
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(padx=30, pady=26)

        self._img_avatar = ctk.CTkImage(light_image=make_avatar(220), size=(110, 110))
        ctk.CTkLabel(inner, text="", image=self._img_avatar).pack()
        ctk.CTkLabel(inner, text=ar(DEVELOPER_NAME), font=F(26, True), text_color=NAVY).pack(pady=(10, 2))
        ctk.CTkLabel(inner, text=ar(DEVELOPER_TITLE), font=F(15), text_color=MUTED, wraplength=520,
                     justify="center").pack()
        ctk.CTkLabel(inner, text=ar(f"الإصدار {APP_VERSION}"), fg_color=SOFT_BLUE, text_color=ROYAL,
                     corner_radius=14, height=28, width=130, font=F(13, True)).pack(pady=14)

        ctk.CTkFrame(inner, height=1, fg_color=BORDER).pack(fill="x", pady=(2, 16))
        ctk.CTkLabel(inner, text="تواصل معي", font=F(16, True), text_color=NAVY).pack(pady=(0, 10))

        self._img_x = ctk.CTkImage(light_image=make_icon("x", "#000000"), size=(24, 24))
        self._img_gh = ctk.CTkImage(light_image=make_icon("github", "#24292F"), size=(24, 24))
        row = ctk.CTkFrame(inner, fg_color="transparent")
        row.pack()
        # Both buttons open the links defined at the top of this file.
        ctk.CTkButton(row, text=ar("تابعني على منصة X"), image=self._img_x, compound="right", width=250, height=48,
                      corner_radius=12, fg_color="#000000", hover_color="#262626", font=F(15, True),
                      command=lambda: webbrowser.open(X_URL)).pack(side="right", padx=8, pady=4)
        ctk.CTkButton(row, text=ar("حسابي على GitHub"), image=self._img_gh, compound="right", width=250, height=48,
                      corner_radius=12, fg_color="#24292F", hover_color="#3A4048", font=F(15, True),
                      command=lambda: webbrowser.open(GITHUB_URL)).pack(side="right", padx=8, pady=4)
        ctk.CTkLabel(inner, text="يعمل التطبيق بالكامل دون إنترنت — صورك لا تغادر جهازك أبدًا.", font=F(13),
                     text_color=MUTED).pack(pady=(18, 0))

    # ------------------------------------------------------- input handling
    def _on_mode_label(self, label):
        self._set_mode({v: k for k, v in MODE_LABELS.items()}[label])

    def _set_mode(self, key):
        self.mode_key = key
        for f in self.mode_frames.values():
            f.pack_forget()
        self.mode_frames[key].pack(fill="both", expand=True)
        self.seg.set(MODE_LABELS[key])

    def _select_preset(self, key):
        self.preset_key = key
        for k, b in self.preset_buttons.items():
            on = k == key
            b.configure(fg_color=ROYAL if on else SOFT_BLUE, text_color="white" if on else NAVY,
                        hover_color=ROYAL_HOVER if on else SOFT_BLUE_HOVER)
        self.preset_desc.configure(text=ar(PRESETS[key]["desc"]), text_color=TEXT)

    def _on_drag_enter(self, event):
        self.dropzone.set_drag(True)
        return event.action

    def _on_drag_leave(self, event):
        self.dropzone.set_drag(False)
        return event.action

    def _on_drop(self, event):
        self.dropzone.set_drag(False)
        try:
            paths = self.tk.splitlist(event.data)  # handles {paths with spaces}
        except Exception:
            paths = [event.data]
        self.show_page("compress")
        self.add_files(paths)
        return event.action

    def browse_files(self):
        paths = filedialog.askopenfilenames(
            title="اختر الصور", filetypes=[("الصور", "*.jpg *.jpeg *.png *.webp"), ("كل الملفات", "*.*")])
        if paths:
            self.add_files(paths)

    def add_files(self, paths):
        if self.running:
            messagebox.showinfo("تنبيه", "انتظر حتى تنتهي المعالجة الجارية أو أوقفها أولًا.")
            return
        if self.batch_done:
            self.clear_files(silent=True)
        found = []
        for p in paths:
            p = os.path.normpath(str(p))
            if os.path.isdir(p):
                found += [os.path.join(p, n) for n in sorted(os.listdir(p)) if os.path.isfile(os.path.join(p, n))]
            elif os.path.isfile(p):
                found.append(p)
        added = skipped = 0
        for fp in found:
            if os.path.splitext(fp)[1].lower() not in SUPPORTED:
                skipped += 1
            elif fp not in self.rows:
                self._add_row(fp)
                added += 1
        if self.rows:
            self.empty_lbl.pack_forget()
        self.dropzone.set_count(len(self.rows))
        msg = f"{len(self.rows)} صورة جاهزة للمعالجة"
        if skipped:
            msg += f" • تم تجاهل {skipped} ملف غير مدعوم"
        self.status_lbl.configure(text=msg if self.rows else "لا توجد صور مدعومة في الملفات المختارة",
                                  text_color=MUTED)

    def _add_row(self, path):
        bg = WHITE if len(self.rows) % 2 == 0 else "#F4F7FD"
        frame = tk.Frame(self.list_frame, bg=bg)
        frame.pack(fill="x")
        grid_cols(frame)
        size = os.path.getsize(path)
        cells = make_cells(frame, [shorten(os.path.basename(path), 40), fmt_size(size), "←", "—", "—", "—",
                                   "جاهزة"], bg, TEXT)
        cells[2].configure(fg=MUTED)
        cells[6].configure(fg=MUTED)
        self.rows[path] = dict(frame=frame, cells=dict(zip(CELL_KEYS, cells)), size=size)

    def clear_files(self, silent=False):
        if self.running:
            return
        for r in self.rows.values():
            r["frame"].destroy()
        self.rows.clear()
        self.batch_done = False
        self.empty_lbl.pack(pady=24)
        self.dropzone.set_count(0)
        self.progress.set(0)
        self.summary_lbl.configure(text="")
        if not silent:
            self.status_lbl.configure(text="أضف صورًا للبدء", text_color=MUTED)

    def choose_out_dir(self):
        d = filedialog.askdirectory(title="اختر مجلد الحفظ")
        if d:
            self.out_dir = os.path.normpath(d)
            self._update_out_label()

    def reset_out_dir(self):
        self.out_dir = None
        self._update_out_label()

    def _update_out_label(self):
        if self.out_dir:
            self.out_label.configure(text=ar(shorten(self.out_dir, 60)), text_color=TEXT)
        else:
            self.out_label.configure(text=ar(f"تلقائي: مجلد {OUT_NAME} بجانب الصور الأصلية"), text_color=MUTED)

    def open_output_folder(self):
        folder = self.last_out_dir or self.out_dir
        if not folder and self.rows:
            folder = os.path.join(os.path.dirname(next(iter(self.rows))), OUT_NAME)
        if folder and os.path.isdir(folder):
            open_path(folder)
        else:
            messagebox.showinfo("فتح مجلد الحفظ", "لا يوجد مجلد حفظ بعد. ابدأ الضغط أولًا.")

    # --------------------------------------------------------- run settings
    def _collect_settings(self) -> Settings | None:
        base = dict(strip_exif=bool(self.strip_var.get()), out_dir=self.out_dir)
        try:
            if self.mode_key == "preset":
                if not self.preset_key:
                    raise ValueError("اختر وضعًا جاهزًا أولًا.")
                p = dict(PRESETS[self.preset_key])
                p.pop("title"), p.pop("desc")
                p["target_kb"] = p.get("target_kb", 500)
                return Settings(**p, **base)
            fmt = FORMAT_CHOICES[self.fmt_var.get()]
            if self.mode_key == "smart":
                kb = float(self.target_var.get().strip().replace(",", ".").replace("٫", "."))
                if not 20 <= kb <= 50000:
                    raise ValueError("اكتب حجمًا مستهدفًا بين 20 و50000 كيلوبايت.")
                return Settings(mode="target", target_kb=kb, out_format=fmt, **base)

            def dim(var, name):
                t = var.get().strip()
                if not t:
                    return None
                if not t.isdigit() or not 16 <= int(t) <= 20000:
                    raise ValueError(f"قيمة {name} غير صالحة (اكتب رقمًا بين 16 و20000 أو اتركه فارغًا).")
                return int(t)
            return Settings(mode="manual", quality=int(self.quality_var.get()), width=dim(self.w_var, "العرض"),
                            height=dim(self.h_var, "الارتفاع"), keep_ratio=bool(self.keep_ratio_var.get()),
                            out_format=fmt, **base)
        except ValueError as exc:
            msg = str(exc)
            if msg.startswith("could not convert"):
                msg = "اكتب الحجم المستهدف كرقم صحيح، مثل 500."
            messagebox.showwarning("تنبيه", msg)
            return None

    # ------------------------------------------------------- batch + thread
    def start(self):
        if self.running:
            return
        if not self.rows:
            messagebox.showinfo("تنبيه", "أضف صورة واحدة على الأقل أولًا (سحب وإفلات أو اضغط على المربع).")
            return
        s = self._collect_settings()
        if s is None:
            return
        self.running, self.batch_done = True, False
        self.cancel.clear()
        self.totals = dict(ok=0, fail=0, orig=0, new=0)
        self.errors = []
        for path in self.rows:
            for k in ("new", "saved", "dims"):
                self._set_cell(path, k, "—", TEXT)
            self._set_cell(path, "status", "في الانتظار", MUTED)
        self.progress.set(0)
        self.summary_lbl.configure(text="")
        self.status_lbl.configure(text="جارٍ البدء…", text_color=ROYAL)
        self.start_btn.set_enabled(False)
        self.stop_btn.pack(side="left", padx=(8, 0), before=self.prog_box)
        threading.Thread(target=self._run_batch, args=(list(self.rows), s), daemon=True).start()
        self.after(80, self._poll)

    def stop(self):
        self.cancel.set()
        self.status_lbl.configure(text="جارٍ الإيقاف…", text_color=ORANGE)

    def _run_batch(self, files, s):
        """Runs off the GUI thread. Talks to the UI only through self.q."""
        total, done = len(files), 0

        def task(path):
            if self.cancel.is_set():
                return None
            self.q.put(("start", path))
            try:
                return process_image(path, s)
            except Exception as exc:
                return Result(src=path, ok=False, error=f"{type(exc).__name__}: {exc}")

        workers = max(1, min(3, (os.cpu_count() or 2) // 2))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for fut in as_completed([ex.submit(task, p) for p in files]):
                res = fut.result()
                if res is None:
                    continue
                done += 1
                self.q.put(("result", res))
                self.q.put(("progress", done, total))
        self.q.put(("finished", self.cancel.is_set()))

    def _poll(self):
        try:
            while True:
                self._handle(self.q.get_nowait())
        except queue.Empty:
            pass
        if self.running:
            self.after(80, self._poll)

    def _handle(self, msg):
        kind = msg[0]
        if kind == "start":
            self._set_cell(msg[1], "status", "جارٍ المعالجة…", ROYAL)
        elif kind == "result":
            self._apply_result(msg[1])
        elif kind == "progress":
            self.progress.set(msg[1] / msg[2])
            self.status_lbl.configure(text=f"تمت معالجة {msg[1]} من {msg[2]}", text_color=ROYAL)
        elif kind == "finished":
            self._finish(msg[1])

    def _set_cell(self, path, key, text, color=None):
        row = self.rows.get(path)
        if row:
            cfg = dict(text=ar(text))
            if color:
                cfg["fg"] = color
            row["cells"][key].configure(**cfg)

    def _apply_result(self, r: Result):
        if not r.ok:
            self.totals["fail"] += 1
            self.errors.append(f"{os.path.basename(r.src)}: {r.error}")
            self._set_cell(r.src, "status", "✖ فشل", RED)
            return
        self.totals["ok"] += 1
        self.totals["orig"] += r.orig_size
        self.totals["new"] += r.new_size
        self.last_out_dir = os.path.dirname(r.dst)
        saved = 1 - r.new_size / max(1, r.orig_size)
        pct = f"-{saved * 100:.0f}%" if saved >= 0 else f"+{-saved * 100:.0f}%"
        self._set_cell(r.src, "new", fmt_size(r.new_size), TEXT)
        self._set_cell(r.src, "saved", pct, GREEN if saved > 0 else ORANGE)
        self._set_cell(r.src, "dims", f"{r.dims[0]}×{r.dims[1]}", TEXT)
        self._set_cell(r.src, "status", "✔ كما هي" if r.note == "unchanged" else "✔ تم", GREEN)

    def _finish(self, cancelled):
        self.running = False
        self.batch_done = not cancelled
        self.stop_btn.pack_forget()
        self.start_btn.set_enabled(True)
        for path, row in self.rows.items():
            if row["cells"]["status"].cget("text") in ("في الانتظار", "جارٍ المعالجة…"):
                self._set_cell(path, "status", "أُلغيت", MUTED)
        t = self.totals
        self.status_lbl.configure(text="تم إيقاف العملية" if cancelled else "اكتملت العملية ✔",
                                  text_color=ORANGE if cancelled else GREEN)
        if t["ok"]:
            pct = (1 - t["new"] / max(1, t["orig"])) * 100
            text = (f"تم ضغط {t['ok']} صورة • من {fmt_size(t['orig'])} إلى {fmt_size(t['new'])} • "
                    f"توفير {pct:.0f}%")
        else:
            text = ""
        if t["fail"]:
            text += f" • تعذّرت معالجة {t['fail']} ملف"
        self.summary_lbl.configure(text=ar(text.strip(" •")),
                                   text_color=GREEN if not t["fail"] else ORANGE)
        if self.errors:
            messagebox.showwarning("بعض الملفات لم تُعالج", "\n".join(self.errors[:6]))

    def _on_close(self):
        self.cancel.set()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()