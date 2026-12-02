import os
import sys
import random
import struct
import shutil
import tempfile
import subprocess
import configparser
import traceback
import math
import queue
import threading
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import tkinter.font as tkfont

from PIL import Image, ImageTk, ImageDraw
from texfury import extract_dict, Texture, BCFormat, create_dict_from_folder, Game

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_DND = True
except ImportError:
    HAS_DND = False
    DND_FILES = None
    TkinterDnD = None


APP_TITLE = "GTA V – YTD Texture Studio  ·  V11 Performance Edition"
APP_VERSION = "11"

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent

INI_FILENAME = "app_loader_v10.ini"
INI_PATH = APP_DIR / INI_FILENAME
LOG_PATH = APP_DIR / "exported_files.log"
REPLACE_LOG_PATH = APP_DIR / "replace_file.log"
OPERATIONS_LOG_PATH = APP_DIR / "operations.log"
APP_LOG_PATH = APP_DIR / "applog.log"
MODIFIED_DIR = APP_DIR / "modified_files"
EXPORT_DIR = APP_DIR / "YTD_Exports"

WRITABLE_FORMATS = [
    ("BC1 (DXT1)", BCFormat.BC1),
    ("BC3 (DXT5)", BCFormat.BC3),
    ("BC4 (ATI1)", BCFormat.BC4),
    ("BC5 (ATI2)", BCFormat.BC5),
    ("BC7", BCFormat.BC7),
    ("R8G8B8A8", BCFormat.R8G8B8A8),
    ("A8R8G8B8", BCFormat.A8R8G8B8),
]
FORMAT_NAME_MAP = {name: fmt for name, fmt in WRITABLE_FORMATS}
BC_FORMATS = {BCFormat.BC1, BCFormat.BC3, BCFormat.BC4, BCFormat.BC5, BCFormat.BC7}
IMAGE_EXTS = (".png", ".dds", ".bmp")
MAX_SIZE_LIMIT = 16384


# ============================================================
#  Helpers
# ============================================================
def center_window(win, width, height):
    win.update_idletasks()
    screen_width = win.winfo_screenwidth()
    screen_height = win.winfo_screenheight()
    x = (screen_width // 2) - (width // 2)
    y = (screen_height // 2) - (height // 2)
    win.geometry(f"{width}x{height}+{x}+{y}")


def log_app(level, message):
    try:
        now = datetime.now()
        hour12 = now.hour % 12 or 12
        ampm = "a.m." if now.hour < 12 else "p.m."
        ts = (f"{now.strftime('%Y-%m-%d')} "
              f"{hour12:02d}:{now.minute:02d}:{now.second:02d} {ampm}")
        with open(APP_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] [{level}] {message}\n")
    except Exception:
        pass


def log_exception(context):
    log_app("ERROR", f"{context}\n{traceback.format_exc()}")


# ============================================================
#  DDS header parsing
# ============================================================
def read_dds_info(dds_path):
    try:
        with open(dds_path, "rb") as f:
            header = f.read(148)
    except Exception as exc:
        log_app("WARN", f"read_dds_info({dds_path}): {exc}")
        return {"width": 0, "height": 0, "format": "Unknown", "mip_count": 0}

    if len(header) < 128 or header[:4] != b"DDS ":
        return {"width": 0, "height": 0, "format": "Unknown", "mip_count": 0}

    try:
        height = struct.unpack("<I", header[12:16])[0]
        width = struct.unpack("<I", header[16:20])[0]
        mip_count = struct.unpack("<I", header[28:32])[0] or 1
        pf_flags = struct.unpack("<I", header[80:84])[0]
        four_cc = header[84:88]

        if pf_flags & 0x4:
            cc = four_cc.decode("ascii", errors="ignore").rstrip("\x00")
            if cc == "DX10" and len(header) >= 148:
                dxgi = struct.unpack("<I", header[128:132])[0]
                fmt_map = {
                    70: "BC1 (DXT1)", 71: "BC1 (DXT1 sRGB)",
                    72: "BC2 (DXT3)", 73: "BC2 (DXT3 sRGB)",
                    74: "BC3 (DXT5)", 75: "BC3 (DXT5 sRGB)",
                    76: "BC4 (ATI1)", 77: "BC4 (ATI1 sRGB)",
                    78: "BC5 (ATI2)", 79: "BC5 (ATI2 sRGB)",
                    80: "BC6H", 81: "BC6H sRGB",
                    82: "BC7", 83: "BC7 sRGB",
                    28: "R8G8B8A8_UNORM", 29: "R8G8B8A8_SRGB",
                    87: "B8G8R8A8_UNORM", 91: "B8G8R8A8_SRGB",
                }
                return {"width": width, "height": height,
                        "format": fmt_map.get(dxgi, f"DXGI#{dxgi}"),
                        "mip_count": mip_count}
            return {"width": width, "height": height,
                    "format": cc or "Unknown", "mip_count": mip_count}

        bit_count = struct.unpack("<I", header[88:92])[0]
        r_mask = struct.unpack("<I", header[92:96])[0]
        a_mask = struct.unpack("<I", header[104:108])[0]
        if bit_count == 32 and a_mask:
            fmt = "A8R8G8B8" if r_mask == 0x00FF0000 else "A8B8G8R8"
        elif bit_count == 32:
            fmt = "X8R8G8B8"
        elif bit_count == 24:
            fmt = "R8G8B8"
        elif bit_count == 16 and a_mask:
            fmt = "A4R4G4B4"
        elif bit_count == 16:
            fmt = "R5G6B5"
        elif bit_count == 8:
            fmt = "A8"
        else:
            fmt = f"{bit_count}-bit"
        return {"width": width, "height": height, "format": fmt,
                "mip_count": mip_count}
    except Exception:
        log_exception(f"read_dds_info({dds_path})")
        return {"width": 0, "height": 0, "format": "Unknown", "mip_count": 0}


def format_key_from_info(info_format):
    f = (info_format or "").upper()
    if "BC1" in f or "DXT1" in f: return BCFormat.BC1
    if "BC2" in f or "DXT3" in f: return BCFormat.BC3
    if "BC3" in f or "DXT5" in f: return BCFormat.BC3
    if "BC4" in f or "ATI1" in f: return BCFormat.BC4
    if "BC5" in f or "ATI2" in f: return BCFormat.BC5
    if "BC6" in f: return BCFormat.BC7
    if "BC7" in f: return BCFormat.BC7
    if "R8G8B8A8" in f: return BCFormat.R8G8B8A8
    if "A8R8G8B8" in f or "B8G8R8A8" in f: return BCFormat.A8R8G8B8
    return BCFormat.BC3


def max_mip_levels(width, height):
    if width <= 0 or height <= 0: return 1
    return int(math.floor(math.log2(max(width, height)))) + 1


def mip_levels_to_min_size(width, height, mip_levels):
    if mip_levels <= 0: return 1
    max_dim = max(width, height)
    if max_dim <= 0: return 1
    return max(1, max_dim >> (mip_levels - 1))


def has_alpha_channel(pil_image):
    if pil_image.mode not in ("RGBA", "LA", "PA"):
        return False
    try:
        alpha = pil_image.getchannel("A")
        return alpha.getextrema()[0] < 255
    except Exception:
        return pil_image.mode in ("RGBA", "LA", "PA")


def round_to_multiple_of_4(w, h):
    return max(4, (w + 3) // 4 * 4), max(4, (h + 3) // 4 * 4)


# ============================================================
#  Modern UI toolkit
# ============================================================
class Theme:
    BG = "#0f0f17"
    SURFACE = "#141420"
    SECTION = "#171724"
    CARD = "#1a1a28"
    CARD_ALT = "#212133"
    CARD_HI = "#222238"
    CARD_DARK = "#12121b"
    INPUT = "#0f0f18"
    BORDER = "#2a2a3f"
    BORDER_HI = "#3d3d5c"
    ACCENT = "#89b4fa"
    ACCENT_HOVER = "#a9c8ff"
    ACCENT_PRESS = "#6f9ceb"
    VIOLET = "#b69cff"
    PINK = "#f5a9d0"
    PEACH = "#fab387"
    GREEN = "#a6e3a1"
    RED = "#f38ba8"
    TEXT = "#e6e9f7"
    SUBTEXT = "#a0a6c4"
    MUTED = "#6e7494"
    ON_ACCENT = "#10121f"


def _rgb(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v)))) for v in rgb)


def mix(c1, c2, t):
    a, b = _rgb(c1), _rgb(c2)
    return _hex(tuple(a[i] + (b[i] - a[i]) * t for i in range(3)))


def lighten(c, t):
    return mix(c, "#ffffff", t)


def darken(c, t):
    return mix(c, "#000000", t)


_FONT_CACHE = {}


def _font(spec):
    f = _FONT_CACHE.get(spec)
    if f is None:
        f = _FONT_CACHE[spec] = tkfont.Font(font=spec)
    return f


def widget_bg(widget, default=Theme.BG):
    color = None
    try:
        color = widget.cget("bg")
    except Exception:
        try:
            st = ttk.Style(widget)
            name = str(widget.cget("style")) or widget.winfo_class()
            color = st.lookup(name, "background") or st.lookup(widget.winfo_class(), "background")
        except Exception:
            color = None
    if color:
        try:
            r, g, b = widget.winfo_rgb(color)
            return "#%02x%02x%02x" % (r >> 8, g >> 8, b >> 8)
        except Exception:
            pass
    return default


_SS = 4
_PHOTO_CACHE = {}
_CHECKER_CACHE = {}


def _cache_get(key, builder):
    ph = _PHOTO_CACHE.get(key)
    if ph is None:
        if len(_PHOTO_CACHE) > 900:
            _PHOTO_CACHE.clear()
        ph = ImageTk.PhotoImage(builder())
        _PHOTO_CACHE[key] = ph
    return ph


def _pil_round_mask(size, box, radius):
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    try:
        d.rounded_rectangle(box, radius=radius, fill=255)
    except AttributeError:
        x0, y0, x1, y1 = box
        r = radius
        d.rectangle((x0 + r, y0, x1 - r, y1), fill=255)
        d.rectangle((x0, y0 + r, x1, y1 - r), fill=255)
        for cx, cy in ((x0, y0), (x1 - 2 * r, y0), (x0, y1 - 2 * r), (x1 - 2 * r, y1 - 2 * r)):
            d.ellipse((cx, cy, cx + 2 * r, cy + 2 * r), fill=255)
    return m


def _grad_mask(size, horizontal):
    if horizontal:
        g = Image.frombytes("L", (256, 1), bytes(range(256)))
    else:
        g = Image.frombytes("L", (1, 256), bytes(range(256)))
    return g.resize(size, Image.BILINEAR)


def _fill_layer(size, fill):
    if isinstance(fill, str):
        return Image.new("RGB", size, _rgb(fill))
    mode, c1, c2 = fill
    a = Image.new("RGB", size, _rgb(c1))
    b = Image.new("RGB", size, _rgb(c2))
    return Image.composite(b, a, _grad_mask(size, mode == "h"))


def render_round_rect(w, h, r, fill, outer, border=None, bw=1):
    w, h = max(2 * bw + 2, int(w)), max(2 * bw + 2, int(h))
    r = max(0, min(int(r), w // 2, h // 2))
    S = _SS
    size = (w * S, h * S)
    img = Image.new("RGB", size, _rgb(outer))
    box = (0, 0, w * S - 1, h * S - 1)
    if border:
        img.paste(Image.new("RGB", size, _rgb(border)), (0, 0), _pil_round_mask(size, box, r * S))
        ibox = (bw * S, bw * S, (w - bw) * S - 1, (h - bw) * S - 1)
        img.paste(_fill_layer(size, fill), (0, 0), _pil_round_mask(size, ibox, max(0, r - bw) * S))
    else:
        img.paste(_fill_layer(size, fill), (0, 0), _pil_round_mask(size, box, r * S))
    return img.resize((w, h), Image.LANCZOS)


def rr_photo(w, h, r, fill, outer, border=None, bw=1):
    key = ("rr", int(w), int(h), int(r), fill, outer, border, bw)
    return _cache_get(key, lambda: render_round_rect(w, h, r, fill, outer, border, bw))


def rr_corner_photos(r, fill, outer, border, bw):
    key = ("corners", r, fill, outer, border, bw)
    got = _PHOTO_CACHE.get(key)
    if got is None:
        if len(_PHOTO_CACHE) > 900:
            _PHOTO_CACHE.clear()
        big = render_round_rect(r * 2, r * 2, r, fill, outer, border, bw)
        boxes = ((0, 0, r, r), (r, 0, 2 * r, r), (0, r, r, 2 * r), (r, r, 2 * r, 2 * r))
        got = [ImageTk.PhotoImage(big.crop(b)) for b in boxes]
        _PHOTO_CACHE[key] = got
    return got


def render_switch(on, outer):
    W, H, S = 40, 22, _SS
    size = (W * S, H * S)
    img = Image.new("RGB", size, _rgb(outer))
    track = _fill_layer(size, ("v", lighten(Theme.ACCENT, 0.10), Theme.ACCENT) if on else "#34344c")
    img.paste(track, (0, 0), _pil_round_mask(size, (0, 0, W * S - 1, H * S - 1), (H // 2) * S))
    d = ImageDraw.Draw(img)
    kd = (H - 6) * S
    x0 = (W - 3) * S - kd if on else 3 * S
    d.ellipse((x0, 3 * S, x0 + kd, 3 * S + kd), fill="#ffffff" if on else "#c4c8de")
    return img.resize((W, H), Image.LANCZOS)


def render_segment(W, H, x, sw, outer, inset=3):
    S = _SS
    size = (W * S, H * S)
    img = Image.new("RGB", size, _rgb(outer))
    img.paste(Image.new("RGB", size, _rgb(Theme.BORDER)), (0, 0),
              _pil_round_mask(size, (0, 0, W * S - 1, H * S - 1), (H // 2) * S))
    img.paste(Image.new("RGB", size, _rgb(Theme.CARD)), (0, 0),
              _pil_round_mask(size, (S, S, (W - 1) * S - 1, (H - 1) * S - 1), (H // 2 - 1) * S))
    sh = H - 2 * inset
    hl_size = (max(2, int(sw * S)), sh * S)
    hl = _fill_layer(hl_size, ("v", lighten(Theme.ACCENT, 0.10), Theme.ACCENT))
    m = _pil_round_mask(hl_size, (0, 0, hl_size[0] - 1, hl_size[1] - 1), (sh // 2) * S)
    img.paste(hl, (int(x * S), inset * S), m)
    return img.resize((W, H), Image.LANCZOS)


def render_logo(size):
    S = _SS
    N = size * S
    img = Image.new("RGB", (N, N), _rgb(Theme.SURFACE))
    layer = _fill_layer((N, N), ("h", Theme.ACCENT, Theme.VIOLET))
    img.paste(layer, (0, 0), _pil_round_mask((N, N), (0, 0, N - 1, N - 1), int(size * 0.28) * S))
    ov = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    m = int(N * 0.25)
    gap = int(N * 0.07)
    tile = (N - 2 * m - gap) // 2
    rad = int(tile * 0.26)
    tmask = _pil_round_mask((tile, tile), (0, 0, tile - 1, tile - 1), rad)
    for i in range(2):
        for j in range(2):
            alpha = 235 if (i + j) % 2 == 0 else 110
            ov.paste((16, 18, 31, alpha), (m + i * (tile + gap), m + j * (tile + gap)), tmask)
    img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    return img.resize((size, size), Image.LANCZOS)


def render_hairline(w, h=2):
    w = max(2, int(w))
    stops = [(0.0, Theme.BORDER), (0.16, Theme.ACCENT), (0.55, Theme.VIOLET),
             (0.86, Theme.PINK), (1.0, Theme.BORDER)]
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for x in range(w):
        t = x / (w - 1)
        col = stops[-1][1]
        for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
            if t0 <= t <= t1:
                col = mix(c0, c1, (t - t0) / (t1 - t0))
                break
        d.line([(x, 0), (x, h)], fill=_rgb(col))
    return img


def _checker(w, h, cell, c1, c2):
    key = (w, h, cell, c1, c2)
    img = _CHECKER_CACHE.get(key)
    if img is None:
        if len(_CHECKER_CACHE) > 64:
            _CHECKER_CACHE.clear()
        tile = Image.new("RGB", (cell * 2, cell * 2), _rgb(c1))
        d = ImageDraw.Draw(tile)
        d.rectangle((cell, 0, cell * 2 - 1, cell - 1), fill=_rgb(c2))
        d.rectangle((0, cell, cell - 1, cell * 2 - 1), fill=_rgb(c2))
        img = Image.new("RGB", (w, h))
        for y in range(0, h, cell * 2):
            for x in range(0, w, cell * 2):
                img.paste(tile, (x, y))
        _CHECKER_CACHE[key] = img
    return img.copy()


def make_thumbnail_image(pil_img, max_size):
    """Create a small alpha-preserving thumbnail without retaining full-size pixels."""
    src_w, src_h = pil_img.size
    max_w, max_h = max(1, int(max_size[0])), max(1, int(max_size[1]))
    scale = min(1.0, max_w / max(1, src_w), max_h / max(1, src_h))
    target = (max(1, int(round(src_w * scale))),
              max(1, int(round(src_h * scale))))
    resampling = getattr(Image, "Resampling", Image).LANCZOS
    alpha_first = (pil_img.mode in ("P", "PA", "LA") or
                   "transparency" in getattr(pil_img, "info", {}))
    source = pil_img.convert("RGBA") if alpha_first else pil_img
    if source.size != target:
        thumb = source.resize(target, resampling)
    else:
        thumb = source.copy()
    if thumb.mode != "RGBA":
        thumb = thumb.convert("RGBA")
    return thumb


def render_preview(pil_img, max_size, outer, radius=10, cell=8,
                   c1="#15151f", c2="#1d1d2b"):
    """Render a display-sized preview without making a full-size RGBA copy."""
    src_w, src_h = pil_img.size
    max_w, max_h = max(1, int(max_size[0])), max(1, int(max_size[1]))
    scale = min(1.0, max_w / max(1, src_w), max_h / max(1, src_h))
    target = (max(1, int(round(src_w * scale))),
              max(1, int(round(src_h * scale))))
    resampling = getattr(Image, "Resampling", Image).LANCZOS
    if target != pil_img.size:
        img = pil_img.resize(target, resampling)
    else:
        img = pil_img.copy()
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    w, h = img.size
    base = _checker(w, h, cell, c1, c2).convert("RGBA")
    base.alpha_composite(img)
    radius = max(1, min(radius, w // 2, h // 2))
    S = 3
    mask = _pil_round_mask((w * S, h * S), (0, 0, w * S - 1, h * S - 1), radius * S)
    mask = mask.resize((w, h), resampling)
    out = Image.new("RGB", (w, h), _rgb(outer))
    out.paste(base.convert("RGB"), (0, 0), mask)
    return out


class RoundedFrame(tk.Frame):
    def __init__(self, parent, fill=Theme.CARD, outer=None, border=Theme.BORDER,
                 radius=12, bw=1, pad=None):
        outer = outer or widget_bg(parent)
        super().__init__(parent, bg=outer, bd=0, highlightthickness=0)
        self._fill, self._outer, self._border = fill, outer, border
        self._r, self._bw = int(radius), bw
        self._pad = pad if pad is not None else int(self._r * 0.32) + bw + 1
        self._pxw = self._pxh = 0
        self._corner_refs = []
        self._bg = tk.Canvas(self, bg=outer, highlightthickness=0, bd=0, width=1, height=1)
        self._bg.place(x=0, y=0, relwidth=1, relheight=1)
        self._fill_ids = [self._bg.create_rectangle(0, 0, 0, 0, outline="", fill=fill) for _ in range(2)]
        self._edge_ids = [self._bg.create_rectangle(0, 0, 0, 0, outline="", fill=border) for _ in range(4)]
        self._corner_ids = [self._bg.create_image(0, 0, anchor="nw") for _ in range(4)]
        self.body = tk.Frame(self, bg=fill, bd=0, highlightthickness=0)
        self.body.pack(fill="both", expand=True, padx=self._pad, pady=self._pad)
        self._draw_corners()
        self._bg.bind("<Configure>", self._on_resize)

    def _draw_corners(self):
        self._corner_refs = rr_corner_photos(self._r, self._fill, self._outer, self._border, self._bw)
        for item, ph in zip(self._corner_ids, self._corner_refs):
            self._bg.itemconfigure(item, image=ph)

    def _on_resize(self, e):
        if (e.width, e.height) == (self._pxw, self._pxh):
            return
        self._pxw, self._pxh = e.width, e.height
        w, h, r, bw = self._pxw, self._pxh, self._r, self._bw
        c = self._bg.coords
        f1, f2 = self._fill_ids
        c(f1, r, 0, w - r, h)
        c(f2, 0, r, w, h - r)
        t, b, l, rt = self._edge_ids
        c(t, r, 0, w - r, bw)
        c(b, r, h - bw, w - r, h)
        c(l, 0, r, bw, h - r)
        c(rt, w - bw, r, w, h - r)
        tl, tr, bl, br = self._corner_ids
        c(tl, 0, 0)
        c(tr, w - r, 0)
        c(bl, 0, h - r)
        c(br, w - r, h - r)

    def set_border(self, color):
        if color == self._border:
            return
        self._border = color
        for i in self._edge_ids:
            self._bg.itemconfigure(i, fill=color)
        self._draw_corners()

    def parts(self):
        return (self, self._bg, self.body)

    def bind_surface(self, sequence, func):
        for p in self.parts():
            p.bind(sequence, func, add="+")

    def set_cursor(self, cursor):
        for p in self.parts():
            p.configure(cursor=cursor)

    def hover_border(self, normal, hover):
        def enter(_e=None):
            self.set_border(hover)

        def leave(_e=None):
            try:
                w = self.winfo_containing(*self.winfo_pointerxy())
            except Exception:
                w = None
            while w is not None:
                if w is self:
                    return
                w = getattr(w, "master", None)
            self.set_border(normal)

        self.bind_surface("<Enter>", enter)
        self.bind_surface("<Leave>", leave)


_BTN_KINDS = {
    "accent": dict(fill=Theme.ACCENT, hover=Theme.ACCENT_HOVER, press=Theme.ACCENT_PRESS,
                   fg=Theme.ON_ACCENT),
    "replace": dict(fill=Theme.PEACH, hover=lighten(Theme.PEACH, 0.18),
                    press=darken(Theme.PEACH, 0.12), fg=Theme.ON_ACCENT),
    "ghost": dict(fill="#242438", hover="#2e2e47", press="#383856", fg=Theme.TEXT,
                  border=Theme.BORDER, border_hover=Theme.BORDER_HI),
    "danger": dict(fill=mix(Theme.SURFACE, Theme.RED, 0.12), hover=mix(Theme.SURFACE, Theme.RED, 0.26),
                   press=mix(Theme.SURFACE, Theme.RED, 0.38), fg=Theme.RED,
                   border=mix(Theme.SURFACE, Theme.RED, 0.35), border_hover=Theme.RED),
}


class RoundedButton(tk.Canvas):
    def __init__(self, parent, text, command=None, kind="accent",
                 font=("Segoe UI Semibold", 9), padx=14, pady=6, radius=9,
                 width=None, height=None, bg=None):
        f = _font(font)
        wpx = width or (f.measure(text) + 2 * padx)
        hpx = height or (f.metrics("linespace") + 2 * pady)
        outer = bg or widget_bg(parent)
        super().__init__(parent, width=wpx, height=hpx, bg=outer,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._outer, self._command, self._kind = outer, command, kind
        self._rad, self._pxw, self._pxh = radius, wpx, hpx
        self._mode = "normal"
        self._photo = None
        self._img = self.create_image(0, 0, anchor="nw")
        self._txt = self.create_text(wpx / 2, hpx / 2, text=text, font=font)
        self._render()
        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", lambda e: self._set_mode("hover"))
        self.bind("<Leave>", lambda e: self._set_mode("normal"))
        self.bind("<ButtonPress-1>", lambda e: self._set_mode("press"))
        self.bind("<ButtonRelease-1>", self._on_release)

    def _on_configure(self, e):
        if (e.width, e.height) != (self._pxw, self._pxh) and e.width > 4 and e.height > 4:
            self._pxw, self._pxh = e.width, e.height
            self._render()

    def _render(self):
        k = _BTN_KINDS[self._kind]
        base = {"normal": k["fill"], "hover": k["hover"], "press": k["press"]}[self._mode]
        border = None
        if k.get("border"):
            border = k["border_hover"] if self._mode != "normal" else k["border"]
        fill = base if border else ("v", lighten(base, 0.09), base)
        self._photo = rr_photo(self._pxw, self._pxh, min(self._rad, self._pxh // 2),
                               fill, self._outer, border, 1)
        self.itemconfigure(self._img, image=self._photo)
        self.coords(self._txt, self._pxw / 2, self._pxh / 2 + (1 if self._mode == "press" else 0))
        self.itemconfigure(self._txt, fill=k["fg"])

    def _set_mode(self, mode):
        if mode != self._mode:
            self._mode = mode
            self._render()

    def _on_release(self, e):
        inside = 0 <= e.x < self._pxw and 0 <= e.y < self._pxh
        self._set_mode("hover" if inside else "normal")
        if inside and self._command:
            self._command()

    def invoke(self):
        if self._command:
            self._command()


class PillLabel(tk.Canvas):
    def __init__(self, parent, text, fg, fill=None, outer=None, border=None,
                 font=("Segoe UI Semibold", 8), padx=9, pady=2):
        outer = outer or widget_bg(parent)
        fill = fill or mix(outer, fg, 0.16)
        f = _font(font)
        wpx = f.measure(text) + 2 * padx
        hpx = f.metrics("linespace") + 2 * pady
        super().__init__(parent, width=wpx, height=hpx, bg=outer, highlightthickness=0, bd=0)
        self._photo = rr_photo(wpx, hpx, hpx // 2, fill, outer, border, 1)
        self.create_image(0, 0, anchor="nw", image=self._photo)
        self.create_text(wpx / 2, hpx / 2, text=text, fill=fg, font=font)


class ToggleSwitch(tk.Canvas):
    def __init__(self, parent, variable, command=None, bg=None):
        outer = bg or widget_bg(parent)
        super().__init__(parent, width=40, height=22, bg=outer, highlightthickness=0, bd=0, cursor="hand2")
        self._outer, self._var, self._command = outer, variable, command
        self._photo = None
        self._img = self.create_image(0, 0, anchor="nw")
        self._render()
        self.bind("<Button-1>", lambda e: self.toggle())
        self._trace = variable.trace_add("write", lambda *a: self._render())
        self.bind("<Destroy>", self._on_destroy)

    def _on_destroy(self, e):
        if e.widget is self:
            try:
                self._var.trace_remove("write", self._trace)
            except Exception:
                pass

    def _render(self):
        try:
            on = bool(self._var.get())
            self._photo = _cache_get(("switch", on, self._outer), lambda: render_switch(on, self._outer))
            self.itemconfigure(self._img, image=self._photo)
        except tk.TclError:
            pass

    def toggle(self):
        self._var.set(not self._var.get())
        self._render()
        if self._command:
            self._command()


class LabeledToggle(tk.Frame):
    def __init__(self, parent, text, variable, command=None, bg=None, font=("Segoe UI", 9)):
        bg = bg or widget_bg(parent)
        super().__init__(parent, bg=bg)
        self.switch = ToggleSwitch(self, variable, command, bg=bg)
        self.switch.pack(side="left")
        self.label = tk.Label(self, text=text, bg=bg, fg=Theme.TEXT, font=font, cursor="hand2")
        self.label.pack(side="left", padx=(8, 0))
        self.label.bind("<Button-1>", lambda e: self.switch.toggle())


class SegmentedControl(tk.Canvas):
    def __init__(self, parent, options, value, command=None, bg=None,
                 font=("Segoe UI Semibold", 9), padx=16, height=34, inset=3):
        f = _font(font)
        self._opts = list(options)
        self._command = command
        self._inset = inset
        self._segw = [f.measure(lbl) + 2 * padx for lbl, _ in self._opts]
        W, H = sum(self._segw) + 2 * inset, height
        outer = bg or widget_bg(parent)
        super().__init__(parent, width=W, height=H, bg=outer, highlightthickness=0, bd=0, cursor="hand2")
        self._outer, self._W, self._H = outer, W, H
        self._value = value
        idx = self._index(value)
        self._cx, self._cwid = float(self._seg_x(idx)), float(self._segw[idx])
        self._anim = None
        self._hover = None
        self._photo = None
        self._img = self.create_image(0, 0, anchor="nw")
        self._labels = []
        x = inset
        for (lbl, _), sw in zip(self._opts, self._segw):
            self._labels.append(self.create_text(x + sw / 2, H / 2, text=lbl, font=font))
            x += sw
        self._render()
        self.bind("<Button-1>", self._on_click)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda e: self._set_hover(None))

    def _index(self, value):
        for i, (_, v) in enumerate(self._opts):
            if v == value:
                return i
        return 0

    def _seg_x(self, idx):
        return self._inset + sum(self._segw[:idx])

    def _hit(self, x):
        pos = self._inset
        for i, sw in enumerate(self._segw):
            if pos <= x < pos + sw:
                return i
            pos += sw
        return None

    def _render(self):
        self._photo = render_segment(self._W, self._H, self._cx, self._cwid, self._outer, self._inset)
        self._photo = ImageTk.PhotoImage(self._photo)
        self.itemconfigure(self._img, image=self._photo)
        for i, item in enumerate(self._labels):
            if self._opts[i][1] == self._value:
                col = Theme.ON_ACCENT
            elif i == self._hover:
                col = Theme.TEXT
            else:
                col = Theme.SUBTEXT
            self.itemconfigure(item, fill=col)

    def _set_hover(self, idx):
        if idx != self._hover:
            self._hover = idx
            self._render()

    def _on_motion(self, e):
        self._set_hover(self._hit(e.x))

    def _on_click(self, e):
        i = self._hit(e.x)
        if i is not None and self._command:
            self._command(self._opts[i][1])

    def set(self, value):
        if value == self._value:
            return
        self._value = value
        idx = self._index(value)
        tx, tw = float(self._seg_x(idx)), float(self._segw[idx])
        if self._anim:
            self.after_cancel(self._anim)
        sx, sw, steps = self._cx, self._cwid, 8

        def step(i=1):
            self._anim = None
            if not self.winfo_exists():
                return
            t = i / steps
            e = 1 - (1 - t) ** 3
            self._cx, self._cwid = sx + (tx - sx) * e, sw + (tw - sw) * e
            self._render()
            if i < steps:
                self._anim = self.after(14, step, i + 1)

        step()


class StatusLabel(tk.Label):
    def __init__(self, parent, dot, **kw):
        super().__init__(parent, **kw)
        self._dot = dot
        self._dot_photo = None
        self._dot_item = dot.create_image(0, 0, anchor="nw")
        self._tint(kw.get("text", ""))

    def _tint(self, text):
        t = (text or "").lstrip()
        if t.startswith("✅"):
            col = Theme.GREEN
        elif t.startswith("⚠"):
            col = Theme.PEACH
        elif t.lower().startswith("extract"):
            col = Theme.VIOLET
        else:
            col = Theme.ACCENT
        bg = self._dot.cget("bg")
        self._dot_photo = rr_photo(10, 10, 5, col, bg)
        self._dot.itemconfigure(self._dot_item, image=self._dot_photo)

    def configure(self, cnf=None, **kw):
        if cnf is None and "text" in kw:
            self._tint(kw["text"])
        return super().configure(cnf, **kw)

    config = configure


class ProgressDialog(tk.Toplevel):
    def __init__(self, parent, title="Working...", message="Please wait...", modal=True):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=Theme.BG)
        self.transient(parent)
        self._modal = bool(modal)
        if self._modal:
            self.grab_set()
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", lambda: None)
        self._running = True
        self._dot_state = 0
        self._progress = 0.0
        self._bar_w = 0

        outer = tk.Frame(self, bg=Theme.BG)
        outer.pack(fill="both", expand=True, padx=22, pady=20)

        status_row = tk.Frame(outer, bg=Theme.BG)
        status_row.pack(fill="x")

        self._dot = tk.Canvas(status_row, width=14, height=14, bg=Theme.BG,
                              highlightthickness=0, bd=0)
        self._dot.pack(side="left", padx=(0, 10))
        self._dot_id = self._dot.create_oval(2, 2, 12, 12, fill=Theme.ACCENT, outline="")

        self._status_var = tk.StringVar(value=message)
        tk.Label(status_row, textvariable=self._status_var, bg=Theme.BG,
                 fg=Theme.TEXT, font=("Segoe UI Semibold", 10),
                 anchor="w").pack(side="left", fill="x", expand=True)

        bar_wrap = tk.Frame(outer, bg=Theme.CARD, bd=0, highlightthickness=0)
        bar_wrap.pack(fill="x", pady=(14, 0))
        self._bar = tk.Canvas(bar_wrap, height=10, bg=Theme.CARD,
                              highlightthickness=0, bd=0)
        self._bar.pack(fill="x", padx=3, pady=3)
        self._bar.bind("<Configure>", self._on_bar_resize)

        self._pct_lbl = tk.Label(outer, text="0%", bg=Theme.BG,
                                 fg=Theme.SUBTEXT, font=("Segoe UI", 9))
        self._pct_lbl.pack(anchor="e", pady=(6, 0))

        self.update_idletasks()
        center_window(self, 440, 160)

    def _on_bar_resize(self, e):
        self._bar_w = e.width
        self._draw_bar()

    def _draw_bar(self):
        w, h = self._bar_w, 10
        if w < 4:
            return
        pct = max(0.0, min(100.0, self._progress)) / 100.0
        self._bar.delete("all")
        self._bar.create_rectangle(0, 0, w, h, fill="#2a2a3f", outline="")
        fill_w = int(w * pct)
        if fill_w > 0:
            self._bar.create_rectangle(0, 0, fill_w, h, fill=Theme.ACCENT, outline="")
            self._bar.create_rectangle(0, 0, fill_w, h // 2,
                                       fill=lighten(Theme.ACCENT, 0.15), outline="")

    def update_status(self, message, progress=None):
        if not self._running:
            return
        try:
            self._status_var.set(message)
            if progress is not None:
                self._progress = progress
                self._pct_lbl.config(text=f"{int(progress)}%")
                self._draw_bar()
            self._dot_state = 1 - self._dot_state
            self._dot.itemconfigure(self._dot_id,
                                    fill=Theme.ACCENT if self._dot_state else Theme.VIOLET)
            self.update_idletasks()
        except tk.TclError:
            pass

    def close(self):
        self._running = False
        try:
            if self._modal:
                self.grab_release()
            self.destroy()
        except tk.TclError:
            pass


class TextInputDialog(tk.Toplevel):
    def __init__(self, parent, title, prompt, initial=""):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=Theme.BG)
        self.transient(parent)
        self.grab_set()
        self.resizable(False, False)
        self.result = None

        body = tk.Frame(self, bg=Theme.BG)
        body.pack(fill="both", expand=True, padx=24, pady=20)

        tk.Label(body, text=prompt, bg=Theme.BG, fg=Theme.TEXT,
                 font=("Segoe UI", 10), anchor="w", justify="left",
                 wraplength=380).pack(fill="x", pady=(0, 10))

        self.var = tk.StringVar(value=initial)
        entry = ttk.Entry(body, textvariable=self.var, width=36)
        entry.pack(fill="x")
        entry.focus_set()
        entry.select_range(0, "end")

        btn_row = tk.Frame(body, bg=Theme.BG)
        btn_row.pack(fill="x", pady=(16, 0))
        RoundedButton(btn_row, "Cancel", self._cancel, kind="ghost",
                      bg=Theme.BG).pack(side="right", padx=(8, 0))
        RoundedButton(btn_row, "OK", self._ok, kind="accent",
                      bg=Theme.BG).pack(side="right")

        entry.bind("<Return>", lambda e: self._ok())
        entry.bind("<Escape>", lambda e: self._cancel())

        self.update_idletasks()
        center_window(self, max(420, self.winfo_reqwidth()), self.winfo_reqheight())
        self.protocol("WM_DELETE_WINDOW", self._cancel)

    def _ok(self):
        self.result = self.var.get()
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()


def ask_text(parent, title, prompt, initial=""):
    dlg = TextInputDialog(parent, title, prompt, initial)
    parent.wait_window(dlg)
    return dlg.result


# ============================================================
#  Texture Options Dialog (aspect lock affects only UI auto-fill)
# ============================================================
class TextureOptionsDialog(tk.Toplevel):
    def __init__(self, parent, tex_name, source_pil, original_info,
                 current_format, current_mip, current_res):
        super().__init__(parent)
        self.title("Edit Texture Options")
        self.configure(bg=Theme.BG)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.result = None
        self.source_pil = source_pil
        self.original_info = original_info
        self._src_w, self._src_h = source_pil.size
        self._aspect = self._src_w / max(1, self._src_h)
        self._updating_dimensions = False

        src_w, src_h = source_pil.size

        head = tk.Frame(self, bg=Theme.SURFACE)
        head.pack(fill="x")
        head_in = tk.Frame(head, bg=Theme.SURFACE)
        head_in.pack(fill="x", padx=20, pady=(16, 14))
        tk.Label(head_in, text="⚙", bg=Theme.SURFACE, fg=Theme.ACCENT,
                 font=("Segoe UI", 22)).pack(side="left")
        col = tk.Frame(head_in, bg=Theme.SURFACE)
        col.pack(side="left", padx=(12, 0))
        tk.Label(col, text="Edit Options", bg=Theme.SURFACE, fg=Theme.TEXT,
                 font=("Segoe UI Semibold", 14)).pack(anchor="w")
        tk.Label(col, text=f"'{tex_name}'", bg=Theme.SURFACE, fg=Theme.SUBTEXT,
                 font=("Segoe UI", 9)).pack(anchor="w")
        tk.Frame(self, bg=Theme.BORDER, height=1).pack(fill="x")

        content = tk.Frame(self, bg=Theme.BG)
        content.pack(fill="both", expand=True, padx=20, pady=(16, 6))

        PillLabel(content, f"Source image: {src_w}×{src_h}", fg=Theme.SUBTEXT,
                  outer=Theme.BG, font=("Segoe UI", 9), padx=12, pady=4
                  ).pack(anchor="w", pady=(0, 12))

        def section(title):
            card = RoundedFrame(content, fill=Theme.SECTION, outer=Theme.BG,
                                border=Theme.BORDER, radius=12)
            card.pack(fill="x", pady=(0, 10))
            tk.Label(card.body, text=title, bg=Theme.SECTION, fg=Theme.ACCENT,
                     font=("Segoe UI Semibold", 9), anchor="w").pack(fill="x", padx=12, pady=(8, 0))
            inner = tk.Frame(card.body, bg=Theme.SECTION)
            inner.pack(fill="x", padx=12, pady=(4, 10))
            return inner

        fmt_in = section("Pixel Format")
        self.format_var = tk.StringVar(value=current_format.name)
        fmt_names = [name for name, _ in WRITABLE_FORMATS]
        ttk.Combobox(fmt_in, textvariable=self.format_var,
                     values=fmt_names, state="readonly", width=18,
                     font=("Segoe UI", 9)).pack(anchor="w", pady=(4, 0))
        tk.Label(fmt_in, text="BC formats auto-round size to multiple of 4.",
                 bg=Theme.SECTION, fg=Theme.MUTED, font=("Segoe UI", 8)
                 ).pack(anchor="w", pady=(4, 0))

        res_in = section("Resolution")

        orig_w = original_info.get("width") or src_w
        orig_h = original_info.get("height") or src_h

        if tuple(current_res) == (orig_w, orig_h): init_mode = "keep"
        elif tuple(current_res) == (src_w, src_h): init_mode = "source"
        else: init_mode = "custom"

        self.res_var = tk.StringVar(value=init_mode)

        ttk.Radiobutton(res_in, text=f"Keep original ({orig_w}×{orig_h})",
                        variable=self.res_var, value="keep"
                        ).pack(anchor="w", pady=(4, 2))
        ttk.Radiobutton(res_in, text=f"Use source ({src_w}×{src_h})",
                        variable=self.res_var, value="source"
                        ).pack(anchor="w", pady=2)

        custom_row = tk.Frame(res_in, bg=Theme.SECTION)
        custom_row.pack(anchor="w", pady=(2, 0))
        ttk.Radiobutton(custom_row, text="Custom:",
                        variable=self.res_var, value="custom"
                        ).pack(side="left")

        self.custom_w = tk.IntVar(value=int(current_res[0]) if init_mode == "custom" else orig_w)
        self.custom_h = tk.IntVar(value=int(current_res[1]) if init_mode == "custom" else orig_h)

        self.w_spin = ttk.Spinbox(custom_row, from_=4, to=MAX_SIZE_LIMIT,
                                   textvariable=self.custom_w, width=7)
        self.w_spin.pack(side="left", padx=(8, 4))
        tk.Label(custom_row, text="×", bg=Theme.SECTION, fg=Theme.SUBTEXT,
                 font=("Segoe UI", 10)).pack(side="left")
        self.h_spin = ttk.Spinbox(custom_row, from_=4, to=MAX_SIZE_LIMIT,
                                   textvariable=self.custom_h, width=7)
        self.h_spin.pack(side="left", padx=(4, 0))

        self.aspect_lock_var = tk.BooleanVar(value=True)
        self.aspect_check = ttk.Checkbutton(
            custom_row, text="🔒 Lock aspect",
            variable=self.aspect_lock_var,
            command=self._on_aspect_toggle,
            style="TCheckbutton")
        self.aspect_check.pack(side="left", padx=(12, 0))

        self.aspect_hint = tk.Label(
            custom_row, text=self._aspect_label_text(),
            bg=Theme.SECTION, fg=Theme.MUTED, font=("Segoe UI", 8))
        self.aspect_hint.pack(side="left", padx=(10, 0))

        self._trace_w = self.custom_w.trace_add("write", self._on_width_change)
        self._trace_h = self.custom_h.trace_add("write", self._on_height_change)

        mip_in = section("Mipmap Levels")

        self.mip_var = tk.IntVar(value=current_mip)
        max_lv = max_mip_levels(max(orig_w, orig_h), max(orig_w, orig_h))

        mip_row = tk.Frame(mip_in, bg=Theme.SECTION)
        mip_row.pack(anchor="w", pady=(4, 0))
        tk.Label(mip_row, text="Levels:", bg=Theme.SECTION, fg=Theme.TEXT,
                 font=("Segoe UI", 9)).pack(side="left", padx=(0, 8))
        ttk.Spinbox(mip_row, from_=0, to=max_lv, textvariable=self.mip_var,
                    width=5).pack(side="left")
        tk.Label(mip_row, text=f"(0 = auto, 1 = base only, max {max_lv})",
                 bg=Theme.SECTION, fg=Theme.MUTED,
                 font=("Segoe UI", 8)).pack(side="left", padx=(10, 0))

        btn_frame = tk.Frame(self, bg=Theme.BG)
        btn_frame.pack(fill="x", padx=20, pady=(6, 18))

        RoundedButton(btn_frame, "Cancel", self._cancel, kind="ghost",
                      font=("Segoe UI Semibold", 10), padx=22, pady=8, radius=10,
                      bg=Theme.BG).pack(side="right", padx=(10, 0))
        RoundedButton(btn_frame, "Apply", self._apply, kind="accent",
                      font=("Segoe UI Semibold", 10), padx=26, pady=8, radius=10,
                      bg=Theme.BG).pack(side="right")

        self.update_idletasks()
        center_window(self, max(560, self.winfo_reqwidth()), self.winfo_reqheight())
        self.protocol("WM_DELETE_WINDOW", self._cancel)

    def _aspect_label_text(self):
        g = math.gcd(self._src_w, self._src_h)
        if g > 1:
            return f"({self._src_w // g}:{self._src_h // g})"
        return f"(ratio {self._aspect:.3f})"

    def _safe_get(self, var):
        try:
            return int(var.get())
        except (tk.TclError, ValueError):
            return None

    def _on_width_change(self, *_):
        if self._updating_dimensions:
            return
        if not self.aspect_lock_var.get():
            return
        if self.res_var.get() != "custom":
            return
        w = self._safe_get(self.custom_w)
        if w is None or w < 4:
            return
        new_h = int(round(w / self._aspect))
        new_h = max(4, min(MAX_SIZE_LIMIT, new_h))
        if new_h == self._safe_get(self.custom_h):
            return
        self._updating_dimensions = True
        try:
            self.custom_h.set(new_h)
        finally:
            self._updating_dimensions = False

    def _on_height_change(self, *_):
        if self._updating_dimensions:
            return
        if not self.aspect_lock_var.get():
            return
        if self.res_var.get() != "custom":
            return
        h = self._safe_get(self.custom_h)
        if h is None or h < 4:
            return
        new_w = int(round(h * self._aspect))
        new_w = max(4, min(MAX_SIZE_LIMIT, new_w))
        if new_w == self._safe_get(self.custom_w):
            return
        self._updating_dimensions = True
        try:
            self.custom_w.set(new_w)
        finally:
            self._updating_dimensions = False

    def _on_aspect_toggle(self):
        if not self.aspect_lock_var.get():
            return
        w = self._safe_get(self.custom_w)
        if w is None or w < 4:
            return
        new_h = int(round(w / self._aspect))
        new_h = max(4, min(MAX_SIZE_LIMIT, new_h))
        if new_h == self._safe_get(self.custom_h):
            return
        self._updating_dimensions = True
        try:
            self.custom_h.set(new_h)
        finally:
            self._updating_dimensions = False

    def _apply(self):
        try:
            fmt = FORMAT_NAME_MAP.get(self.format_var.get(), BCFormat.BC3)
            mode = self.res_var.get()
            src_w, src_h = self.source_pil.size
            orig_w = self.original_info.get("width") or src_w
            orig_h = self.original_info.get("height") or src_h

            if mode == "keep":
                res = (orig_w, orig_h)
            elif mode == "source":
                res = (src_w, src_h)
            else:
                cw = self._safe_get(self.custom_w) or 4
                ch = self._safe_get(self.custom_h) or 4
                res = (max(4, int(cw)), max(4, int(ch)))

            res = (min(MAX_SIZE_LIMIT, res[0]), min(MAX_SIZE_LIMIT, res[1]))

            if fmt in BC_FORMATS and (res[0] % 4 != 0 or res[1] % 4 != 0):
                res = round_to_multiple_of_4(*res)

            self.result = {
                "format_choice": fmt,
                "mip_levels": max(0, int(self.mip_var.get())),
                "resolution": res,
            }
            try:
                self.custom_w.trace_remove("write", self._trace_w)
                self.custom_h.trace_remove("write", self._trace_h)
            except Exception:
                pass
            self.destroy()
        except Exception as exc:
            log_exception("TextureOptionsDialog._apply")
            messagebox.showerror("Invalid input", str(exc), parent=self)

    def _cancel(self):
        try:
            self.custom_w.trace_remove("write", self._trace_w)
            self.custom_h.trace_remove("write", self._trace_h)
        except Exception:
            pass
        self.result = None
        self.destroy()


# ============================================================
#  App
# ============================================================
class YTDViewerApp:
    PREVIEW_SIZE = (160, 160)
    COMPACT_PREVIEW_SIZE = (110, 110)

    BG_COLOR = Theme.BG
    CARD_BG = Theme.CARD
    CARD_BG_DARKER = Theme.CARD_DARK
    SECTION_BG = Theme.SECTION
    BORDER_COLOR = Theme.BORDER
    ACCENT = Theme.ACCENT
    ACCENT_HOVER = Theme.ACCENT_HOVER
    REPLACE_ACCENT = Theme.PEACH
    MODIFIED_ACCENT = Theme.GREEN
    DANGER = Theme.RED
    TEXT_COLOR = Theme.TEXT
    SUBTEXT = Theme.SUBTEXT
    SURFACE = Theme.SURFACE
    CARD_ALT = Theme.CARD_ALT
    CARD_HI = Theme.CARD_HI
    BORDER_HI = Theme.BORDER_HI
    ON_ACCENT = Theme.ON_ACCENT
    PINK = Theme.PINK

    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1300x860")
        self.root.minsize(1050, 700)
        self.root.configure(bg=self.BG_COLOR)

        self.ytd_entries = []
        self.current_ytd_index = None
        self._temp_dirs = []
        self._photo_refs = []
        self.view_mode = "split"
        self.edit_mode = False
        self._open_viewers = {}
        self._closing = False

        # Background YTD loader: texfury operations are serialized in one daemon worker.
        self._load_queue = queue.Queue()
        self._load_thread = None
        self._load_progress = None
        self._load_poll_id = None
        self._loading_ytd = False
        self._pending_ytd_paths = []
        self._active_ytd_paths = set()

        # Serialized worker state for edits, exports, and YTD rebuilds.
        self._background_job_active = False
        self._background_job_thread = None
        self._background_job_poll_id = None
        self._background_job_progress = None

        # Incremental gallery rendering keeps Tk's event loop responsive.
        self._gallery_generation = 0
        self._gallery_render_after_id = None
        self._gallery_batch_size = 5

        # Bounded PhotoImage LRU cache (approximate 48 MiB upper budget).
        self._preview_photo_cache = OrderedDict()
        self._preview_photo_cache_bytes = 0
        self._preview_photo_cache_limit = 48 * 1024 * 1024
        self._preview_photo_cache_max_entries = 700
        self._preview_cache_hits = 0
        self._preview_cache_misses = 0

        self._config = self._load_config()
        self._setup_style()
        self._build_ui()
        self._attach_settings_traces()
        self._ensure_logs()

        log_app("INFO", f"App started (v{APP_VERSION})")
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)

    # ---------- Config ----------
    def _load_config(self):
        defaults = {
            "format": "png",
            "folder": str(EXPORT_DIR),
            "random_rename": "true",
            "mode": "auto",
            "enable_log": "true",
        }
        cfg = configparser.ConfigParser(interpolation=None)
        if INI_PATH.exists():
            try:
                cfg.read(INI_PATH, encoding="utf-8")
            except Exception:
                log_exception(f"Failed to read ini: {INI_PATH}")
                cfg = configparser.ConfigParser(interpolation=None)
        if "export" not in cfg:
            cfg["export"] = defaults
        else:
            for k, v in defaults.items():
                if k not in cfg["export"]:
                    cfg["export"][k] = v
            old_default_folder = Path.home() / "Desktop" / "YTD_Exports"
            try:
                saved_folder = Path(cfg["export"].get("folder", "")).expanduser()
                if os.path.normcase(os.path.abspath(saved_folder)) == os.path.normcase(os.path.abspath(old_default_folder)):
                    cfg["export"]["folder"] = str(EXPORT_DIR)
            except (OSError, TypeError, ValueError):
                pass
        try:
            with open(INI_PATH, "w", encoding="utf-8") as f:
                cfg.write(f)
        except Exception:
            log_exception(f"Failed to write ini: {INI_PATH}")
        return cfg

    def _save_config(self, *_):
        if not hasattr(self, "format_var"):
            return
        s = self._config["export"]
        s["format"] = self.format_var.get()
        s["folder"] = self.folder_var.get()
        s["random_rename"] = "true" if self.random_rename_var.get() else "false"
        s["mode"] = self.mode_var.get().lower()
        s["enable_log"] = "true" if self.enable_log_var.get() else "false"
        try:
            with open(INI_PATH, "w", encoding="utf-8") as f:
                self._config.write(f)
        except Exception:
            log_exception("Failed to save config")

    def _attach_settings_traces(self):
        self.format_var.trace_add("write", self._save_config)
        self.folder_var.trace_add("write", self._save_config)
        self.mode_var.trace_add("write", self._save_config)

    def _ensure_logs(self):
        for p in (LOG_PATH, REPLACE_LOG_PATH, APP_LOG_PATH, OPERATIONS_LOG_PATH):
            try:
                p.touch(exist_ok=True)
            except Exception as exc:
                log_app("ERROR", f"Cannot create log {p}: {exc}")
        try:
            MODIFIED_DIR.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            log_app("ERROR", f"Cannot create modified folder: {exc}")

    # ---------- Style ----------
    def _setup_style(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        T = Theme
        edge = dict(bordercolor=T.BORDER, lightcolor=T.BORDER, darkcolor=T.BORDER)
        edge_focus = dict(bordercolor=[("focus", T.ACCENT)], lightcolor=[("focus", T.ACCENT)],
                          darkcolor=[("focus", T.ACCENT)])

        style.configure(".", background=T.BG, foreground=T.TEXT,
                        fieldbackground=T.INPUT, font=("Segoe UI", 10),
                        borderwidth=0, focuscolor=T.ACCENT)
        style.configure("TFrame", background=T.BG)
        style.configure("Section.TFrame", background=T.SECTION)
        style.configure("SectionBody.TFrame", background=T.SECTION)
        style.configure("TLabel", background=T.BG, foreground=T.TEXT)
        style.configure("Sub.TLabel", background=T.BG, foreground=T.SUBTEXT,
                        font=("Segoe UI", 9))
        style.configure("Heading.TLabel", background=T.BG, foreground=T.TEXT,
                        font=("Segoe UI Semibold", 10))
        style.configure("SectionSub.TLabel", background=T.SECTION,
                        foreground=T.SUBTEXT, font=("Segoe UI", 9))

        style.configure("Accent.TButton", background=T.ACCENT, foreground=T.ON_ACCENT,
                        font=("Segoe UI Semibold", 9), borderwidth=0,
                        focusthickness=0, padding=(10, 6))
        style.map("Accent.TButton",
                  background=[("active", T.ACCENT_HOVER), ("pressed", T.ACCENT_PRESS)])
        style.configure("Replace.TButton", background=T.PEACH,
                        foreground=T.ON_ACCENT, font=("Segoe UI Semibold", 9),
                        borderwidth=0, focusthickness=0, padding=(10, 6))
        style.map("Replace.TButton",
                  background=[("active", lighten(T.PEACH, 0.18)), ("pressed", darken(T.PEACH, 0.12))])
        style.configure("Ghost.TButton", background="#242438",
                        foreground=T.TEXT, font=("Segoe UI", 9),
                        borderwidth=0, focusthickness=0, padding=(8, 5))
        style.map("Ghost.TButton", background=[("active", "#2e2e47")])

        style.configure("TEntry", fieldbackground=T.INPUT, foreground=T.TEXT,
                        insertcolor=T.TEXT, padding=(8, 6), borderwidth=1, **edge)
        style.map("TEntry", **edge_focus)

        style.configure("TCombobox", fieldbackground=T.INPUT, background=T.CARD_ALT,
                        foreground=T.TEXT, arrowcolor=T.SUBTEXT, padding=(8, 5),
                        borderwidth=1, arrowsize=14, **edge)
        style.map("TCombobox",
                  fieldbackground=[("readonly", T.INPUT)],
                  foreground=[("readonly", T.TEXT)],
                  background=[("active", T.BORDER_HI), ("readonly", T.CARD_ALT)],
                  arrowcolor=[("active", T.ACCENT)],
                  selectbackground=[("readonly", T.INPUT)],
                  selectforeground=[("readonly", T.TEXT)],
                  **edge_focus)

        style.configure("TSpinbox", fieldbackground=T.INPUT, foreground=T.TEXT,
                        background=T.CARD_ALT, arrowcolor=T.SUBTEXT, insertcolor=T.TEXT,
                        padding=(6, 4), borderwidth=1, arrowsize=12, **edge)
        style.map("TSpinbox", arrowcolor=[("active", T.ACCENT)],
                  background=[("active", T.BORDER_HI)], **edge_focus)

        for name in ("TCheckbutton", "TRadiobutton"):
            style.configure(name, background=T.SECTION, foreground=T.TEXT,
                            focuscolor=T.SECTION, indicatorbackground=T.INPUT,
                            indicatorforeground=T.INPUT, upperbordercolor=T.BORDER_HI,
                            lowerbordercolor=T.BORDER_HI, padding=3)
            style.map(name, background=[("active", T.SECTION)],
                      foreground=[("active", T.ACCENT)],
                      indicatorbackground=[("selected", T.ACCENT), ("pressed", T.ACCENT_PRESS)],
                      indicatorforeground=[("selected", T.ON_ACCENT)])

        try:
            style.layout("Vertical.TScrollbar", [
                ("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
                    ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        except tk.TclError:
            pass
        for name, trough in (("Vertical.TScrollbar", T.BG), ("Card.Vertical.TScrollbar", T.CARD)):
            style.configure(name, troughcolor=trough, background="#2c2c44",
                            bordercolor=trough, lightcolor="#2c2c44", darkcolor="#2c2c44",
                            arrowsize=10, gripcount=0, borderwidth=0)
            style.map(name,
                      background=[("pressed", T.ACCENT), ("active", T.BORDER_HI)],
                      lightcolor=[("pressed", T.ACCENT), ("active", T.BORDER_HI)],
                      darkcolor=[("pressed", T.ACCENT), ("active", T.BORDER_HI)])

        style.configure("Sash", sashthickness=10, gripcount=0, background=T.BG,
                        bordercolor=T.BG, lightcolor=T.BG, darkcolor=T.BG)

        self.root.option_add("*TCombobox*Listbox.background", T.INPUT)
        self.root.option_add("*TCombobox*Listbox.foreground", T.TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", T.ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", T.ON_ACCENT)
        self.root.option_add("*TCombobox*Listbox.font", ("Segoe UI", 9))
        self.root.option_add("*TCombobox*Listbox.borderWidth", 0)
        self.root.option_add("*TCombobox*Listbox.highlightThickness", 0)

    # ---------- UI ----------
    def _build_ui(self):
        self._build_header()
        self._build_settings()
        self._build_statusbar()
        self._build_content()

    def _build_statusbar(self):
        bar = tk.Frame(self.root, bg=self.SURFACE)
        bar.pack(fill="x", side="bottom")
        tk.Frame(bar, bg=self.BORDER_COLOR, height=1).pack(fill="x")
        inner = tk.Frame(bar, bg=self.SURFACE)
        inner.pack(fill="x", padx=20, pady=7)
        dot = tk.Canvas(inner, width=10, height=10, bg=self.SURFACE,
                        highlightthickness=0, bd=0)
        dot.pack(side="left", padx=(0, 10))
        self.status = StatusLabel(inner, dot, text="Ready · View Mode", bg=self.SURFACE,
                                  fg=self.SUBTEXT, font=("Segoe UI", 9), anchor="w")
        self.status.pack(side="left", fill="x", expand=True)

    def _build_header(self):
        header = tk.Frame(self.root, bg=self.SURFACE)
        header.pack(fill="x")
        inner = tk.Frame(header, bg=self.SURFACE)
        inner.pack(fill="x", padx=20, pady=14)

        title_frame = tk.Frame(inner, bg=self.SURFACE)
        title_frame.pack(side="left")

        self._logo_photo = ImageTk.PhotoImage(render_logo(44))
        tk.Label(title_frame, image=self._logo_photo, bg=self.SURFACE, bd=0
                 ).pack(side="left")
        text_col = tk.Frame(title_frame, bg=self.SURFACE)
        text_col.pack(side="left", padx=(14, 0))
        tk.Label(text_col, text="GTA V · YTD Texture Studio", bg=self.SURFACE,
                 fg=self.TEXT_COLOR, font=("Segoe UI Semibold", 16)).pack(anchor="w")
        tk.Label(text_col, text=f"Texture dictionary toolkit  ·  v{APP_VERSION}",
                 bg=self.SURFACE, fg=self.SUBTEXT, font=("Segoe UI", 9)).pack(anchor="w")

        info_btn = RoundedButton(title_frame, "ℹ", self._show_info, kind="ghost",
                                 font=("Segoe UI", 11, "bold"), width=30, height=30,
                                 radius=15, bg=self.SURFACE)
        info_btn.pack(side="left", padx=(14, 0))

        # Right-side section: btn_frame (rightmost), then view_switch, then mode_toggle
        btn_frame = tk.Frame(inner, bg=self.SURFACE)
        btn_frame.pack(side="right")
        RoundedButton(btn_frame, "📂  Choose YTD Files", self.choose_files, kind="accent",
                      font=("Segoe UI Semibold", 10), padx=18, pady=9, radius=11,
                      bg=self.SURFACE).pack(side="left", padx=4)
        RoundedButton(btn_frame, "🧹  Clear All", self.clear_all, kind="danger",
                      font=("Segoe UI Semibold", 10), padx=18, pady=9, radius=11,
                      bg=self.SURFACE).pack(side="left", padx=4)

        self.view_switch = SegmentedControl(
            inner, [("📋  Split", "split"), ("🃏  Cards", "cards")],
            self.view_mode, self._switch_view, bg=self.SURFACE)
        self.view_switch.pack(side="right", padx=(0, 14))

        self.mode_toggle = SegmentedControl(
            inner, [("👁  View", "view"), ("✏  Edit", "edit")],
            "view", self._on_mode_switch, bg=self.SURFACE)
        self.mode_toggle.pack(side="right", padx=(0, 14))

        self._hairline = tk.Canvas(self.root, height=2, width=1, bg=self.BG_COLOR,
                                   highlightthickness=0, bd=0)
        self._hairline.pack(fill="x")
        self._hairline_item = self._hairline.create_image(0, 0, anchor="nw")
        self._hairline_photo = None
        self._hairline.bind("<Configure>", self._on_hairline_resize)

    def _on_hairline_resize(self, e):
        if e.width < 2:
            return
        self._hairline_photo = ImageTk.PhotoImage(render_hairline(e.width, 2))
        self._hairline.itemconfigure(self._hairline_item, image=self._hairline_photo)

    def _update_view_button_colors(self):
        self.view_switch.set(self.view_mode)

    # ---------- Mode switching ----------
    def _on_mode_switch(self, new_mode):
        prev = self.edit_mode

        if new_mode == "edit" and not prev:
            answer = messagebox.askyesnocancel(
                "Enter Edit Mode",
                "You are about to enter Edit Mode.\n\n"
                "• Yes  –  Copy ALL loaded YTDs to modified_files/ now\n"
                "• No  –  Enter Edit Mode, copy each YTD only when you first edit it\n"
                "• Cancel  –  Stay in View Mode\n\n"
                "Your original YTD files will NEVER be modified.",
                parent=self.root)
            if answer is None:
                try: self.mode_toggle.set("view")
                except Exception: pass
                return
            self.edit_mode = True
            try: self.mode_toggle.set("edit")
            except Exception: pass
            if answer is True:
                self._copy_all_to_modified()
        elif new_mode == "view" and prev:
            self.edit_mode = False
            try: self.mode_toggle.set("view")
            except Exception: pass
        else:
            return

        self._close_all_viewers()
        self._rerender_current_views()
        self.status.config(text=f"Mode: {'Edit' if self.edit_mode else 'View'}")

    def _copy_all_to_modified(self):
        pending = [entry for entry in self.ytd_entries if not entry.get("is_modified")]
        if not pending:
            return

        def work(update):
            MODIFIED_DIR.mkdir(parents=True, exist_ok=True)
            copied = []
            errors = []
            total = max(1, len(pending))
            for index, entry in enumerate(pending):
                src = Path(entry["path"])
                dst = MODIFIED_DIR / entry["name"]
                update(f"Copying {entry['name']}...", int(95 * (index + 1) / total))
                try:
                    if src.resolve() != dst.resolve():
                        if dst.exists():
                            dst.unlink()
                        shutil.copy2(src, dst)
                    copied.append((entry, dst))
                except Exception as exc:
                    errors.append((entry["name"], str(exc)))
                    log_app("WARN", f"Copy failed for {entry['name']}: {exc}")
            return {"copied": copied, "errors": errors}

        def done(result):
            for entry, dst in result["copied"]:
                entry["path"] = dst
                entry["is_modified"] = True
                for tex in entry["textures"]:
                    tex["ytd_path"] = dst
            self._render_ytd_list()
            self._rerender_current_views()
            if result["errors"]:
                detail = "\n".join(
                    f"• {name}: {error}" for name, error in result["errors"][:5])
                messagebox.showwarning(
                    "Some YTD files could not be copied", detail, parent=self.root)
            self.status.config(
                text=f"✅ Prepared {len(result['copied'])} YTD file(s) for editing")

        self._run_background_job(
            "Preparing Edit Mode", "Copying YTD files to modified_files...",
            work, done, error_title="Could not prepare Edit Mode")

    def _ensure_modified(self, entry):
        if entry.get("is_modified"):
            return True
        if not self.edit_mode:
            return False
        try:
            MODIFIED_DIR.mkdir(parents=True, exist_ok=True)
            src = entry["path"]
            dst = MODIFIED_DIR / entry["name"]
            if src.resolve() != dst.resolve():
                if dst.exists():
                    dst.unlink()
                shutil.copy2(src, dst)
            entry["path"] = dst
            entry["is_modified"] = True
            for tex in entry["textures"]:
                tex["ytd_path"] = dst
            log_app("INFO", f"Lazy-copied to modified: {entry['name']}")
            self._render_ytd_list()
            return True
        except Exception as exc:
            log_exception(f"Lazy copy failed: {entry['name']}")
            messagebox.showerror("Copy failed", str(exc))
            return False

    def _ensure_modified_async(self, entry, on_ready):
        """Copy one YTD to modified_files without blocking the Tk event loop."""
        if entry.get("is_modified"):
            on_ready()
            return True
        if not self.edit_mode:
            return False

        src = Path(entry["path"])
        dst = MODIFIED_DIR / entry["name"]

        def work(update):
            MODIFIED_DIR.mkdir(parents=True, exist_ok=True)
            update(f"Preparing {entry['name']} for editing...", 25)
            if src.resolve() != dst.resolve():
                if dst.exists():
                    dst.unlink()
                shutil.copy2(src, dst)
            update("Updating texture references...", 90)
            return dst

        def done(copied_path):
            entry["path"] = copied_path
            entry["is_modified"] = True
            for tex in entry["textures"]:
                tex["ytd_path"] = copied_path
            log_app("INFO", f"Lazy-copied to modified: {entry['name']}")
            self._render_ytd_list()
            on_ready()

        return self._run_background_job(
            "Preparing YTD for Editing", f"Copying '{entry['name']}' to modified_files...",
            work, done, error_title="Could not prepare YTD for editing")

    def _close_all_viewers(self):
        for win in list(self._open_viewers.values()):
            try: win.destroy()
            except Exception: pass
        self._open_viewers.clear()

    def _rerender_current_views(self):
        self._render_ytd_list()
        if (self.current_ytd_index is not None
                and 0 <= self.current_ytd_index < len(self.ytd_entries)):
            entry = self.ytd_entries[self.current_ytd_index]
            self._render_gallery_split(entry["textures"], entry)
        if self.view_mode == "cards":
            self._render_card_view()
        self._update_add_btn()

    def _build_settings(self):
        s = self._config["export"]
        self.format_var = tk.StringVar(value=s.get("format", "png").lower())
        self.folder_var = tk.StringVar(value=s.get("folder", ""))
        self.random_rename_var = tk.BooleanVar(
            value=s.get("random_rename", "true").lower() in ("1", "true", "yes", "on"))
        self.mode_var = tk.StringVar(
            value="Manual" if s.get("mode", "auto").lower() == "manual" else "Auto")
        self.enable_log_var = tk.BooleanVar(
            value=s.get("enable_log", "true").lower() in ("1", "true", "yes", "on"))

        outer = ttk.Frame(self.root, padding=(20, 14, 20, 6))
        outer.pack(fill="x")

        left = ttk.Frame(outer)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))
        right = ttk.Frame(outer)
        right.pack(side="left", fill="y", padx=(8, 0))

        self._make_section(left, "⚙️  Export Settings", self._build_export_settings_body)
        self._make_section(right, "⚡  Quick Actions", self._build_quick_actions_body)

    def _make_section(self, parent, title, body_builder):
        sec = RoundedFrame(parent, fill=self.SECTION_BG, outer=self.BG_COLOR,
                           border=self.BORDER_COLOR, radius=14)
        sec.pack(fill="both", expand=True, pady=(0, 4))

        head = tk.Frame(sec.body, bg=self.SECTION_BG)
        head.pack(fill="x", padx=14, pady=(10, 0))
        tk.Label(head, text=title, bg=self.SECTION_BG, fg=self.ACCENT,
                 font=("Segoe UI Semibold", 10), anchor="w").pack(side="left")
        tk.Frame(sec.body, bg=self.BORDER_COLOR, height=1).pack(fill="x", padx=14, pady=(8, 0))

        body = tk.Frame(sec.body, bg=self.SECTION_BG)
        body.pack(fill="both", expand=True, padx=14, pady=(10, 12))
        body_builder(body)

    def _build_export_settings_body(self, body):
        r1 = tk.Frame(body, bg=self.SECTION_BG)
        r1.pack(fill="x", pady=(0, 8))

        ttk.Label(r1, text="Format", style="SectionSub.TLabel").pack(side="left", padx=(0, 6))
        ttk.Combobox(r1, textvariable=self.format_var, values=["png", "dds"],
                     width=6, state="readonly").pack(side="left", padx=(0, 16))

        ttk.Label(r1, text="Mode", style="SectionSub.TLabel").pack(side="left", padx=(0, 6))
        ttk.Combobox(r1, textvariable=self.mode_var, values=["Auto", "Manual"],
                     width=8, state="readonly").pack(side="left", padx=(0, 18))

        LabeledToggle(r1, "Random rename", self.random_rename_var,
                      command=self._save_config, bg=self.SECTION_BG
                      ).pack(side="left", padx=(0, 16))
        LabeledToggle(r1, "📝 Log", self.enable_log_var,
                      command=self._save_config, bg=self.SECTION_BG
                      ).pack(side="left")

        r2 = tk.Frame(body, bg=self.SECTION_BG)
        r2.pack(fill="x", pady=(2, 0))
        ttk.Label(r2, text="Folder", style="SectionSub.TLabel").pack(side="left", padx=(0, 6))
        ttk.Entry(r2, textvariable=self.folder_var, width=40).pack(side="left", padx=(0, 8))
        RoundedButton(r2, "Browse…", self._browse_folder, kind="ghost",
                      bg=self.SECTION_BG).pack(side="left", padx=(0, 6))
        RoundedButton(r2, "📁 Open", self._open_folder, kind="ghost",
                      bg=self.SECTION_BG).pack(side="left")

    def _build_quick_actions_body(self, body):
        grid = tk.Frame(body, bg=self.SECTION_BG)
        grid.pack(fill="x")
        grid.grid_columnconfigure(0, weight=1, uniform="qa")
        grid.grid_columnconfigure(1, weight=1, uniform="qa")
        actions = [
            ("📄 Export Log", self._open_log),
            ("📝 Replace Log", self._open_replace_log),
            ("📂 Modified Files", self._open_modified),
            ("📋 Operations Log", self._open_operations_log),
            ("🐞 App Log", self._open_applog),
        ]
        for i, (label, cmd) in enumerate(actions):
            r, c = divmod(i, 2)
            RoundedButton(grid, label, cmd, kind="ghost", bg=self.SECTION_BG
                          ).grid(row=r, column=c, sticky="ew",
                                 padx=(0, 6) if c == 0 else (0, 0), pady=(0, 6) if r == 0 else (0, 0))

        if HAS_DND:
            dnd_txt = "🖱  Drag & Drop: ON"
            dnd_fg = self.MODIFIED_ACCENT
        else:
            dnd_txt = "🖱  Drag & Drop: OFF"
            dnd_fg = self.DANGER
        PillLabel(body, dnd_txt, fg=dnd_fg, outer=self.SECTION_BG,
                  font=("Segoe UI Semibold", 8), padx=10, pady=3).pack(anchor="w", pady=(10, 0))

    def _build_content(self):
        self.content_frame = ttk.Frame(self.root)
        self.content_frame.pack(fill="both", expand=True, padx=20, pady=(8, 12))

        self.split_view_frame = ttk.PanedWindow(self.content_frame, orient="vertical")

        top_frame = ttk.Frame(self.split_view_frame)
        self.split_view_frame.add(top_frame, weight=1)

        ttk.Label(top_frame, text="Loaded YTD Files", style="Heading.TLabel").pack(anchor="w")

        list_container = ttk.Frame(top_frame)
        list_container.pack(fill="both", expand=True, pady=(4, 0))

        self.ytd_list_canvas = tk.Canvas(list_container, bg=self.BG_COLOR,
                                         highlightthickness=0, height=130)
        list_scroll = ttk.Scrollbar(list_container, orient="vertical",
                                    command=self.ytd_list_canvas.yview)
        self.ytd_list_canvas.configure(yscrollcommand=list_scroll.set)
        list_scroll.pack(side="right", fill="y", padx=(6, 0))
        self.ytd_list_canvas.pack(side="left", fill="both", expand=True)

        self.ytd_list_frame = ttk.Frame(self.ytd_list_canvas)
        self._ytd_list_window = self.ytd_list_canvas.create_window(
            (0, 0), window=self.ytd_list_frame, anchor="nw")
        self.ytd_list_frame.bind(
            "<Configure>",
            lambda e: self.ytd_list_canvas.configure(
                scrollregion=self.ytd_list_canvas.bbox("all")))
        self.ytd_list_canvas.bind(
            "<Configure>",
            lambda e: self.ytd_list_canvas.itemconfig(self._ytd_list_window, width=e.width))

        self._make_ytd_drop_target(self.ytd_list_canvas)
        self._make_ytd_drop_target(self.ytd_list_frame)

        bottom_frame = ttk.Frame(self.split_view_frame)
        self.split_view_frame.add(bottom_frame, weight=3)

        gallery_header = ttk.Frame(bottom_frame)
        gallery_header.pack(fill="x", pady=(8, 0))

        self.gallery_label = ttk.Label(gallery_header,
                                       text="Select a YTD file to view textures",
                                       style="Heading.TLabel")
        self.gallery_label.pack(side="left", anchor="w")

        self.add_tex_button = RoundedButton(
            gallery_header, "➕  Add Texture", self._add_texture_to_current,
            kind="accent", font=("Segoe UI Semibold", 9),
            padx=14, pady=6, radius=9, bg=self.BG_COLOR)

        gal_container = ttk.Frame(bottom_frame)
        gal_container.pack(fill="both", expand=True)

        self.split_canvas = tk.Canvas(gal_container, bg=self.BG_COLOR,
                                      highlightthickness=0)
        v_scroll = ttk.Scrollbar(gal_container, orient="vertical",
                                 command=self.split_canvas.yview)
        self.split_canvas.configure(yscrollcommand=v_scroll.set)
        v_scroll.pack(side="right", fill="y", padx=(6, 0))
        self.split_canvas.pack(side="left", fill="both", expand=True)

        self.gallery_frame = ttk.Frame(self.split_canvas)
        self._gal_window = self.split_canvas.create_window(
            (0, 0), window=self.gallery_frame, anchor="nw")
        self.gallery_frame.bind(
            "<Configure>",
            lambda e: self.split_canvas.configure(
                scrollregion=self.split_canvas.bbox("all")))
        self.split_canvas.bind(
            "<Configure>",
            lambda e: self.split_canvas.itemconfig(self._gal_window, width=e.width))

        self.card_view_frame = ttk.Frame(self.content_frame)
        ttk.Label(self.card_view_frame, text="YTD Cards", style="Heading.TLabel").pack(anchor="w")
        card_container = ttk.Frame(self.card_view_frame)
        card_container.pack(fill="both", expand=True, pady=(4, 0))

        self.card_canvas = tk.Canvas(card_container, bg=self.BG_COLOR,
                                     highlightthickness=0)
        c_scroll = ttk.Scrollbar(card_container, orient="vertical",
                                 command=self.card_canvas.yview)
        self.card_canvas.configure(yscrollcommand=c_scroll.set)
        c_scroll.pack(side="right", fill="y", padx=(6, 0))
        self.card_canvas.pack(side="left", fill="both", expand=True)

        self.cards_frame = ttk.Frame(self.card_canvas)
        self._cards_window = self.card_canvas.create_window(
            (0, 0), window=self.cards_frame, anchor="nw")
        self.cards_frame.bind(
            "<Configure>",
            lambda e: self.card_canvas.configure(
                scrollregion=self.card_canvas.bbox("all")))
        self.card_canvas.bind(
            "<Configure>",
            lambda e: self.card_canvas.itemconfig(self._cards_window, width=e.width))

        self._make_ytd_drop_target(self.card_canvas)
        self._make_ytd_drop_target(self.cards_frame)

        self.split_view_frame.pack(fill="both", expand=True)
        self._render_ytd_list()

    # ---------- View switching ----------
    def _switch_view(self, mode):
        if mode == self.view_mode:
            return
        self.view_mode = mode
        self._update_view_button_colors()
        if mode == "split":
            self.card_view_frame.pack_forget()
            self.split_view_frame.pack(fill="both", expand=True)
            if self.current_ytd_index is not None:
                entry = self.ytd_entries[self.current_ytd_index]
                self._render_gallery_split(entry["textures"], entry)
            self._update_add_btn()
        else:
            self.split_view_frame.pack_forget()
            self.card_view_frame.pack(fill="both", expand=True)
            self._render_card_view()
        self.status.config(text=f"View: {mode.capitalize()}")

    # ---------- Drag and drop ----------
    def _make_ytd_drop_target(self, widget):
        if not HAS_DND: return
        try:
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", self._on_ytd_drop)
        except Exception as exc:
            log_app("WARN", f"Drop target setup failed: {exc}")

    def _make_texture_drop_target(self, widget, tex):
        if not HAS_DND: return
        try:
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", lambda e, t=tex: self._on_texture_drop(e, t))
        except Exception as exc:
            log_app("WARN", f"Texture drop setup failed: {exc}")

    def _parse_drop_files(self, data):
        try:
            raw = self.root.tk.splitlist(data)
        except Exception:
            raw = [data]
        return [Path(p) for p in raw if p]

    def _on_ytd_drop(self, event):
        files = self._parse_drop_files(event.data)
        ytds = [f for f in files if f.suffix.lower() == ".ytd"]
        if not ytds:
            self.status.config(text="⚠ Dropped files are not .ytd — ignored")
            return "break"
        self._start_ytd_loads(ytds)
        return "break"

    def _on_texture_drop(self, event, tex):
        if not self.edit_mode:
            self.status.config(text="⚠ Switch to Edit Mode to replace textures")
            return "break"
        files = self._parse_drop_files(event.data)
        images = [f for f in files if f.suffix.lower() in IMAGE_EXTS]
        if not images:
            self.status.config(text="⚠ Drop a .png/.dds/.bmp file onto a texture")
            return "break"
        src = images[0]
        if not src.exists():
            self.status.config(text=f"⚠ File not found: {src.name}")
            return "break"
        entry = self._find_entry_by_name(tex["ytd_name"])
        if not entry:
            self.status.config(text="⚠ Parent YTD not found")
            return "break"
        self._replace_texture(tex, source_file=src)
        return "break"

    # ---------- Mousewheel ----------
    def _on_mousewheel(self, event):
        w = event.widget
        while w is not None:
            if w is self.split_canvas and self.view_mode == "split":
                self.split_canvas.yview_scroll(int(-event.delta / 120), "units"); return "break"
            if w is self.ytd_list_canvas and self.view_mode == "split":
                self.ytd_list_canvas.yview_scroll(int(-event.delta / 120), "units"); return "break"
            if w is self.card_canvas and self.view_mode == "cards":
                self.card_canvas.yview_scroll(int(-event.delta / 120), "units"); return "break"
            w = getattr(w, "master", None)
        return None

    # ---------- Settings helpers ----------
    def _browse_folder(self):
        folder = filedialog.askdirectory(title="Select export folder",
            initialdir=self.folder_var.get() or str(Path.home()))
        if folder: self.folder_var.set(folder)

    def _open_folder(self):
        folder = Path(self.folder_var.get())
        if not folder.exists():
            try: folder.mkdir(parents=True, exist_ok=True)
            except Exception as exc: return messagebox.showerror("Cannot open", str(exc))
        self._open_path_in_explorer(folder)

    def _open_log(self):
        self._ensure_log_file(LOG_PATH); self._open_path_in_explorer(LOG_PATH)

    def _open_replace_log(self):
        self._ensure_log_file(REPLACE_LOG_PATH); self._open_path_in_explorer(REPLACE_LOG_PATH)

    def _open_operations_log(self):
        self._ensure_log_file(OPERATIONS_LOG_PATH); self._open_path_in_explorer(OPERATIONS_LOG_PATH)

    def _open_applog(self):
        self._ensure_log_file(APP_LOG_PATH); self._open_path_in_explorer(APP_LOG_PATH)

    def _open_modified(self):
        try: MODIFIED_DIR.mkdir(parents=True, exist_ok=True)
        except Exception as exc: return messagebox.showerror("Cannot open", str(exc))
        self._open_path_in_explorer(MODIFIED_DIR)

    def _ensure_log_file(self, path):
        if not path.exists():
            try: path.touch()
            except Exception as exc: messagebox.showerror("Log", str(exc))

    def _open_path_in_explorer(self, path):
        try:
            if sys.platform == "win32": os.startfile(str(path))
            elif sys.platform == "darwin": subprocess.Popen(["open", str(path)])
            else: subprocess.Popen(["xdg-open", str(path)])
        except Exception as exc:
            log_exception(f"open_path({path})")
            messagebox.showerror("Cannot open", str(exc))

    # ---------- YTD list ----------
    def _render_ytd_list(self):
        for w in self.ytd_list_frame.winfo_children(): w.destroy()

        if not self.ytd_entries:
            zone = RoundedFrame(self.ytd_list_frame, fill=self.SECTION_BG, outer=self.BG_COLOR,
                                border=self.BORDER_HI, radius=14)
            zone.pack(fill="x", pady=4, padx=2)
            tk.Label(zone.body, text="📥", bg=self.SECTION_BG, fg=self.ACCENT,
                     font=("Segoe UI", 24)).pack(pady=(16, 2))
            tk.Label(zone.body, text="Drop .ytd files here or use 'Choose YTD Files'",
                     bg=self.SECTION_BG, fg=self.SUBTEXT, font=("Segoe UI", 10)).pack(pady=(0, 18))
            return

        for idx, entry in enumerate(self.ytd_entries):
            is_selected = (idx == self.current_ytd_index)
            row_bg = self.CARD_HI if is_selected else self.CARD_BG

            wrap = RoundedFrame(self.ytd_list_frame, fill=row_bg, outer=self.BG_COLOR,
                                border=self.ACCENT if is_selected else self.BORDER_COLOR, radius=11)
            wrap.pack(fill="x", pady=3, padx=2)
            wrap.hover_border(self.ACCENT if is_selected else self.BORDER_COLOR,
                              self.ACCENT_HOVER if is_selected else self.BORDER_HI)
            row = wrap.body

            # Left: status pill if modified
            if entry["is_modified"]:
                PillLabel(row, "✓", fg=self.ON_ACCENT, fill=self.MODIFIED_ACCENT, outer=row_bg,
                          font=("Segoe UI", 10, "bold"), padx=9, pady=2
                          ).pack(side="left", padx=(8, 0), pady=6)

            clickables = []

            # Right side: rename button (only in Edit Mode)
            if self.edit_mode:
                RoundedButton(row, "📝  Rename", lambda e=entry: self._rename_ytd(e),
                              kind="ghost", font=("Segoe UI", 9),
                              padx=10, pady=4, radius=7, bg=row_bg
                              ).pack(side="right", padx=(0, 6), pady=6)

            if entry["is_modified"]:
                p = PillLabel(row, "MODIFIED", fg=self.MODIFIED_ACCENT, outer=row_bg)
                p.pack(side="right", padx=(0, 8))
                clickables.append(p)

            p = PillLabel(row, f"{len(entry['textures'])} textures", fg=self.SUBTEXT,
                          fill=mix(row_bg, "#ffffff", 0.07), outer=row_bg,
                          font=("Segoe UI", 8), padx=10)
            p.pack(side="right", padx=(0, 10))
            clickables.append(p)

            name_lbl = tk.Label(row, text=entry["name"], bg=row_bg, fg=self.TEXT_COLOR,
                                font=("Segoe UI Semibold", 10), anchor="w",
                                cursor="hand2", padx=10, pady=7)
            name_lbl.pack(side="left", fill="x", expand=True)
            name_lbl.bind("<Button-1>", lambda e, i=idx: self._select_ytd(i))
            wrap.bind_surface("<Button-1>", lambda e, i=idx: self._select_ytd(i))
            for p in clickables:
                p.bind("<Button-1>", lambda e, i=idx: self._select_ytd(i))
            wrap.set_cursor("hand2")

    def _select_ytd(self, idx):
        if idx < 0 or idx >= len(self.ytd_entries): return
        self.current_ytd_index = idx
        self._render_ytd_list()
        entry = self.ytd_entries[idx]
        suffix = "  [MODIFIED]" if entry["is_modified"] else ""
        self.gallery_label.config(
            text=f"Textures in  {entry['name']}  ({len(entry['textures'])}){suffix}")
        self._render_gallery_split(entry["textures"], entry)
        self._update_add_btn()

    def _auto_select_first(self):
        if self.ytd_entries and self.current_ytd_index is None:
            self._select_ytd(0)
        elif self.current_ytd_index is not None and self.current_ytd_index < len(self.ytd_entries):
            entry = self.ytd_entries[self.current_ytd_index]
            self._render_gallery_split(entry["textures"], entry)
            self._update_add_btn()

    def _find_entry_by_name(self, ytd_name):
        for entry in self.ytd_entries:
            if entry["name"] == ytd_name: return entry
        return None

    # ---------- Load ----------
    def choose_files(self):
        paths = filedialog.askopenfilenames(
            title="Select GTA V .ytd files",
            filetypes=[("YTD Texture Dictionary", "*.ytd"), ("All Files", "*.*")])
        if not paths:
            return
        self._start_ytd_loads([Path(path) for path in paths])

    def _start_ytd_loads(self, paths):
        """Queue YTD files for sequential background extraction/decoding."""
        if self._closing:
            return

        known = {str(Path(e["path"]).resolve()).casefold() for e in self.ytd_entries}
        known.update(str(Path(p).resolve()).casefold() for p in self._pending_ytd_paths)
        known.update(self._active_ytd_paths)

        new_paths = []
        for raw_path in paths:
            path = Path(raw_path)
            try:
                key = str(path.resolve()).casefold()
            except OSError:
                key = str(path).casefold()
            if path.suffix.lower() != ".ytd" or not path.is_file() or key in known:
                continue
            known.add(key)
            new_paths.append(path)

        if not new_paths:
            if not self._loading_ytd:
                self.status.config(text="⚠ No new YTD files to load")
            return

        if self._background_job_active or self._loading_ytd:
            self._pending_ytd_paths.extend(new_paths)
            self.status.config(text=f"Queued {len(new_paths)} YTD file(s) until the current operation finishes...")
            return

        self._loading_ytd = True
        self._active_ytd_paths = {str(path.resolve()).casefold() for path in new_paths}
        self._load_progress = ProgressDialog(
            self.root, "Loading YTD", f"Preparing {len(new_paths)} YTD file(s)...", modal=False)
        self.status.config(text="Loading YTD files in background...")

        def worker():
            loaded_entries = []
            successful_temp_dirs = []
            errors = []
            total_paths = max(1, len(new_paths))
            try:
                for path_index, path in enumerate(new_paths):
                    tmp = None
                    try:
                        self._load_queue.put(("progress", (
                            f"Extracting {path.name}...",
                            int(5 + 85 * path_index / total_paths))))
                        tmp = tempfile.mkdtemp(prefix="ytd_", dir=str(APP_DIR))
                        extract_dict(str(path), tmp)

                        dds_files = sorted(Path(tmp).glob("*.dds"))
                        textures = []
                        total_dds = max(1, len(dds_files))
                        for i, dds_file in enumerate(dds_files):
                            try:
                                tex_obj = Texture.from_dds(str(dds_file))
                                pil = tex_obj.to_pil()
                                thumb = make_thumbnail_image(pil, self.PREVIEW_SIZE)
                                info = read_dds_info(dds_file)
                                textures.append({
                                    "name": dds_file.stem,
                                    "dds_path": dds_file,
                                    "pil_image": None,
                                    "source_pil": None,
                                    "preview_image": thumb,
                                    "_lazy_original_dds": True,
                                    "_viewer_image_temporary": False,
                                    "source_path": None,
                                    "info": info.copy(),
                                    "original_info": info.copy(),
                                    "format_override": None,
                                    "mip_levels_override": None,
                                    "resolution_override": None,
                                    "ytd_name": path.name,
                                    "ytd_path": path,
                                    "replaced": False,
                                    "is_new": False,
                                    "modified_dds_path": None,
                                })
                                # Retain only the preview; full-size pixels are loaded on demand.
                                try:
                                    pil.close()
                                except Exception:
                                    pass
                                del pil, tex_obj
                            except Exception as exc:
                                log_app("WARN", f"Texture read fail {dds_file.name}: {exc}")

                            if i % 4 == 0 or i + 1 == len(dds_files):
                                fraction = (i + 1) / total_dds
                                pct = int(5 + 85 * (path_index + fraction) / total_paths)
                                self._load_queue.put(("progress", (
                                    f"Loading {path.name}: {i + 1}/{len(dds_files)} textures...", pct)))

                        if not textures:
                            raise RuntimeError(f"No readable DDS textures found in {path.name}.")

                        loaded_entries.append({
                            "name": path.name,
                            "path": path,
                            "textures": textures,
                            "is_modified": False,
                        })
                        successful_temp_dirs.append(tmp)
                        tmp = None
                    except Exception as exc:
                        errors.append((path.name, str(exc)))
                        log_exception(f"Load YTD failed: {path.name}")
                    finally:
                        if tmp:
                            shutil.rmtree(tmp, ignore_errors=True)

                # If the window is already closing, do not leave extracted temp folders behind.
                if self._closing:
                    for temp_dir in successful_temp_dirs:
                        shutil.rmtree(temp_dir, ignore_errors=True)
                    successful_temp_dirs.clear()
                    loaded_entries.clear()
                self._load_queue.put(("done", (loaded_entries, successful_temp_dirs, errors)))
            except Exception as exc:
                for temp_dir in successful_temp_dirs:
                    shutil.rmtree(temp_dir, ignore_errors=True)
                self._load_queue.put(("fatal", (str(exc), errors)))

        self._load_thread = threading.Thread(
            target=worker, name="YTD-Loader", daemon=True)
        self._load_thread.start()
        self._poll_ytd_load_queue()

    def _poll_ytd_load_queue(self):
        """Drain worker messages on the Tk main thread."""
        if self._closing:
            return
        try:
            while True:
                kind, payload = self._load_queue.get_nowait()
                if kind == "progress":
                    if self._load_progress:
                        self._load_progress.update_status(payload[0], payload[1])
                elif kind == "done":
                    entries, temp_dirs, errors = payload
                    self._loading_ytd = False
                    self._load_thread = None
                    self._active_ytd_paths.clear()
                    if self._load_progress:
                        self._load_progress.update_status("Finalizing gallery...", 98)
                        self._load_progress.close()
                        self._load_progress = None
                    self._temp_dirs.extend(temp_dirs)
                    existing = {str(Path(e["path"]).resolve()).casefold()
                                for e in self.ytd_entries}
                    for entry in entries:
                        key = str(Path(entry["path"]).resolve()).casefold()
                        if key not in existing:
                            self.ytd_entries.append(entry)
                            existing.add(key)
                    self._render_ytd_list()
                    self._auto_select_first()
                    if self.view_mode == "cards":
                        self._render_card_view()
                    if entries:
                        self.status.config(text=f"✅ Loaded {len(entries)} YTD file(s)")
                    elif errors:
                        self.status.config(text="⚠ No YTD files could be loaded")
                    if errors:
                        detail = "\n".join(f"• {name}: {error}" for name, error in errors[:5])
                        if len(errors) > 5:
                            detail += f"\n...and {len(errors) - 5} more error(s)."
                        messagebox.showwarning("Some YTD files could not be loaded", detail,
                                               parent=self.root)
                    pending = self._pending_ytd_paths
                    self._pending_ytd_paths = []
                    if pending:
                        self._start_ytd_loads(pending)
                    return
                elif kind == "fatal":
                    message, errors = payload
                    self._loading_ytd = False
                    self._load_thread = None
                    self._active_ytd_paths.clear()
                    if self._load_progress:
                        self._load_progress.close()
                        self._load_progress = None
                    log_app("ERROR", f"Background YTD loader failed: {message}")
                    messagebox.showerror("Load failed", message, parent=self.root)
                    pending = self._pending_ytd_paths
                    self._pending_ytd_paths = []
                    if pending:
                        self._start_ytd_loads(pending)
                    return
        except queue.Empty:
            pass
        self._load_poll_id = self.root.after(40, self._poll_ytd_load_queue)

    def _load_ytd(self, path):
        """Backward-compatible entry point used by older internal callbacks."""
        self._start_ytd_loads([Path(path)])

    # ---------- Galleries ----------
    def _cancel_gallery_render(self):
        self._gallery_generation += 1
        if self._gallery_render_after_id is not None:
            try:
                self.root.after_cancel(self._gallery_render_after_id)
            except tk.TclError:
                pass
            self._gallery_render_after_id = None
        return self._gallery_generation

    def _schedule_gallery_items(self, tasks, compact=False, generation=None):
        """Create texture cards in small UI-thread batches instead of one long callback."""
        if generation is None:
            generation = self._gallery_generation
        total = len(tasks)
        if not total:
            return
        cols = 5 if compact else 4

        def render_batch(start=0):
            self._gallery_render_after_id = None
            if self._closing or generation != self._gallery_generation:
                return
            stop = min(total, start + self._gallery_batch_size)
            for parent, tex, entry, row, col in tasks[start:stop]:
                try:
                    if not parent.winfo_exists():
                        continue
                    card = self._make_texture_card(parent, tex, entry, compact=compact)
                    card.grid(row=row, column=col, padx=6 if compact else 8,
                              pady=6 if compact else 8, sticky="nsew")
                    parent.columnconfigure(col, weight=1)
                except tk.TclError:
                    continue
            if stop < total:
                self._gallery_render_after_id = self.root.after(
                    1, lambda next_start=stop: render_batch(next_start))

        self._gallery_render_after_id = self.root.after(1, render_batch)

    def _render_gallery_split(self, textures, entry):
        generation = self._cancel_gallery_render()
        for child in self.gallery_frame.winfo_children():
            child.destroy()
        self._photo_refs.clear()
        tasks = []
        for i, tex in enumerate(textures):
            row, col = divmod(i, 4)
            tasks.append((self.gallery_frame, tex, entry, row, col))
        self._schedule_gallery_items(tasks, compact=False, generation=generation)

    def _render_card_view(self):
        generation = self._cancel_gallery_render()
        for child in self.cards_frame.winfo_children():
            child.destroy()
        self._photo_refs.clear()

        if not self.ytd_entries:
            empty = tk.Frame(self.cards_frame, bg=self.BG_COLOR)
            empty.pack(fill="x", pady=50)
            tk.Label(empty, text="🗂", bg=self.BG_COLOR, fg=self.BORDER_HI,
                     font=("Segoe UI", 44)).pack()
            tk.Label(empty, text="No YTD files loaded", bg=self.BG_COLOR,
                     fg=self.TEXT_COLOR, font=("Segoe UI Semibold", 13)).pack(pady=(8, 2))
            return

        tasks = []
        for entry in self.ytd_entries:
            tasks.extend(self._make_ytd_card(entry))
        self._schedule_gallery_items(tasks, compact=True, generation=generation)

    def _make_ytd_card(self, entry):
        wrap = RoundedFrame(self.cards_frame, fill=self.CARD_BG, outer=self.BG_COLOR,
                            border=self.BORDER_COLOR, radius=16)
        wrap.pack(fill="x", pady=(0, 14), padx=2)
        card = wrap.body

        header = tk.Frame(card, bg=self.CARD_BG)
        header.pack(fill="x", padx=6, pady=(4, 0))

        if entry["is_modified"]:
            PillLabel(header, "✓", fg=self.ON_ACCENT, fill=self.MODIFIED_ACCENT, outer=self.CARD_BG,
                      font=("Segoe UI", 11, "bold"), padx=10, pady=3
                      ).pack(side="left", padx=(6, 0), pady=6)

        tk.Label(header, text=f"📦  {entry['name']}", bg=self.CARD_BG,
                 fg=self.TEXT_COLOR, font=("Segoe UI Semibold", 12), anchor="w", padx=12, pady=10).pack(side="left")

        # Right side: Rename (only in Edit Mode)
        if self.edit_mode:
            RoundedButton(header, "📝  Rename", lambda e=entry: self._rename_ytd(e),
                          kind="ghost", font=("Segoe UI Semibold", 9),
                          padx=10, pady=4, radius=8, bg=self.CARD_BG
                          ).pack(side="right", padx=(0, 6))

        if entry["is_modified"]:
            PillLabel(header, "MODIFIED", fg=self.MODIFIED_ACCENT, outer=self.CARD_BG
                      ).pack(side="right", padx=(0, 8))

        PillLabel(header, f"{len(entry['textures'])} textures", fg=self.SUBTEXT,
                  fill=mix(self.CARD_BG, "#ffffff", 0.07), outer=self.CARD_BG,
                  font=("Segoe UI", 8), padx=10).pack(side="right", padx=(0, 8))

        if self.edit_mode:
            RoundedButton(header, "➕ Add", lambda e=entry: self._add_texture(e),
                          kind="accent", font=("Segoe UI Semibold", 8),
                          padx=10, pady=4, radius=8, bg=self.CARD_BG
                          ).pack(side="right", padx=(0, 6))

        tk.Frame(card, bg=self.BORDER_COLOR, height=1).pack(fill="x", padx=10)

        body = tk.Frame(card, bg=self.CARD_BG, padx=8, pady=10)
        body.pack(fill="both", expand=True)

        tasks = []
        for i, tex in enumerate(entry["textures"]):
            row, col = divmod(i, 5)
            tasks.append((body, tex, entry, row, col))
        return tasks

    def _get_preview_photo(self, tex, max_size, outer, radius=10, cell=8):
        token = tex.setdefault("_preview_cache_token", object())
        key = (token, tuple(max_size), outer, int(radius), int(cell), "#15151f", "#1d1d2b")
        cached = self._preview_photo_cache.get(key)
        if cached is not None:
            self._preview_photo_cache.move_to_end(key)
            self._preview_cache_hits += 1
            return cached[0]

        self._preview_cache_misses += 1
        wants_large = (max_size[0] > self.PREVIEW_SIZE[0] or
                       max_size[1] > self.PREVIEW_SIZE[1])
        preview_source = tex.get("pil_image") if wants_large else tex.get("preview_image")
        if preview_source is None:
            preview_source = tex.get("pil_image")
            if preview_source is None:
                preview_source = tex.get("preview_image")
        if preview_source is None:
            raise RuntimeError(f"Texture pixels are not loaded for {tex.get('name', 'texture')}")
        preview = render_preview(preview_source, max_size, outer=outer,
                                 radius=radius, cell=cell)
        photo = ImageTk.PhotoImage(preview, master=self.root)
        size_bytes = max(1, photo.width()) * max(1, photo.height()) * 4
        if size_bytes <= self._preview_photo_cache_limit:
            self._preview_photo_cache[key] = (photo, size_bytes)
            self._preview_photo_cache_bytes += size_bytes
            while (self._preview_photo_cache and
                   (self._preview_photo_cache_bytes > self._preview_photo_cache_limit or
                    len(self._preview_photo_cache) > self._preview_photo_cache_max_entries)):
                _, (_, old_size) = self._preview_photo_cache.popitem(last=False)
                self._preview_photo_cache_bytes = max(0, self._preview_photo_cache_bytes - old_size)
        return photo

    def _invalidate_preview_cache(self, tex):
        token = tex.get("_preview_cache_token")
        if token is not None:
            stale = [key for key in self._preview_photo_cache if key[0] is token]
            for key in stale:
                _, size_bytes = self._preview_photo_cache.pop(key)
                self._preview_photo_cache_bytes = max(0, self._preview_photo_cache_bytes - size_bytes)
        tex["_preview_cache_token"] = object()

    # ---------- Texture card ----------
    def _make_texture_card(self, parent, tex, entry, compact=False):
        preview_size = self.COMPACT_PREVIEW_SIZE if compact else self.PREVIEW_SIZE
        font_name = ("Segoe UI Semibold", 9) if compact else ("Segoe UI Semibold", 10)
        pad = 8 if compact else 10
        can_edit = self.edit_mode

        fill = self.CARD_ALT if compact else self.CARD_BG
        outer = widget_bg(parent, self.BG_COLOR)
        border = (mix(self.BORDER_COLOR, self.MODIFIED_ACCENT, 0.45)
                  if tex.get("replaced") else self.BORDER_COLOR)

        wrap = RoundedFrame(parent, fill=fill, outer=outer, border=border,
                            radius=11 if compact else 14)
        wrap.hover_border(border, self.ACCENT)
        card = wrap.body
        card.configure(padx=pad, pady=pad)

        photo = self._get_preview_photo(
            tex, preview_size, outer=fill, radius=8 if compact else 10)
        tk.Label(card, image=photo, bg=fill, bd=0).pack()

        tk.Label(card, text=tex["name"], bg=fill, fg=self.TEXT_COLOR,
                 font=font_name, wraplength=preview_size[0], justify="center").pack(pady=(8, 0))

        info = tex.get("info", {})
        PillLabel(card, str(info.get("format", "?")), fg=self.ACCENT, outer=fill
                  ).pack(pady=(6, 0))
        tk.Label(card, text=f"{info.get('width', '?')}×{info.get('height', '?')}  ·  Mip: {info.get('mip_count', '?')}",
                 bg=fill, fg=self.SUBTEXT, font=("Segoe UI", 8), justify="center",
                 wraplength=preview_size[0] + 20).pack(pady=(3, 2))

        if tex.get("is_new"):
            PillLabel(card, "● ADDED", fg=Theme.PINK, outer=fill).pack(pady=(2, 2))
        elif tex.get("replaced"):
            PillLabel(card, "● REPLACED", fg=self.MODIFIED_ACCENT, outer=fill).pack(pady=(2, 2))

        btn_frame = tk.Frame(card, bg=fill)
        btn_frame.pack(pady=(6, 0))

        def icon_btn(parent_, text, kind, cmd):
            return RoundedButton(parent_, text, cmd, kind=kind, font=("Segoe UI", 10),
                                 width=30, height=26, radius=8, bg=fill)

        def text_btn(parent_, text, kind, cmd):
            return RoundedButton(parent_, text, cmd, kind=kind, padx=10, pady=5, radius=9, bg=fill)

        if compact:
            if can_edit:
                row1 = tk.Frame(btn_frame, bg=fill); row1.pack()
                icon_btn(row1, "⬇", "accent",
                         lambda t=tex: self._export_texture(t)).pack(side="left", padx=2)
                icon_btn(row1, "🔄", "replace",
                         lambda t=tex: self._replace_texture(t)).pack(side="left", padx=2)
                icon_btn(row1, "⚙", "ghost",
                         lambda t=tex: self._edit_texture_options(t)).pack(side="left", padx=2)
                row2 = tk.Frame(btn_frame, bg=fill); row2.pack()
                icon_btn(row2, "👁", "ghost",
                         lambda t=tex: self._show_texture_viewer(t, entry)).pack(side="left", padx=2)
                icon_btn(row2, "📝", "ghost",
                         lambda t=tex: self._rename_texture(t, entry)).pack(side="left", padx=2)
                icon_btn(row2, "🗑", "danger",
                         lambda t=tex: self._delete_texture(t, entry)).pack(side="left", padx=2)
            else:
                row = tk.Frame(btn_frame, bg=fill); row.pack()
                icon_btn(row, "⬇", "ghost",
                         lambda t=tex: self._export_texture(t)).pack(side="left", padx=2)
                icon_btn(row, "👁", "ghost",
                         lambda t=tex: self._show_texture_viewer(t, entry)).pack(side="left", padx=2)
        else:
            btn_frame.grid_columnconfigure(0, weight=1, uniform="tb")
            btn_frame.grid_columnconfigure(1, weight=1, uniform="tb")
            if can_edit:
                text_btn(btn_frame, "⬇ Export", "accent",
                         lambda t=tex: self._export_texture(t)).grid(
                            row=0, column=0, padx=3, pady=3, sticky="ew")
                text_btn(btn_frame, "🔄 Replace", "replace",
                         lambda t=tex: self._replace_texture(t)).grid(
                            row=0, column=1, padx=3, pady=3, sticky="ew")
                text_btn(btn_frame, "⚙ Options", "ghost",
                         lambda t=tex: self._edit_texture_options(t)).grid(
                            row=1, column=0, padx=3, pady=3, sticky="ew")
                text_btn(btn_frame, "👁 View", "ghost",
                         lambda t=tex: self._show_texture_viewer(t, entry)).grid(
                            row=1, column=1, padx=3, pady=3, sticky="ew")
                text_btn(btn_frame, "📝 Rename", "ghost",
                         lambda t=tex: self._rename_texture(t, entry)).grid(
                            row=2, column=0, padx=3, pady=3, sticky="ew")
                text_btn(btn_frame, "🗑 Delete", "danger",
                         lambda t=tex: self._delete_texture(t, entry)).grid(
                            row=2, column=1, padx=3, pady=3, sticky="ew")
            else:
                text_btn(btn_frame, "⬇ Export", "ghost",
                         lambda t=tex: self._export_texture(t)).grid(
                            row=0, column=0, padx=3, pady=3, sticky="ew")
                text_btn(btn_frame, "👁 View", "ghost",
                         lambda t=tex: self._show_texture_viewer(t, entry)).grid(
                            row=0, column=1, padx=3, pady=3, sticky="ew")

        self._make_texture_drop_target(wrap, tex)
        self._make_texture_drop_target(card, tex)
        return wrap

    # ---------- Viewer ----------
    def _show_texture_viewer(self, tex, entry):
        if tex["name"] in self._open_viewers:
            self._open_viewers[tex["name"]].lift()
            return

        if tex.get("pil_image") is None:
            dds_path = Path(tex.get("modified_dds_path") or tex["dds_path"])

            def work(update):
                update("Decoding full-resolution texture...", 45)
                image = Texture.from_dds(str(dds_path)).to_pil()
                update("Preparing texture viewer...", 90)
                return image

            def loaded(result):
                tex["pil_image"] = result
                tex["_viewer_image_temporary"] = True
                self._show_texture_viewer(tex, entry)

            self._run_background_job(
                "Loading Texture Viewer", f"Loading '{tex['name']}'...",
                work, loaded, error_title="Texture viewer failed")
            return

        win = tk.Toplevel(self.root)
        win.title(f"👁 Texture Viewer — {tex['name']}")
        win.configure(bg=self.BG_COLOR)
        win.transient(self.root)
        center_window(win, 1000, 660)

        def refresh_ui():
            for child in win.winfo_children(): child.destroy()

            main = tk.Frame(win, bg=self.BG_COLOR)
            main.pack(fill="both", expand=True, padx=14, pady=14)

            left = RoundedFrame(main, fill=self.CARD_BG_DARKER, outer=self.BG_COLOR,
                                border=self.BORDER_COLOR, radius=16)
            left.pack(side="left", fill="both", expand=True, padx=(0, 8))

            photo = self._get_preview_photo(
                tex, (440, 500), outer=self.CARD_BG_DARKER, radius=12, cell=10)
            img_lbl = tk.Label(left.body, image=photo, bg=self.CARD_BG_DARKER, bd=0)
            img_lbl.image = photo
            img_lbl.pack(expand=True, pady=(16, 8))

            PillLabel(left.body, f"{tex['pil_image'].size[0]} × {tex['pil_image'].size[1]}",
                      fg=self.SUBTEXT, outer=self.CARD_BG_DARKER, font=("Segoe UI", 9),
                      padx=12, pady=3).pack(pady=(0, 16))

            right_wrap = RoundedFrame(main, fill=self.CARD_BG, outer=self.BG_COLOR,
                                      border=self.BORDER_COLOR, radius=16)
            right_wrap.pack(side="left", fill="both", expand=True, padx=(8, 0))
            right = right_wrap.body

            tk.Label(right, text=f"📄 {tex['name']}", bg=self.CARD_BG, fg=self.TEXT_COLOR,
                     font=("Segoe UI Semibold", 14), anchor="w", padx=14, pady=12).pack(fill="x")
            tk.Frame(right, bg=self.BORDER_COLOR, height=1).pack(fill="x", padx=8)

            btn_bar = tk.Frame(right, bg=self.CARD_BG)
            btn_bar.pack(fill="x", side="bottom", padx=8, pady=8)
            tk.Frame(right, bg=self.BORDER_COLOR, height=1).pack(fill="x", side="bottom", padx=8)

            def vbtn(text, kind, cmd):
                return RoundedButton(btn_bar, text, cmd, kind=kind, font=("Segoe UI Semibold", 9),
                                     padx=14, pady=7, radius=10, bg=self.CARD_BG)

            vbtn("⬇ Export", "accent", lambda: self._export_texture(tex)).pack(side="left", padx=3)
            if entry and self.edit_mode:
                vbtn("🔄 Replace", "replace", lambda: self._replace_texture(tex)).pack(side="left", padx=3)
                vbtn("⚙ Options", "ghost", lambda: self._edit_texture_options(tex)).pack(side="left", padx=3)
                vbtn("📝 Rename", "ghost", lambda: self._rename_texture(tex, entry)).pack(side="left", padx=3)
                vbtn("🗑 Delete", "danger", lambda: self._delete_texture(tex, entry)).pack(side="left", padx=3)
            vbtn("Close", "ghost", win.destroy).pack(side="right", padx=3)

            info_canvas = tk.Canvas(right, bg=self.CARD_BG, highlightthickness=0)
            info_scroll = ttk.Scrollbar(right, orient="vertical", command=info_canvas.yview,
                                        style="Card.Vertical.TScrollbar")
            info_canvas.configure(yscrollcommand=info_scroll.set)
            info_scroll.pack(side="right", fill="y")
            info_canvas.pack(side="left", fill="both", expand=True)

            info_body = tk.Frame(info_canvas, bg=self.CARD_BG, padx=14, pady=12)
            info_win = info_canvas.create_window((0, 0), window=info_body, anchor="nw")
            info_body.bind("<Configure>", lambda e: info_canvas.configure(scrollregion=info_canvas.bbox("all")))
            info_canvas.bind("<Configure>", lambda e: info_canvas.itemconfig(info_win, width=e.width))

            info = tex.get("info", {})
            original = tex.get("original_info", {})
            is_modified = bool(entry and entry.get("is_modified"))

            if tex.get("is_new"): status_text, status_color = "● NEW", Theme.PINK
            elif tex.get("replaced"): status_text, status_color = "● REPLACED", self.MODIFIED_ACCENT
            elif is_modified: status_text, status_color = "● MODIFIED (editable)", self.REPLACE_ACCENT
            else: status_text, status_color = "● ORIGINAL", self.SUBTEXT

            PillLabel(info_body, status_text, fg=status_color, outer=self.CARD_BG,
                      font=("Segoe UI Semibold", 9), padx=12, pady=3).pack(anchor="w", pady=(0, 12))

            def _add_row(label, value):
                row = tk.Frame(info_body, bg=self.CARD_BG)
                row.pack(fill="x", pady=4)
                tk.Label(row, text=label, bg=self.CARD_BG, fg=self.SUBTEXT,
                         font=("Segoe UI", 9, "bold"), width=16, anchor="nw").pack(side="left", anchor="n")
                tk.Label(row, text=str(value), bg=self.CARD_BG, fg=self.TEXT_COLOR,
                         font=("Segoe UI", 9), anchor="w", justify="left",
                         wraplength=320).pack(side="left", fill="x", expand=True)

            _add_row("Format:", info.get("format", "?"))
            _add_row("Resolution:", f"{info.get('width', '?')} × {info.get('height', '?')}")
            _add_row("Mip Levels:", info.get("mip_count", "?"))
            if tex.get("replaced"):
                _add_row("Orig Format:", original.get("format", "?"))
                _add_row("Orig Res:", f"{original.get('width', '?')} × {original.get('height', '?')}")
                _add_row("Orig Mip:", original.get("mip_count", "?"))
            _add_row("Source YTD:", tex.get("ytd_name", "?"))
            _add_row("YTD File:", str(entry["path"] if entry else "?"))
            if tex.get("source_path"): _add_row("Source Image:", tex["source_path"])
            if tex.get("modified_dds_path"): _add_row("Modified DDS:", str(tex["modified_dds_path"]))

            def _on_wheel(event):
                info_canvas.yview_scroll(int(-event.delta / 120), "units")
                return "break"
            def _bind_wheel(_event=None): info_canvas.bind_all("<MouseWheel>", _on_wheel)
            def _unbind_wheel(_event=None):
                info_canvas.unbind_all("<MouseWheel>")
                try: self.root.bind_all("<MouseWheel>", self._on_mousewheel)
                except: pass

            info_canvas.bind("<Enter>", _bind_wheel)
            info_canvas.bind("<Leave>", _unbind_wheel)
            win.bind("<Destroy>", _unbind_wheel, add="+")

        refresh_ui()
        self._open_viewers[tex["name"]] = win

        def _on_viewer_destroy(event):
            if event.widget is not win:
                return
            self._open_viewers.pop(tex["name"], None)
            if tex.get("_viewer_image_temporary"):
                tex["pil_image"] = None
                tex["_viewer_image_temporary"] = False

        win.bind("<Destroy>", _on_viewer_destroy, add="+")

    # ---------- Background job runner ----------
    def _run_background_job(self, title, message, worker, on_success,
                            error_title="Operation failed"):
        """Run file/texture work on one worker; all Tk updates stay on the UI thread."""
        if self._closing:
            return False
        if self._background_job_active or self._loading_ytd:
            messagebox.showwarning(
                "Operation in progress",
                "Another file or texture operation is already running. Please let it finish.",
                parent=self.root)
            return False

        messages = queue.Queue()
        self._background_job_active = True
        self._background_job_progress = ProgressDialog(
            self.root, title, message, modal=True)
        self.status.config(text=message)

        def report_status(text, percent=None):
            messages.put(("progress", (text, percent)))

        def run_worker():
            try:
                result = worker(report_status)
                messages.put(("done", result))
            except Exception as exc:
                messages.put(("error", (str(exc), traceback.format_exc())))

        def finish_dialog():
            if self._background_job_progress is not None:
                try:
                    self._background_job_progress.close()
                except Exception:
                    pass
                self._background_job_progress = None
            self._background_job_active = False
            self._background_job_thread = None
            self._background_job_poll_id = None

        def poll():
            if self._closing:
                return
            try:
                while True:
                    kind, payload = messages.get_nowait()
                    if kind == "progress":
                        if self._background_job_progress is not None:
                            self._background_job_progress.update_status(payload[0], payload[1])
                    elif kind == "done":
                        finish_dialog()
                        try:
                            on_success(payload)
                        except Exception:
                            log_exception(f"{title}: completion callback failed")
                            messagebox.showerror(
                                error_title,
                                "The operation finished, but updating the interface failed. "
                                "Check applog.log for details.", parent=self.root)
                        if self._pending_ytd_paths and not self._closing:
                            pending = self._pending_ytd_paths
                            self._pending_ytd_paths = []
                            self.root.after_idle(lambda items=pending: self._start_ytd_loads(items))
                        return
                    elif kind == "error":
                        detail, formatted_traceback = payload
                        finish_dialog()
                        log_app("ERROR", f"{title}: {detail}\n{formatted_traceback}")
                        messagebox.showerror(error_title, detail, parent=self.root)
                        self.status.config(text=f"⚠ {error_title}: {detail}")
                        if self._pending_ytd_paths and not self._closing:
                            pending = self._pending_ytd_paths
                            self._pending_ytd_paths = []
                            self.root.after_idle(lambda items=pending: self._start_ytd_loads(items))
                        return
            except queue.Empty:
                pass
            self._background_job_poll_id = self.root.after(40, poll)

        self._background_job_thread = threading.Thread(
            target=run_worker, name="YTD-Background-Job", daemon=True)
        self._background_job_thread.start()
        self._background_job_poll_id = self.root.after(40, poll)
        return True

    # ---------- Export ----------
    def _resolve_dest(self, folder, basename, ext):
        dest = folder / f"{basename}{ext}"
        if not self.random_rename_var.get(): return dest
        while dest.exists():
            suffix = "".join(random.choices("0123456789abcdef", k=6))
            dest = folder / f"{basename}_{suffix}{ext}"
        return dest

    def _export_texture(self, tex):
        mode = self.mode_var.get().lower()
        fmt = self.format_var.get().lower()
        ext = f".{fmt}"

        if mode == "manual":
            filetypes = ([ ("PNG Image", "*.png"), ("DDS Texture", "*.dds") ] if fmt == "png"
                         else [("DDS Texture", "*.dds"), ("PNG Image", "*.png")])
            dest_str = filedialog.asksaveasfilename(
                title=f"Export {tex['name']} ({fmt.upper()})", initialfile=f"{tex['name']}{ext}",
                defaultextension=ext, initialdir=self.folder_var.get() or None, filetypes=filetypes)
            if not dest_str:
                return
            dest = Path(dest_str)
            if dest.suffix.lower() in (".png", ".dds"):
                fmt = dest.suffix.lower().lstrip(".")
        else:
            folder_str = self.folder_var.get().strip()
            if not folder_str:
                return messagebox.showerror("No folder", "Please set an export folder first.")
            folder = Path(folder_str)
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except Exception as exc:
                return messagebox.showerror("Invalid folder", f"Cannot create:\n{folder}\n\n{exc}")
            dest = self._resolve_dest(folder, tex["name"], f".{fmt}")

        if fmt == "dds":
            source = Path(tex.get("modified_dds_path") or tex["dds_path"])
            pil_image = None
        else:
            source = None
            pil_image = tex.get("pil_image")
            dds_source = Path(tex.get("modified_dds_path") or tex["dds_path"])

        def work(update):
            update("Exporting texture...", 35)
            if fmt == "dds":
                shutil.copy2(source, dest)
            else:
                image_to_save = pil_image
                temporary_image = False
                if image_to_save is None:
                    image_to_save = Texture.from_dds(str(dds_source)).to_pil()
                    temporary_image = True
                try:
                    image_to_save.save(dest, "PNG")
                finally:
                    if temporary_image:
                        try:
                            image_to_save.close()
                        except Exception:
                            pass
            update("Finalizing export...", 90)
            return dest

        def done(exported_path):
            log_app("INFO", f"Exported {tex['name']} → {exported_path}")
            self.status.config(text=f"✅ Exported → {exported_path}")
            self._write_log(tex, exported_path)

        self._run_background_job(
            "Export Texture", f"Exporting '{tex['name']}'...", work, done,
            error_title="Export failed")

    # ---------- Edit options ----------
    def _edit_texture_options(self, tex):
        entry = self._find_entry_by_name(tex["ytd_name"])
        if not entry:
            return messagebox.showwarning("Not found", "Parent YTD not found.")
        if not self.edit_mode:
            return messagebox.showwarning("View Mode", "Switch to Edit Mode first.")
        if not entry.get("is_modified"):
            return self._ensure_modified_async(
                entry, lambda: self._edit_texture_options(tex))

        if tex.get("source_pil") is None:
            source_candidate = tex.get("source_path")
            if not source_candidate or not Path(source_candidate).exists():
                source_candidate = tex.get("dds_path") or tex.get("modified_dds_path")
            if not source_candidate:
                return messagebox.showerror("Source unavailable", "The original texture source could not be found.")
            source_candidate = Path(source_candidate)

            def work(update):
                update("Loading original texture pixels...", 45)
                if source_candidate.suffix.lower() == ".dds":
                    image = Texture.from_dds(str(source_candidate)).to_pil()
                else:
                    with Image.open(str(source_candidate)) as opened:
                        image = opened.convert("RGBA")
                update("Opening texture options...", 90)
                return image

            def loaded(result):
                tex["source_pil"] = result
                self._edit_texture_options(tex)

            self._run_background_job(
                "Loading Texture", f"Loading source for '{tex['name']}'...",
                work, loaded, error_title="Could not load texture source")
            return

        cur_fmt = tex["format_override"] or format_key_from_info(
            tex["original_info"].get("format", "BC3 (DXT5)"))
        cur_mip = (tex["mip_levels_override"] if tex["mip_levels_override"] is not None
                   else tex["original_info"].get("mip_count", 1))
        cur_res = tex["resolution_override"] or (
            tex["original_info"].get("width") or tex["source_pil"].size[0],
            tex["original_info"].get("height") or tex["source_pil"].size[1])

        dlg = TextureOptionsDialog(self.root, tex["name"], tex["source_pil"],
                                    tex["original_info"], cur_fmt, cur_mip, cur_res)
        self.root.wait_window(dlg)
        if not dlg.result:
            if tex.get("_lazy_original_dds"):
                tex["source_pil"] = None
            return
        self._apply_texture_options(tex, entry, source_path=None, **dlg.result)

    # ---------- Replace ----------
    def _replace_texture(self, tex, source_file=None):
        entry = self._find_entry_by_name(tex["ytd_name"])
        if not entry:
            return messagebox.showwarning("Not found", "Parent YTD not found.")
        if not self.edit_mode:
            return messagebox.showwarning("View Mode", "Switch to Edit Mode first.")
        if not entry.get("is_modified"):
            return self._ensure_modified_async(
                entry, lambda: self._replace_texture(tex, source_file))

        if source_file is None:
            selected = filedialog.askopenfilename(
                title=f"Replace '{tex['name']}' — select new image",
                filetypes=[("Image files (PNG, DDS, BMP)", "*.png *.dds *.bmp"),
                           ("PNG Image", "*.png"), ("DDS Texture", "*.dds"),
                           ("BMP Image", "*.bmp"), ("All Files", "*.*")])
            if not selected:
                return
            source_file = selected
        new_file = str(source_file)

        def work(update):
            update("Decoding replacement image...", 35)
            if new_file.lower().endswith(".dds"):
                loaded = Texture.from_dds(new_file)
                new_pil = loaded.to_pil()
                src_fmt = read_dds_info(new_file).get("format", "Unknown")
            else:
                with Image.open(new_file) as opened:
                    new_pil = opened.convert("RGBA")
                src_fmt = f"{Path(new_file).suffix.lstrip('.').upper()} (source)"
            update("Preparing texture options...", 85)
            return {"image": new_pil, "source_format": src_fmt}

        def done(result):
            new_pil = result["image"]
            tex["source_pil"] = new_pil
            tex["source_path"] = new_file
            tex["_lazy_original_dds"] = False
            cur_fmt = tex["format_override"] or format_key_from_info(
                tex["original_info"].get("format", "BC3 (DXT5)"))
            cur_mip = (tex["mip_levels_override"] if tex["mip_levels_override"] is not None
                       else tex["original_info"].get("mip_count", 1))
            cur_res = tex["resolution_override"] or (
                tex["original_info"].get("width") or new_pil.size[0],
                tex["original_info"].get("height") or new_pil.size[1])
            dlg = TextureOptionsDialog(
                self.root, tex["name"], new_pil, tex["original_info"],
                cur_fmt, cur_mip, cur_res)
            self.root.wait_window(dlg)
            if dlg.result:
                self._apply_texture_options(
                    tex, entry, source_path=new_file,
                    source_fmt=result["source_format"], **dlg.result)

        self._run_background_job(
            "Loading Replacement", f"Loading replacement for '{tex['name']}'...",
            work, done, error_title="Replacement load failed")

    # ---------- Convert helper ----------
    def _convert_pil_to_texture(self, pil_image, format_choice, mip_levels):
        """Convert with size verification + fallback. Like V08, never aborts on size drift."""
        w, h = pil_image.size
        target = (w, h)

        def _probe(converted):
            try:
                tmp = Path(tempfile.gettempdir()) / f"_vfy_{os.getpid()}_{random.randint(0, 999999)}.dds"
                converted.save_dds(str(tmp))
                info = read_dds_info(tmp)
                try: tmp.unlink()
                except Exception: pass
                return (info.get("width", 0), info.get("height", 0),
                        info.get("mip_count", 1))
            except Exception as exc:
                log_app("WARN", f"probe-save failed: {exc}")
                return (0, 0, 0)

        mip_attempts = []
        if mip_levels != 1:
            if mip_levels == 0:
                mip_attempts = [dict(generate_mipmaps=True)]
            else:
                ms = mip_levels_to_min_size(w, h, mip_levels)
                mip_attempts = [
                    dict(generate_mipmaps=True, min_mip_size=ms),
                    dict(generate_mipmaps=True),
                ]

        for kwargs in mip_attempts:
            try:
                converted = Texture.from_pil(pil_image, format=format_choice,
                                              quality=0.9, **kwargs)
            except TypeError:
                continue
            except Exception as exc:
                log_app("WARN", f"from_pil({kwargs}) failed: {exc}")
                continue
            gw, gh, gm = _probe(converted)
            if gw and gh and (gw, gh) == target:
                return converted, "mips_ok"
            if gw and gh:
                log_app("WARN", f"Mipmap conversion altered size: {target} → {(gw, gh)}; "
                                f"retrying without mipmaps")
            break

        for kwargs in (dict(generate_mipmaps=False), dict()):
            try:
                converted = Texture.from_pil(pil_image, format=format_choice,
                                              quality=0.9, **kwargs)
            except TypeError:
                continue
            except Exception as exc:
                log_app("WARN", f"from_pil(no-mips) failed: {exc}")
                continue
            gw, gh, gm = _probe(converted)
            if not gw or not gh:
                return converted, ("no_mips_ok" if mip_levels == 1 else "mips_dropped")
            if (gw, gh) == target:
                return converted, ("no_mips_ok" if mip_levels == 1 else "mips_dropped")
            log_app("WARN", f"Even without mips size changed: {target} → {(gw, gh)}")
            return converted, "size_wrong"

        raise RuntimeError("All conversion attempts failed")

    # ---------- Apply options ----------
    def _apply_texture_options(self, tex, entry, format_choice, mip_levels,
                                resolution, source_path=None, source_fmt=None):
        source = tex["source_pil"]
        entry_path = Path(entry["path"])
        entry_name = entry["name"]
        texture_name = tex["name"]
        original_info = dict(tex["original_info"])

        def work(update):
            extract_tmp = None
            try:
                update("Preparing image...", 8)
                target_res = tuple(resolution) if resolution else source.size
                if tuple(source.size) != target_res:
                    working = source.resize(target_res, Image.Resampling.LANCZOS
                                             if hasattr(Image, "Resampling") else Image.LANCZOS)
                else:
                    working = source.copy()

                w, h = working.size
                if format_choice in BC_FORMATS and (w % 4 != 0 or h % 4 != 0):
                    nw, nh = round_to_multiple_of_4(w, h)
                    log_app("INFO", f"BC size adjust {w}x{h} → {nw}x{nh}")
                    working = working.resize((nw, nh), Image.Resampling.LANCZOS
                                              if hasattr(Image, "Resampling") else Image.LANCZOS)
                    w, h = working.size

                log_app("INFO", f"Converting {texture_name} → {format_choice.name} "
                                f"{w}×{h} mip={mip_levels}")
                update("Compressing texture...", 30)
                converted, conv_status = self._convert_pil_to_texture(
                    working, format_choice, mip_levels)

                if conv_status == "size_wrong":
                    log_app("WARN", f"Size drift for {texture_name}: requested {w}×{h}; "
                                    "texfury adjusted it (proceeding as in V10)")
                elif conv_status == "mips_dropped":
                    log_app("WARN", f"Mips dropped for {texture_name}: size preserved at "
                                    f"{w}×{h} (texfury POT constraint)")

                update("Extracting YTD...", 48)
                extract_tmp = tempfile.mkdtemp(prefix=f"edit_{texture_name}_", dir=str(APP_DIR))
                extract_dict(str(entry_path), extract_tmp)

                update("Saving DDS...", 62)
                target_dds = Path(extract_tmp) / f"{texture_name}.dds"
                converted.save_dds(str(target_dds))
                saved_info = read_dds_info(target_dds)
                actual_w = saved_info.get("width", 0) or 0
                actual_h = saved_info.get("height", 0) or 0
                size_mismatch = bool(actual_w and actual_h and (actual_w, actual_h) != (w, h))

                update("Rebuilding YTD...", 80)
                modified_ytd = MODIFIED_DIR / entry_name
                create_dict_from_folder(extract_tmp, str(modified_ytd), game=Game.GTA5)

                update("Updating texture reference...", 92)
                tex_folder = MODIFIED_DIR / f"{Path(entry_name).stem}_textures"
                tex_folder.mkdir(parents=True, exist_ok=True)
                ref_dds = tex_folder / f"{texture_name}.dds"
                converted.save_dds(str(ref_dds))
                new_info = read_dds_info(ref_dds)
                preview_image = make_thumbnail_image(working, self.PREVIEW_SIZE)
                return {
                    "working": working, "preview_image": preview_image,
                    "conv_status": conv_status,
                    "size_mismatch": size_mismatch, "actual_w": actual_w,
                    "actual_h": actual_h, "modified_ytd": modified_ytd,
                    "ref_dds": ref_dds, "new_info": new_info,
                    "width": w, "height": h,
                }
            finally:
                if extract_tmp:
                    shutil.rmtree(extract_tmp, ignore_errors=True)

        def done(result):
            self._invalidate_preview_cache(tex)
            tex["preview_image"] = result["preview_image"]
            if tex.get("_lazy_original_dds"):
                tex["pil_image"] = None
                tex["source_pil"] = None
            else:
                tex["pil_image"] = result["working"]
            tex["info"] = result["new_info"]
            tex["replaced"] = True
            tex["format_override"] = format_choice
            tex["mip_levels_override"] = mip_levels
            tex["resolution_override"] = (result["width"], result["height"])
            tex["modified_dds_path"] = result["ref_dds"]
            tex["modified_ytd_path"] = result["modified_ytd"]

            orig_fmt = original_info.get("format", "Unknown")
            src_info = source_fmt or f"{orig_fmt} @ {source.size[0]}×{source.size[1]}"
            self._write_replace_log(
                tex, source_path or "(in-place edit)", result["modified_ytd"],
                result["ref_dds"], orig_fmt, src_info, format_choice.name,
                (result["width"], result["height"]), mip_levels)
            log_app("INFO", f"Applied options: {texture_name} → {result['ref_dds']}")

            self._render_ytd_list()
            self._refresh_gallery()
            if texture_name in self._open_viewers:
                win = self._open_viewers[texture_name]
                try:
                    win.destroy()
                except Exception:
                    pass
                self._open_viewers.pop(texture_name, None)
                self._show_texture_viewer(tex, entry)

            mip_note = "  (mips dropped to preserve size)" if result["conv_status"] == "mips_dropped" else ""
            if result["size_mismatch"]:
                self.status.config(
                    text=f"⚠ Size mismatch — requested {result['width']}×{result['height']}, "
                         f"got {result['actual_w']}×{result['actual_h']}")
                log_app("WARN", f"Size mismatch on {texture_name}: requested "
                                 f"{result['width']}x{result['height']}, got "
                                 f"{result['actual_w']}x{result['actual_h']}")
            else:
                self.status.config(
                    text=f"✅ Updated '{texture_name}' → {result['width']}×{result['height']}, "
                         f"{result['new_info'].get('mip_count', '?')} mip(s){mip_note}")

        self._run_background_job(
            "Applying Changes", f"Updating '{texture_name}'...", work, done,
            error_title="Texture edit failed")

    # ---------- Gallery refresh ----------
    def _refresh_gallery(self):
        if self.view_mode == "split":
            if (self.current_ytd_index is not None
                    and 0 <= self.current_ytd_index < len(self.ytd_entries)):
                entry = self.ytd_entries[self.current_ytd_index]
                suffix = "  [MODIFIED]" if entry["is_modified"] else ""
                self.gallery_label.config(
                    text=f"Textures in  {entry['name']}  "
                         f"({len(entry['textures'])}){suffix}")
                self._render_gallery_split(entry["textures"], entry)
        else:
            self._render_card_view()
        self._update_add_btn()

    def _update_add_btn(self):
        entry = None
        if (self.current_ytd_index is not None
                and 0 <= self.current_ytd_index < len(self.ytd_entries)):
            entry = self.ytd_entries[self.current_ytd_index]
        if entry and self.edit_mode:
            if not self.add_tex_button.winfo_ismapped():
                self.add_tex_button.pack(side="right")
        else:
            self.add_tex_button.pack_forget()

    def _add_texture_to_current(self):
        if self.current_ytd_index is None:
            return
        self._add_texture(self.ytd_entries[self.current_ytd_index])

    # ---------- Name sanitisation ----------
    @staticmethod
    def _sanitize_tex_name(name):
        name = (name or "").strip()
        if name.lower().endswith(".dds"):
            name = name[:-4]
        for c in '<>:"/\\|?*':
            name = name.replace(c, "_")
        return name.strip()

    @staticmethod
    def _sanitize_ytd_name(name):
        name = (name or "").strip()
        if name.lower().endswith(".ytd"):
            name = name[:-4]
        for c in '<>:"/\\|?*':
            name = name.replace(c, "_")
        return name.strip()

    def _log_operation(self, action, details):
        try:
            with open(OPERATIONS_LOG_PATH, "a", encoding="utf-8") as f:
                f.write(f"[{self._timestamp()}] {action}  {details}\n")
        except Exception as exc:
            log_app("ERROR", f"Cannot write operations log: {exc}")

    # ---------- Add texture ----------
    def _add_texture(self, entry):
        if not self.edit_mode:
            return messagebox.showwarning("View Mode", "Switch to Edit Mode first.")
        if not entry.get("is_modified"):
            return self._ensure_modified_async(
                entry, lambda: self._add_texture(entry))

        paths = filedialog.askopenfilenames(
            title="Select texture(s) to add (PNG, DDS, BMP)",
            filetypes=[("Image files", "*.png *.dds *.bmp"),
                       ("PNG Image", "*.png"), ("DDS Texture", "*.dds"),
                       ("BMP Image", "*.bmp"), ("All Files", "*.*")])
        if not paths:
            return

        existing_names = {t["name"] for t in entry["textures"]}
        to_add = []
        for p_str in paths:
            src = Path(p_str)
            if src.stem in existing_names:
                if not messagebox.askyesno(
                        "Name conflict",
                        f"A texture named '{src.stem}' already exists.\n\nOverwrite?"):
                    continue
            to_add.append(src)
        if not to_add:
            return

        entry_path = Path(entry["path"])
        entry_name = entry["name"]

        def work(update):
            extract_tmp = None
            try:
                update("Extracting YTD...", 10)
                extract_tmp = tempfile.mkdtemp(prefix="add_", dir=str(APP_DIR))
                extract_dict(str(entry_path), extract_tmp)
                new_tex_info = []
                warnings = []
                for i, src in enumerate(to_add):
                    try:
                        ext = src.suffix.lower()
                        if ext == ".dds":
                            loaded = Texture.from_dds(str(src))
                            pil = loaded.to_pil()
                            target = Path(extract_tmp) / f"{src.stem}.dds"
                            shutil.copy2(src, target)
                        else:
                            with Image.open(str(src)) as opened:
                                pil = opened.convert("RGBA")
                            w, h = pil.size
                            if w % 4 != 0 or h % 4 != 0:
                                nw, nh = round_to_multiple_of_4(w, h)
                                resampling = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
                                pil = pil.resize((nw, nh), resampling)
                            use_alpha = has_alpha_channel(pil)
                            fmt = BCFormat.BC3 if use_alpha else BCFormat.BC1
                            try:
                                converted = Texture.from_pil(pil, format=fmt, quality=0.9,
                                                             generate_mipmaps=True)
                            except TypeError:
                                converted = Texture.from_pil(pil, format=fmt, quality=0.9)
                            target = Path(extract_tmp) / f"{src.stem}.dds"
                            converted.save_dds(str(target))
                        info = read_dds_info(target)
                        preview_image = make_thumbnail_image(pil, self.PREVIEW_SIZE)
                        new_tex_info.append((src.stem, pil, target, info, ext, src, preview_image))
                    except Exception as exc:
                        log_app("WARN", f"Failed to prepare {src.name}: {exc}")
                        warnings.append((src.name, str(exc)))
                    update(f"Prepared {i + 1}/{len(to_add)} texture(s)...",
                           25 + int(35 * (i + 1) / max(1, len(to_add))))

                if not new_tex_info:
                    raise RuntimeError("None of the selected textures could be prepared.")

                update("Rebuilding YTD...", 68)
                modified_ytd = MODIFIED_DIR / entry_name
                create_dict_from_folder(extract_tmp, str(modified_ytd), game=Game.GTA5)

                update("Writing texture references...", 88)
                tex_folder = MODIFIED_DIR / f"{Path(entry_name).stem}_textures"
                tex_folder.mkdir(parents=True, exist_ok=True)
                committed = []
                for stem, pil, dds_path, info, ext, original_src, preview_image in new_tex_info:
                    ref_dds = tex_folder / f"{stem}.dds"
                    shutil.copy2(dds_path, ref_dds)
                    committed.append((stem, pil, ref_dds, info, ext, original_src, preview_image))
                return {"textures": committed, "modified_ytd": modified_ytd,
                        "warnings": warnings}
            finally:
                if extract_tmp:
                    shutil.rmtree(extract_tmp, ignore_errors=True)

        def done(result):
            for stem, pil, ref_dds, info, ext, original_src, preview_image in result["textures"]:
                existing = next((t for t in entry["textures"] if t["name"] == stem), None)
                if existing:
                    self._invalidate_preview_cache(existing)
                    existing.update({
                        "pil_image": pil, "source_pil": pil,
                        "preview_image": preview_image,
                        "_lazy_original_dds": False,
                        "info": info.copy(), "replaced": True,
                        "modified_dds_path": ref_dds,
                        "source_path": str(original_src) if ext == ".dds" else None,
                    })
                else:
                    entry["textures"].append({
                        "name": stem, "dds_path": ref_dds, "pil_image": pil,
                        "source_pil": pil, "preview_image": preview_image,
                        "_lazy_original_dds": False, "_viewer_image_temporary": False,
                        "source_path": None,
                        "info": info.copy(), "original_info": info.copy(),
                        "format_override": None, "mip_levels_override": None,
                        "resolution_override": None, "ytd_name": entry["name"],
                        "ytd_path": entry["path"], "replaced": True,
                        "is_new": True, "modified_dds_path": ref_dds,
                    })

            self._log_operation("ADD", f"{entry['name']}: " +
                                ", ".join(item[0] for item in result["textures"]))
            self._render_ytd_list()
            self._refresh_gallery()
            self.status.config(
                text=f"✅ Added {len(result['textures'])} texture(s) to {entry['name']}")
            if result["warnings"]:
                detail = "\n".join(f"• {name}: {error}" for name, error in result["warnings"][:5])
                messagebox.showwarning("Some textures were skipped", detail, parent=self.root)

        self._run_background_job(
            "Adding Textures", f"Adding {len(to_add)} texture(s) to {entry_name}...",
            work, done, error_title="Add textures failed")

    # ---------- Rename texture ----------
    def _rename_texture(self, tex, entry):
        if not self.edit_mode:
            return messagebox.showwarning("View Mode", "Switch to Edit Mode first.")
        if not entry.get("is_modified"):
            return self._ensure_modified_async(
                entry, lambda: self._rename_texture(tex, entry))

        old_name = tex["name"]
        new_input = ask_text(self.root, "Rename Texture",
                             f"Enter new name for '{old_name}':", initial=old_name)
        if not new_input:
            return
        new_name = self._sanitize_tex_name(new_input)
        if not new_name:
            return messagebox.showerror("Invalid name", "Texture name cannot be empty.")
        if new_name == old_name:
            return
        if any(t["name"] == new_name and t is not tex for t in entry["textures"]):
            return messagebox.showerror(
                "Rename failed", f"A texture named '{new_name}' already exists in this YTD.")

        entry_path = Path(entry["path"])
        entry_name = entry["name"]

        def work(update):
            extract_tmp = None
            try:
                update("Extracting YTD...", 20)
                extract_tmp = tempfile.mkdtemp(prefix="ren_", dir=str(APP_DIR))
                extract_dict(str(entry_path), extract_tmp)
                update("Renaming texture file...", 50)
                old_dds = Path(extract_tmp) / f"{old_name}.dds"
                new_dds = Path(extract_tmp) / f"{new_name}.dds"
                if not old_dds.exists():
                    raise FileNotFoundError(f"DDS not found in YTD: {old_name}.dds")
                if new_dds.exists():
                    raise FileExistsError(f"DDS with new name already exists: {new_name}.dds")
                old_dds.rename(new_dds)

                update("Updating texture reference...", 65)
                tex_folder = MODIFIED_DIR / f"{Path(entry_name).stem}_textures"
                tex_folder.mkdir(parents=True, exist_ok=True)
                ref_dds = tex_folder / f"{new_name}.dds"
                shutil.copy2(new_dds, ref_dds)
                old_ref = tex.get("modified_dds_path")

                update("Rebuilding YTD...", 82)
                modified_ytd = MODIFIED_DIR / entry_name
                create_dict_from_folder(extract_tmp, str(modified_ytd), game=Game.GTA5)
                return {"ref_dds": ref_dds, "modified_ytd": modified_ytd,
                        "old_ref": old_ref}
            finally:
                if extract_tmp:
                    shutil.rmtree(extract_tmp, ignore_errors=True)

        def done(result):
            if result["old_ref"]:
                old_ref = Path(result["old_ref"])
                if old_ref.exists() and old_ref != result["ref_dds"]:
                    try:
                        old_ref.unlink()
                    except OSError as exc:
                        log_app("WARN", f"Could not remove old texture reference: {exc}")
            if old_name in self._open_viewers:
                try:
                    self._open_viewers[old_name].destroy()
                except Exception:
                    pass
                self._open_viewers.pop(old_name, None)
            self._invalidate_preview_cache(tex)
            tex["name"] = new_name
            tex["modified_dds_path"] = result["ref_dds"]
            tex["modified_ytd_path"] = result["modified_ytd"]
            tex["replaced"] = True
            self._log_operation("RENAME", f"{entry_name}: '{old_name}' → '{new_name}'")
            self._render_ytd_list()
            self._refresh_gallery()
            self.status.config(text=f"✅ Renamed '{old_name}' → '{new_name}'")

        self._run_background_job(
            "Renaming Texture", f"Renaming '{old_name}' → '{new_name}'...",
            work, done, error_title="Rename failed")

    # ---------- Rename YTD ----------
    def _rename_ytd(self, entry):
        if not self.edit_mode:
            return messagebox.showwarning("View Mode", "Switch to Edit Mode first.")
        if not entry.get("is_modified"):
            return self._ensure_modified_async(
                entry, lambda: self._rename_ytd(entry))

        old_name = entry["name"]
        stem = old_name[:-4] if old_name.lower().endswith(".ytd") else old_name
        new_input = ask_text(self.root, "Rename YTD",
                             f"Enter new name for '{old_name}' (without .ytd):",
                             initial=stem)
        if not new_input:
            return

        new_stem = self._sanitize_ytd_name(new_input)
        if not new_stem:
            return messagebox.showerror("Invalid name", "YTD name cannot be empty.")
        new_name = new_stem + ".ytd"
        if new_name == old_name:
            return
        if any(e["name"] == new_name and e is not entry for e in self.ytd_entries):
            return messagebox.showerror("Rename failed",
                f"A YTD named '{new_name}' is already loaded in the app.")

        progress = ProgressDialog(self.root, "Renaming YTD",
                                  f"Renaming '{old_name}' → '{new_name}'...")
        try:
            progress.update_status("Renaming YTD file...", 40)
            MODIFIED_DIR.mkdir(parents=True, exist_ok=True)
            old_path = MODIFIED_DIR / old_name
            new_path = MODIFIED_DIR / new_name
            if not old_path.exists():
                raise FileNotFoundError(f"YTD not found: {old_path}")
            if new_path.exists():
                raise FileExistsError(f"YTD with new name already exists: {new_path.name}")
            old_path.rename(new_path)

            progress.update_status("Updating texture references...", 65)
            old_folder = MODIFIED_DIR / f"{Path(old_name).stem}_textures"
            new_folder = MODIFIED_DIR / f"{Path(new_name).stem}_textures"
            if old_folder.exists() and old_folder != new_folder:
                try:
                    if new_folder.exists():
                        shutil.rmtree(new_folder, ignore_errors=True)
                    old_folder.rename(new_folder)
                except Exception as exc:
                    log_app("WARN", f"Could not rename texture folder: {exc}")

            entry["name"] = new_name
            entry["path"] = new_path
            for tex in entry["textures"]:
                tex["ytd_name"] = new_name
                tex["ytd_path"] = new_path
                if tex.get("modified_dds_path"):
                    md = Path(tex["modified_dds_path"])
                    if md.exists():
                        new_ref = new_folder / md.name
                        try:
                            if md != new_ref:
                                shutil.move(str(md), str(new_ref))
                                tex["modified_dds_path"] = new_ref
                        except Exception:
                            pass

            progress.update_status("Closing stale viewers...", 85)
            self._close_all_viewers()

            progress.update_status("Done", 100)
            self._log_operation("RENAME_YTD", f"'{old_name}' → '{new_name}'")
            self._render_ytd_list()
            self._refresh_gallery()
            if self.view_mode == "cards":
                self._render_card_view()
            self.status.config(text=f"✅ Renamed YTD '{old_name}' → '{new_name}'")
        except Exception as exc:
            log_exception("Rename YTD failed")
            messagebox.showerror("Rename failed", str(exc))
        finally:
            progress.close()

    # ---------- Delete texture ----------
    def _delete_texture(self, tex, entry):
        if not self.edit_mode:
            return messagebox.showwarning("View Mode", "Switch to Edit Mode first.")
        if not entry.get("is_modified"):
            return self._ensure_modified_async(
                entry, lambda: self._delete_texture(tex, entry))
        if not messagebox.askyesno(
                "Delete Texture",
                f"Delete '{tex['name']}' from '{entry['name']}'?\n\nThis cannot be undone."):
            return

        texture_name = tex["name"]
        entry_name = entry["name"]
        entry_path = Path(entry["path"])
        old_ref = tex.get("modified_dds_path")

        def work(update):
            extract_tmp = None
            try:
                update("Extracting YTD...", 25)
                extract_tmp = tempfile.mkdtemp(prefix="del_", dir=str(APP_DIR))
                extract_dict(str(entry_path), extract_tmp)
                update("Removing texture...", 55)
                target = Path(extract_tmp) / f"{texture_name}.dds"
                if target.exists():
                    target.unlink()
                update("Rebuilding YTD...", 82)
                modified_ytd = MODIFIED_DIR / entry_name
                create_dict_from_folder(extract_tmp, str(modified_ytd), game=Game.GTA5)
                return {"modified_ytd": modified_ytd}
            finally:
                if extract_tmp:
                    shutil.rmtree(extract_tmp, ignore_errors=True)

        def done(result):
            if tex in entry["textures"]:
                self._invalidate_preview_cache(tex)
                entry["textures"].remove(tex)
            if old_ref:
                try:
                    Path(old_ref).unlink(missing_ok=True)
                except (OSError, TypeError):
                    try:
                        ref_path = Path(old_ref)
                        if ref_path.exists():
                            ref_path.unlink()
                    except OSError as exc:
                        log_app("WARN", f"Could not remove DDS reference: {exc}")
            if texture_name in self._open_viewers:
                try:
                    self._open_viewers[texture_name].destroy()
                except Exception:
                    pass
                self._open_viewers.pop(texture_name, None)
            self._log_operation("DELETE", f"{entry_name}: '{texture_name}'")
            self._render_ytd_list()
            self._refresh_gallery()
            self.status.config(text=f"✅ Deleted '{texture_name}' from {entry_name}")

        self._run_background_job(
            "Deleting Texture", f"Deleting '{texture_name}'...", work, done,
            error_title="Delete failed")

    # ---------- Logging ----------
    @staticmethod
    def _timestamp():
        now = datetime.now()
        hour12 = now.hour % 12 or 12
        ampm = "a.m." if now.hour < 12 else "p.m."
        return f"{now.strftime('%Y-%m-%d')} {hour12:02d}:{now.minute:02d}:{now.second:02d} {ampm}"

    def _write_log(self, tex, dest_path):
        if not self.enable_log_var.get(): return
        info = tex.get("info", {})
        line = (f"[{self._timestamp()}] {dest_path.name}\n    Saved to   : {dest_path}\n"
                f"    Source YTD : {tex.get('ytd_name', 'N/A')}\n    Format     : {info.get('format', 'Unknown')}\n"
                f"    Size       : {info.get('width', '?')}×{info.get('height', '?')}\n    Mip levels : {info.get('mip_count', '?')}\n{'-' * 72}\n")
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f: f.write(line)
        except Exception as exc: log_app("ERROR", f"Cannot write export log: {exc}")

    def _write_replace_log(self, tex, source_file, modified_ytd, modified_dds,
                            orig_fmt, src_fmt, new_fmt, resolution, mip_levels):
        info = tex.get("info", {})
        line = (f"[{self._timestamp()}] REPLACE  {tex['name']}\n"
                f"    Source YTD       : {tex.get('ytd_name', 'N/A')}\n    Original fmt     : {orig_fmt}\n"
                f"    Original mip     : {tex.get('original_info', {}).get('mip_count', '?')}\n    Replacement in   : {source_file}\n"
                f"    Replacement fmt  : {src_fmt}\n    Target format    : {new_fmt}\n"
                f"    Target res       : {resolution[0] if resolution else '?'}×{resolution[1] if resolution else '?'}\n"
                f"    Target mips      : {mip_levels if mip_levels != 0 else 'auto (all)'}\n    New fmt          : {info.get('format', 'Unknown')}\n"
                f"    New size         : {info.get('width', '?')}×{info.get('height', '?')}\n    New mip levels   : {info.get('mip_count', '?')}\n"
                f"    Modified YTD     : {modified_ytd}\n    Modified DDS     : {modified_dds}\n{'-' * 72}\n")
        try:
            with open(REPLACE_LOG_PATH, "a", encoding="utf-8") as f: f.write(line)
        except Exception as exc: log_app("ERROR", f"Cannot write replace log: {exc}")

    # ---------- Info ----------
    def _show_info(self):
        win = tk.Toplevel(self.root)
        win.title("About – GTA V YTD Texture Studio V10")
        win.configure(bg=self.BG_COLOR)
        win.transient(self.root)
        center_window(win, 720, 820)

        head = tk.Frame(win, bg=self.SURFACE)
        head.pack(fill="x")
        logo = ImageTk.PhotoImage(render_logo(68))
        logo_lbl = tk.Label(head, image=logo, bg=self.SURFACE, bd=0)
        logo_lbl.image = logo
        logo_lbl.pack(pady=(24, 10))
        tk.Label(head, text="GTA V · YTD Texture Studio", bg=self.SURFACE,
                 fg=self.TEXT_COLOR, font=("Segoe UI Semibold", 20)).pack()
        tk.Label(head, text=f"Version {APP_VERSION}  ·  Performance Edition", bg=self.SURFACE,
                 fg=self.SUBTEXT, font=("Segoe UI", 10)).pack(pady=(4, 20))

        line = tk.Canvas(win, height=2, width=1, bg=self.BG_COLOR, highlightthickness=0, bd=0)
        line.pack(fill="x")
        line_item = line.create_image(0, 0, anchor="nw")

        def _draw_line(e):
            if e.width < 2: return
            line._photo = ImageTk.PhotoImage(render_hairline(e.width, 2))
            line.itemconfigure(line_item, image=line._photo)
        line.bind("<Configure>", _draw_line)

        footer = tk.Frame(win, bg=self.BG_COLOR)
        footer.pack(fill="x", side="bottom", pady=(0, 18))
        RoundedButton(footer, "Let's Mod!", win.destroy, kind="accent",
                      font=("Segoe UI Semibold", 11), padx=44, pady=10, radius=12,
                      bg=self.BG_COLOR).pack()

        text_frame = tk.Frame(win, bg=self.BG_COLOR)
        text_frame.pack(fill="both", expand=True, padx=30, pady=(14, 14))

        scrollbar = ttk.Scrollbar(text_frame)
        scrollbar.pack(side="right", fill="y", padx=(6, 0))

        text = tk.Text(text_frame, bg=self.BG_COLOR, fg=self.TEXT_COLOR,
                       font=("Segoe UI", 10), wrap="word", bd=0, highlightthickness=0,
                       yscrollcommand=scrollbar.set, padx=10, pady=6,
                       selectbackground=self.BORDER_HI, selectforeground=self.TEXT_COLOR,
                       cursor="arrow")
        text.pack(side="left", fill="both", expand=True)
        scrollbar.config(command=text.yview)

        text.tag_configure("title", font=("Segoe UI Semibold", 12),
                           foreground=self.ACCENT, spacing1=12, spacing3=6)
        text.tag_configure("content", font=("Segoe UI", 10), foreground=self.SUBTEXT,
                           spacing1=2, spacing2=3, spacing3=10, lmargin1=10, lmargin2=10)

        sections = [
            ("📌  Description",
             "A complete GTA V YTD toolkit designed for modders. Browse, preview, export, edit, "
             "and inspect textures from .ytd dictionaries effortlessly. Built with safety in mind, "
             "this tool NEVER modifies your original game files, ensuring a crash-free modding experience."),

            ("🎛  Mode Toggle  (V10)",
             "A global View/Edit mode toggle sits at the top of the window.\n\n"
             "• View Mode (default)  –  Browse, preview, and export textures safely.\n"
             "• Edit Mode  –  Unlocks Replace, Options, Rename, Delete, and Add actions.\n\n"
             "When switching to Edit Mode you'll see a Yes/No/Cancel dialog:\n"
             "  • Yes  –  Copy ALL loaded YTDs to modified_files/ right now.\n"
             "  • No  –  Enter Edit Mode, copy each YTD only when you first edit it.\n"
             "  • Cancel  –  Stay in View Mode.\n\n"
             "Your original .ytd files are NEVER modified — every edit targets a copy in "
             "modified_files/."),

            ("📖  How to Use (Tutorial)",
             "1.  LOAD FILES\n"
             "     • Click 'Choose YTD Files' or Drag & Drop .ytd files into the app.\n\n"
             "2.  INSPECT TEXTURES\n"
             "     • Click any YTD to view its textures.\n"
             "     • Switch between 'Split' and 'Cards' views.\n"
             "     • Click '👁 View' on any texture for a large preview.\n\n"
             "3.  SWITCH TO EDIT MODE\n"
             "     • Click '✏ Edit' at the top-right.\n"
             "     • Choose Yes (copy all now) or No (copy lazily).\n\n"
             "4.  MODIFY & REPLACE\n"
             "     • '🔄 Replace' swaps images (accepts PNG / DDS / BMP).\n"
             "     • '⚙ Options' changes Pixel Format, Resolution, or Mipmaps.\n"
             "     • With 'Custom' resolution + '🔒 Lock aspect' ticked, the partner\n"
             "       dimension auto-scales as you type. Untick to enter them independently.\n\n"
             "5.  ADD / RENAME / DELETE TEXTURES\n"
             "     • '➕ Add Texture'  –  add PNG/DDS/BMP files (saved as DDS in YTD).\n"
             "     • '📝 Rename'       –  give any texture a new name.\n"
             "     • '🗑 Delete'       –  remove a texture from the YTD.\n\n"
             "6.  RENAME YTD FILE\n"
             "     • Click '📝 Rename' on any YTD row/card (Edit Mode only).\n\n"
             "7.  EXPORT\n"
             "     • Click '⬇ Export' to save textures as PNG or DDS."),

            ("✨  Key Features",
             "•  Global Mode Toggle: View/Edit modes with safety warning.\n"
             "•  Safe Editing: Originals never touched; edits apply to modified_files/ copies.\n"
             "•  Lazy or Eager Copy: Choose to copy all YTDs upfront or on-demand.\n"
             "•  Aspect-Locked UI: Custom resolution fields auto-scale when locked.\n"
             "•  Free-form Resolution: Untick lock to enter any width/height independently.\n"
             "•  Any Image Format: PNG / DDS / BMP all become valid DDS in the YTD.\n"
             "•  Drag & Drop: Drop .ytd to load, drop .png/.dds/.bmp to replace.\n"
             "•  Dual View Modes: Split View and Card View.\n"
             "•  Progress Bar: Every long operation shows a progress dialog.\n"
             "•  Full Logging: Exports, replacements, add/rename/delete all logged."),

            ("🛠  New in V10  ·  Unified Mode System",
             "•  Global View/Edit Toggle: Replaces per-YTD ✏ buttons.\n"
             "•  Warning Dialog: Yes / No / Cancel when entering Edit Mode.\n"
             "•  YTD Rename Button: Now shows '📝 Rename' text instead of icon only.\n"
             "•  Previous-version build behavior restored: unticked custom sizes\n"
             "   pass through to texfury without size-preservation aborts.\n"
             "•  Aspect Lock UI only: The lock controls field auto-fill; the build\n"
             "   always uses whatever values are in the fields."),

            ("🔄  The Workflow (Why modified_files?)",
             "This app uses a 'Safe-Copy' system. When you enter Edit Mode, loaded "
             "YTDs are copied to modified_files/. All replacements, additions, renames "
             "and deletions are applied ONLY to these copies. Once satisfied, take the "
             ".ytd from modified_files/ and inject it into your game using OpenIV or "
             "CodeWalker."),

            ("🛠  Tech Stack",
             "Python 3.x  ·  Tkinter  ·  Pillow (PIL)  ·  texfury  ·  tkinterdnd2"),

            ("📂  Generated Files & Folders",
             f"•  {INI_FILENAME}  (App Settings)\n"
             f"•  exported_files.log  (Export History)\n"
             f"•  replace_file.log  (Replacement History)\n"
             f"•  operations.log  (Add / Rename / Delete History)\n"
             f"•  applog.log  (Errors & App Events)\n"
             f"•  modified_files/  (Your safely edited YTDs)"),

            ("👨‍💻  Developer Info",
             "Created and Developed by W.G Sithum Deemantha for the GTA V Modding Community.\n\n"
             "Happy Modding! 🚀")
        ]

        text.config(state="normal")
        for i, (title, content) in enumerate(sections):
            if i > 0:
                sep = tk.Frame(text, bg=self.BORDER_COLOR, height=1, width=560)
                text.window_create("end", window=sep, padx=10, pady=8)
                text.insert("end", "\n")
            text.insert("end", f"{title}\n", "title")
            text.insert("end", f"{content}\n", "content")
        text.config(state="disabled")

    # ---------- Cleanup ----------
    def clear_all(self):
        if self._loading_ytd or self._background_job_active:
            messagebox.showwarning(
                "Operation in progress",
                "Please wait for the current file operation to finish before clearing the workspace.",
                parent=self.root)
            return
        self._close_all_viewers()
        for d in self._temp_dirs: shutil.rmtree(d, ignore_errors=True)
        self._cancel_gallery_render()
        self._temp_dirs.clear(); self.ytd_entries.clear(); self.current_ytd_index = None
        self._preview_photo_cache.clear()
        self._preview_photo_cache_bytes = 0
        self._photo_refs.clear()
        for child in self.gallery_frame.winfo_children(): child.destroy()
        for child in self.cards_frame.winfo_children(): child.destroy()
        self._render_ytd_list()
        self.gallery_label.config(text="Select a YTD file to view textures")
        self.status.config(text="Cleared all")
        try: self.add_tex_button.pack_forget()
        except Exception: pass
        log_app("INFO", "Cleared all entries")

    def on_close(self):
        if self._closing:
            return
        if self._loading_ytd or self._background_job_active:
            messagebox.showwarning(
                "Operation in progress",
                "The current file operation is still running. Please wait for it to finish, then close the application.",
                parent=self.root)
            return
        self._closing = True
        self._cancel_gallery_render()
        if self._load_poll_id is not None:
            try:
                self.root.after_cancel(self._load_poll_id)
            except tk.TclError:
                pass
            self._load_poll_id = None
        if self._load_progress is not None:
            try:
                self._load_progress.close()
            except Exception:
                pass
            self._load_progress = None
        if self._background_job_poll_id is not None:
            try:
                self.root.after_cancel(self._background_job_poll_id)
            except tk.TclError:
                pass
            self._background_job_poll_id = None
        if self._background_job_progress is not None:
            try:
                self._background_job_progress.close()
            except Exception:
                pass
            self._background_job_progress = None
        self._save_config()
        log_app("INFO", "App closing")
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()
        self._preview_photo_cache.clear()
        self._preview_photo_cache_bytes = 0
        self._photo_refs.clear()
        self.root.destroy()


def main():
    if HAS_DND: root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
        log_app("WARN", "tkinterdnd2 not installed — drag & drop disabled")
        print("⚠ tkinterdnd2 not installed — drag & drop disabled.")
    app = YTDViewerApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()

if __name__ == "__main__":
    main()