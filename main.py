#!/usr/bin/env python3
"""Draw the Cutest Puppy - make.fun bounty entry (round 2).

Stdlib-only Python. Renders a 1024x1024 winter Pomeranian puppy scene
with a hand-written rasterizer at 2x supersampling, then downsamples and
writes a deterministic PNG to /output/entry.png via zlib.

Deterministic: fixed seed, no time / environment / dict-order dependence.
PNG bytes are fully reproducible across runs.
"""

import hashlib
import math
import os
import random
import struct
import time
import zlib

S = 2                    # supersampling factor
W = 1024 * S             # render width
H = 1024 * S             # render height
OW = 1024                # output width
OH = 1024                # output height

# ---------------------------------------------------------------- canvas

buf = bytearray(W * H * 3)


def _idx(x, y):
    return (y * W + x) * 3


def blend_px(x, y, r, g, b, a=1.0):
    """Alpha-blend one pixel (render-space coords)."""
    if x < 0 or y < 0 or x >= W or y >= H:
        return
    if a <= 0.0:
        return
    i = _idx(x, y)
    if a >= 1.0:
        buf[i] = r
        buf[i + 1] = g
        buf[i + 2] = b
        return
    ia = 1.0 - a
    buf[i] = int(r * a + buf[i] * ia + 0.5)
    buf[i + 1] = int(g * a + buf[i + 1] * ia + 0.5)
    buf[i + 2] = int(b * a + buf[i + 2] * ia + 0.5)


def fill_circle(cx, cy, rad, color, alpha=1.0, soft=1.0):
    """Filled circle, render-space coords, soft 1px (render-space) edge."""
    r, g, b = color
    x0 = max(0, int(cx - rad - soft))
    x1 = min(W - 1, int(cx + rad + soft) + 1)
    y0 = max(0, int(cy - rad - soft))
    y1 = min(H - 1, int(cy + rad + soft) + 1)
    r2 = rad * rad
    for y in range(y0, y1 + 1):
        dy = y - cy
        for x in range(x0, x1 + 1):
            dx = x - cx
            d2 = dx * dx + dy * dy
            if d2 >= r2 + 2 * rad * soft + soft * soft:
                continue
            d = math.sqrt(d2)
            if d <= rad - soft:
                cov = 1.0
            elif d >= rad + soft:
                cov = 0.0
            else:
                t = (rad + soft - d) / (2.0 * soft)
                cov = t * t * (3.0 - 2.0 * t)
            if cov > 0.0:
                blend_px(x, y, r, g, b, alpha * cov)


def fill_ellipse(cx, cy, rx, ry, color, alpha=1.0, soft=1.0):
    r, g, b = color
    x0 = max(0, int(cx - rx - soft))
    x1 = min(W - 1, int(cx + rx + soft) + 1)
    y0 = max(0, int(cy - ry - soft))
    y1 = min(H - 1, int(cy + ry + soft) + 1)
    for y in range(y0, y1 + 1):
        ny = (y - cy) / ry
        for x in range(x0, x1 + 1):
            nx = (x - cx) / rx
            d = math.sqrt(nx * nx + ny * ny)
            if d >= 1.0 + soft / max(rx, ry):
                continue
            if d <= 1.0 - soft / max(rx, ry):
                cov = 1.0
            else:
                t = (1.0 + soft / max(rx, ry) - d) / (2.0 * soft / max(rx, ry))
                cov = t * t * (3.0 - 2.0 * t)
            if cov > 0.0:
                blend_px(x, y, r, g, b, alpha * cov)


def fill_poly(points, color, alpha=1.0):
    """Scanline polygon fill (even-odd), render-space coords."""
    r, g, b = color
    ys = [p[1] for p in points]
    y0 = max(0, int(min(ys)))
    y1 = min(H - 1, int(max(ys)) + 1)
    n = len(points)
    for y in range(y0, y1 + 1):
        xs = []
        for i in range(n):
            x1, y1p = points[i]
            x2, y2p = points[(i + 1) % n]
            if (y1p <= y < y2p) or (y2p <= y < y1p):
                xs.append(x1 + (y - y1p) * (x2 - x1) / (y2p - y1p))
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            xa = max(0, int(math.ceil(xs[k])))
            xb = min(W - 1, int(math.floor(xs[k + 1])))
            for x in range(xa, xb + 1):
                blend_px(x, y, r, g, b, alpha)


def thick_line(x0, y0, x1, y1, width, color, alpha=1.0):
    """Line drawn as a chain of circles."""
    dist = math.hypot(x1 - x0, y1 - y0)
    steps = max(1, int(dist / (width * 0.35)))
    for i in range(steps + 1):
        t = i / steps
        fill_circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                    width / 2.0, color, alpha, soft=0.6)


def soft_blob(cx, cy, rad, color, alpha):
    """Radial-falloff glow blob (bokeh / blush)."""
    r, g, b = color
    x0 = max(0, int(cx - rad))
    x1 = min(W - 1, int(cx + rad) + 1)
    y0 = max(0, int(cy - rad))
    y1 = min(H - 1, int(cy + rad) + 1)
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            d = math.hypot(x - cx, y - cy) / rad
            if d >= 1.0:
                continue
            cov = (1.0 - d * d)
            cov = cov * cov
            blend_px(x, y, r, g, b, alpha * cov)


def vgrad_row(y):
    """Winter sky gradient: pale ice blue top -> near white bottom."""
    t = y / (H - 1)
    # three stops for a gentle curve
    if t < 0.55:
        u = t / 0.55
        r = 168 + (205 - 168) * u
        g = 212 + (232 - 212) * u
        b = 236 + (244 - 236) * u
    else:
        u = (t - 0.55) / 0.45
        r = 205 + (246 - 205) * u
        g = 232 + (250 - 232) * u
        b = 244 + (252 - 244) * u
    return int(r), int(g), int(b)


# scale helper: spec coords are in 1024 space, render at 2x
def sc(v):
    return v * S


# ---------------------------------------------------------------- palette

CREAM = (250, 243, 228)
CREAM_LIGHT = (255, 251, 244)
CREAM_SHADE = (238, 226, 205)
CREAM_DARK = (224, 206, 178)
FUR_TUFT = (252, 247, 236)
EYE_DARK = (26, 19, 17)
NOSE = (22, 17, 17)
TONGUE = (238, 128, 148)
BLUSH = (244, 168, 178)
SCARF = (198, 40, 48)
SCARF_DARK = (158, 26, 34)
SCARF_LIGHT = (222, 74, 80)
PINE = (38, 96, 62)
PINE_DARK = (26, 72, 46)
PINE_LIGHT = (58, 124, 82)
BERRY = (198, 38, 44)
BERRY_DARK = (150, 24, 30)
SNOW = (242, 247, 251)
SNOW_SHADOW = (210, 226, 240)

rng = random.Random(20261206)

# ---------------------------------------------------------------- sky

for yy in range(H):
    rr, gg, bb = vgrad_row(yy)
    row = bytes((rr, gg, bb)) * W
    buf[yy * W * 3:(yy + 1) * W * 3] = row

# soft bokeh light circles
bokeh = [
    (150, 150, 70, 0.16), (880, 120, 90, 0.13), (760, 260, 46, 0.15),
    (240, 330, 56, 0.12), (950, 420, 60, 0.10), (80, 480, 44, 0.12),
    (620, 130, 38, 0.14), (420, 90, 30, 0.12), (180, 620, 50, 0.08),
    (900, 640, 42, 0.08),
]
for bx, by, br, ba in bokeh:
    soft_blob(sc(bx), sc(by), sc(br), (255, 255, 255), ba)

# falling snowflakes: white dots, varied size / opacity
for _ in range(190):
    fx = rng.uniform(0, 1024)
    fy = rng.uniform(0, 700)
    fr = rng.uniform(1.2, 4.2)
    fa = rng.uniform(0.30, 0.90)
    fill_circle(sc(fx), sc(fy), sc(fr), (255, 255, 255), fa, soft=0.8)
# a few tiny sparkle crosses high in the sky
for _ in range(14):
    sx = rng.uniform(40, 984)
    sy = rng.uniform(40, 420)
    sl = rng.uniform(4, 8)
    thick_line(sc(sx - sl), sc(sy), sc(sx + sl), sc(sy), sc(1.6),
               (255, 255, 255), 0.55)
    thick_line(sc(sx), sc(sy - sl), sc(sx), sc(sy + sl), sc(1.6),
               (255, 255, 255), 0.55)

# ---------------------------------------------------------------- snow ground

fill_ellipse(sc(512), sc(1090), sc(720), sc(190), SNOW)
fill_ellipse(sc(512), sc(1055), sc(560), sc(120), (247, 250, 253))
# soft blue shadow under the puppy
fill_ellipse(sc(512), sc(905), sc(300), sc(42), SNOW_SHADOW, alpha=0.75)
# sparkle glints on the snow
for _ in range(26):
    gx = rng.uniform(60, 964)
    gy = rng.uniform(830, 990)
    gl = rng.uniform(3, 7)
    thick_line(sc(gx - gl), sc(gy), sc(gx + gl), sc(gy), sc(1.4),
               (255, 255, 255), 0.7)
    thick_line(sc(gx), sc(gy - gl), sc(gx), sc(gy + gl), sc(1.4),
               (255, 255, 255), 0.7)

# ---------------------------------------------------------------- pine branches (frame, bottom corners)


def pine_branch(x0, y0, x1, y1, mirror):
    """One pine branch: woody stem, needle clusters, red berries."""
    thick_line(sc(x0), sc(y0), sc(x1), sc(y1), sc(9), (96, 62, 40), 0.95)
    steps = 16
    for i in range(steps + 1):
        t = i / steps
        px = x0 + (x1 - x0) * t
        py = y0 + (y1 - y0) * t
        spread = 26 + 34 * (1.0 - abs(t - 0.5) * 2) * 0.4
        for k in range(5):
            ang = rng.uniform(-1.15, 1.15)
            if mirror:
                ang = math.pi - ang
            ln = rng.uniform(18, 34)
            ex = px + math.cos(ang) * ln
            ey = py + math.sin(ang) * ln * 0.55 - 6
            col = rng.choice([PINE, PINE_DARK, PINE_LIGHT])
            thick_line(sc(px), sc(py), sc(ex), sc(ey), sc(5.5), col, 0.95)
        # needle tuft blob at the stem point
        fill_ellipse(sc(px), sc(py - 4), sc(15), sc(8),
                     rng.choice([PINE, PINE_LIGHT]), 0.9)
    # berries clustered along the branch
    for _ in range(9):
        t = rng.uniform(0.05, 0.95)
        bx = x0 + (x1 - x0) * t + rng.uniform(-26, 26)
        by = y0 + (y1 - y0) * t + rng.uniform(-18, 10)
        br = rng.uniform(7, 11)
        fill_circle(sc(bx), sc(by), sc(br), BERRY, 1.0, soft=0.8)
        fill_circle(sc(bx), sc(by), sc(br), BERRY_DARK, 0.35, soft=0.8)
        fill_circle(sc(bx - br * 0.3), sc(by - br * 0.35), sc(br * 0.28),
                    (255, 255, 255), 0.75, soft=0.6)


pine_branch(-30, 1015, 285, 875, mirror=False)
pine_branch(1054, 1015, 739, 875, mirror=True)
# second smaller sprig on each side for depth
pine_branch(-20, 985, 190, 940, mirror=False)
pine_branch(1044, 985, 834, 940, mirror=True)

# berries scattered on the snow
for _ in range(12):
    bx = rng.uniform(40, 984)
    by = rng.uniform(880, 985)
    if 300 < bx < 724:      # keep the puppy's seat clear
        continue
    br = rng.uniform(5, 8)
    fill_circle(sc(bx), sc(by), sc(br), BERRY, 1.0, soft=0.8)
    fill_circle(sc(bx - br * 0.3), sc(by - br * 0.35), sc(br * 0.28),
                (255, 255, 255), 0.7, soft=0.6)

# ---------------------------------------------------------------- puppy body

BODY_CX, BODY_CY, BODY_RX, BODY_RY = 512, 725, 218, 188

# fluffy silhouette: tuft circles around the body outline
for i in range(64):
    ang = 2 * math.pi * i / 64
    jx = rng.uniform(-6, 6)
    jy = rng.uniform(-6, 6)
    tx = BODY_CX + math.cos(ang) * (BODY_RX - 4) + jx
    ty = BODY_CY + math.sin(ang) * (BODY_RY - 4) + jy
    tr = rng.uniform(20, 34)
    fill_circle(sc(tx), sc(ty), sc(tr),
                rng.choice([CREAM, FUR_TUFT, CREAM_SHADE]), 1.0, soft=1.2)
fill_ellipse(sc(BODY_CX), sc(BODY_CY), sc(BODY_RX), sc(BODY_RY), CREAM)
# belly shading at the bottom
fill_ellipse(sc(512), sc(800), sc(150), sc(95), CREAM_SHADE, alpha=0.45)
# thick chest fluff
for i in range(26):
    ang = math.pi + (i / 25.0) * math.pi   # upper half arc
    tx = 512 + math.cos(ang) * 118 + rng.uniform(-5, 5)
    ty = 648 + math.sin(ang) * 96 * 0.55 + rng.uniform(-5, 5)
    fill_circle(sc(tx), sc(ty), sc(rng.uniform(16, 26)), CREAM_LIGHT,
                1.0, soft=1.2)
fill_ellipse(sc(512), sc(655), sc(132), sc(108), CREAM_LIGHT)
# fur strokes on the chest
for _ in range(30):
    sx = rng.uniform(420, 604)
    sy = rng.uniform(590, 730)
    thick_line(sc(sx), sc(sy), sc(sx + rng.uniform(-6, 6)),
               sc(sy + rng.uniform(10, 20)), sc(2.2), CREAM_DARK, 0.28)

# paws peeking at the front bottom
for pcx in (438, 586):
    fill_ellipse(sc(pcx), sc(882), sc(38), sc(24), CREAM_LIGHT)
    for toe in (-13, 0, 13):
        thick_line(sc(pcx + toe), sc(876), sc(pcx + toe), sc(894),
                   sc(2.0), CREAM_DARK, 0.5)

# ---------------------------------------------------------------- head (slight tilt: features shifted a touch)

HEAD_CX, HEAD_CY, HEAD_R = 512, 432, 196

# ears first (behind head fur, tips peeking out)
fill_poly([(sc(388), sc(318)), (sc(434), sc(222)), (sc(478), sc(322))],
          CREAM_SHADE)
fill_poly([(sc(636), sc(312)), (sc(592), sc(220)), (sc(548), sc(318))],
          CREAM_SHADE)
fill_poly([(sc(408), sc(306)), (sc(436), sc(252)), (sc(462), sc(308))],
          (214, 178, 158))
fill_poly([(sc(618), sc(300)), (sc(590), sc(250)), (sc(564), sc(304))],
          (214, 178, 158))

# fluffy head silhouette
for i in range(72):
    ang = 2 * math.pi * i / 72
    tx = HEAD_CX + math.cos(ang) * (HEAD_R - 6) + rng.uniform(-6, 6)
    ty = HEAD_CY + math.sin(ang) * (HEAD_R - 6) + rng.uniform(-6, 6)
    tr = rng.uniform(18, 30)
    fill_circle(sc(tx), sc(ty), sc(tr),
                rng.choice([CREAM, FUR_TUFT, CREAM_SHADE]), 1.0, soft=1.2)
fill_circle(sc(HEAD_CX), sc(HEAD_CY), sc(HEAD_R), CREAM)
# fur tufts half-covering the ear bases
for tx, ty in [(410, 320), (438, 300), (466, 316), (614, 314),
               (586, 296), (558, 312)]:
    fill_circle(sc(tx), sc(ty), sc(rng.uniform(20, 28)), CREAM, 1.0, soft=1.2)
# forehead fluff
for tx, ty in [(512, 252), (470, 262), (554, 260)]:
    fill_circle(sc(tx), sc(ty), sc(rng.uniform(22, 30)), CREAM_LIGHT,
                1.0, soft=1.2)

# blush cheeks (soft, under the eyes)
soft_blob(sc(402), sc(502), sc(46), BLUSH, 0.38)
soft_blob(sc(624), sc(496), sc(46), BLUSH, 0.38)

# ---------------------------------------------------------------- eyes: very big, glossy, two highlights each


def big_eye(cx, cy, r):
    # soft rim
    fill_circle(sc(cx), sc(cy), sc(r + 5), (120, 96, 84), 0.55, soft=1.0)
    fill_circle(sc(cx), sc(cy), sc(r), EYE_DARK, 1.0, soft=1.0)
    # warm brown glint ring at the top
    fill_circle(sc(cx), sc(cy - r * 0.18), sc(r * 0.72), (58, 38, 30),
                0.55, soft=1.0)
    # TWO white highlights: big + small -> sparkle
    fill_circle(sc(cx - r * 0.32), sc(cy - r * 0.36), sc(r * 0.30),
                (255, 255, 255), 1.0, soft=0.8)
    fill_circle(sc(cx + r * 0.38), sc(cy + r * 0.34), sc(r * 0.14),
                (255, 255, 255), 1.0, soft=0.8)


big_eye(448, 426, 37)   # left eye, a touch lower (head tilt)
big_eye(578, 418, 37)   # right eye

# ---------------------------------------------------------------- nose, mouth, tongue

# small shiny black nose
fill_ellipse(sc(512), sc(494), sc(21), sc(15), NOSE, 1.0, soft=1.0)
fill_circle(sc(505), sc(489), sc(5), (255, 255, 255), 0.9, soft=0.6)
# philtrum line down to the mouth
thick_line(sc(512), sc(508), sc(512), sc(522), sc(2.4), (120, 90, 80), 0.7)
# small open mouth
fill_ellipse(sc(512), sc(532), sc(17), sc(11), (96, 42, 46), 1.0, soft=1.0)
# pink tongue tip peeking out
fill_ellipse(sc(512), sc(538), sc(11), sc(8), TONGUE, 1.0, soft=0.8)
fill_circle(sc(508), sc(535), sc(3), (255, 180, 190), 0.8, soft=0.6)

# ---------------------------------------------------------------- red knitted scarf

# band across the neck: narrower, rounder wrap hugging the neck, with a
# soft shadow underneath for cloth volume (not a flat wide disc)
fill_ellipse(sc(512), sc(638), sc(140), sc(32), SCARF_DARK, alpha=0.35)
fill_ellipse(sc(512), sc(606), sc(136), sc(54), SCARF)
fill_ellipse(sc(512), sc(596), sc(136), sc(42), SCARF_LIGHT, alpha=0.5)
# knit rows on the band
for ky in (578, 596, 614, 630):
    thick_line(sc(388), sc(ky), sc(636), sc(ky), sc(2.6), SCARF_DARK, 0.55)
# knit stitches: small V marks along the band
for kx in range(386, 640, 22):
    ky = 606 + 10 * math.sin((kx - 386) / 254.0 * math.pi)
    thick_line(sc(kx), sc(ky - 5), sc(kx + 8), sc(ky + 5), sc(2.2),
               SCARF_DARK, 0.5)
    thick_line(sc(kx + 8), sc(ky + 5), sc(kx + 16), sc(ky - 5), sc(2.2),
               SCARF_DARK, 0.5)

# two hanging ends
fill_poly([(sc(452), sc(620)), (sc(508), sc(620)), (sc(500), sc(758)),
           (sc(446), sc(758))], SCARF)
fill_poly([(sc(560), sc(620)), (sc(614), sc(620)), (sc(628), sc(724)),
           (sc(572), sc(724))], SCARF_DARK)
# knit rows on the ends
for ky in (652, 682, 712, 742):
    thick_line(sc(450), sc(ky), sc(504), sc(ky), sc(2.4), SCARF_DARK, 0.5)
for ky in (648, 676, 702):
    thick_line(sc(564), sc(ky), sc(620), sc(ky), sc(2.4), SCARF_DARK, 0.45)
# tassels at the ends
for tx in range(448, 502, 9):
    thick_line(sc(tx), sc(758), sc(tx + rng.uniform(-3, 3)), sc(778),
               sc(3.0), SCARF, 1.0)
for tx in range(574, 628, 9):
    thick_line(sc(tx), sc(724), sc(tx + rng.uniform(-3, 3)), sc(744),
               sc(3.0), SCARF_DARK, 1.0)
# scarf knot bump
fill_circle(sc(512), sc(612), sc(30), SCARF_DARK, 1.0, soft=1.0)
fill_circle(sc(512), sc(612), sc(22), SCARF, 1.0, soft=1.0)

# ---------------------------------------------------------------- final snowflakes over the scene (light dusting)

for _ in range(60):
    fx = rng.uniform(0, 1024)
    fy = rng.uniform(0, 1024)
    fr = rng.uniform(1.0, 2.6)
    fa = rng.uniform(0.25, 0.6)
    fill_circle(sc(fx), sc(fy), sc(fr), (255, 255, 255), fa, soft=0.8)

# ---------------------------------------------------------------- downsample 2x -> 1024x1024


def downsample():
    out = bytearray(OW * OH * 3)
    for oy in range(OH):
        sy = oy * 2
        for ox in range(OW):
            sx = ox * 2
            acc_r = acc_g = acc_b = 0
            for dy in (0, 1):
                base = ((sy + dy) * W + sx) * 3
                for dx in (0, 1):
                    i = base + dx * 3
                    acc_r += buf[i]
                    acc_g += buf[i + 1]
                    acc_b += buf[i + 2]
            o = (oy * OW + ox) * 3
            out[o] = (acc_r + 2) // 4
            out[o + 1] = (acc_g + 2) // 4
            out[o + 2] = (acc_b + 2) // 4
    return out


# ---------------------------------------------------------------- PNG encode (stdlib zlib, filter 0, level 9)


def png_chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data +
            struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def encode_png(rgb, w, h):
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]
    idat = zlib.compress(bytes(raw), 9)
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr) +
            png_chunk(b"IDAT", idat) + png_chunk(b"IEND", b""))


def main():
    t0 = time.time()
    rgb = downsample()
    png = encode_png(rgb, OW, OH)
    os.makedirs("/output", exist_ok=True)
    path = "/output/entry.png"
    with open(path, "wb") as f:
        f.write(png)
    os.chmod(path, 0o644)
    sha = hashlib.sha256(png).hexdigest()
    dt = time.time() - t0
    print("wrote %s (%d bytes) in %.2fs" % (path, len(png), dt))
    print("sha256: %s" % sha)


if __name__ == "__main__":
    main()
