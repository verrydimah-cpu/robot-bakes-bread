#!/usr/bin/env python3
"""A tiny earnest kitchen robot, dusted in flour, proudly holding a
hilariously lopsided sourdough loaf. Pure-stdlib deterministic renderer:
hand-rolled 2x-supersampled rasterizer + PNG encoder."""
import math
import os
import random
import struct
import zlib

SS = 2
W = 1024 * SS
H = 1024 * SS


def mix(a, b, t):
    return (int(a[0] + (b[0] - a[0]) * t),
            int(a[1] + (b[1] - a[1]) * t),
            int(a[2] + (b[2] - a[2]) * t))


class Canvas:
    def __init__(self):
        self.buf = bytearray(W * H * 3)

    def span(self, y, x0, x1, col):
        if y < 0 or y >= H:
            return
        x0 = max(0, int(x0)); x1 = min(W - 1, int(x1))
        if x1 < x0:
            return
        i = (y * W + x0) * 3
        n = x1 - x0 + 1
        self.buf[i:i + n * 3] = bytes(col) * n

    _lut_cache = {}

    def blend_span(self, y, x0, x1, col, alpha):
        if y < 0 or y >= H or alpha <= 0:
            return
        x0 = max(0, int(x0)); x1 = min(W - 1, int(x1))
        if x1 < x0:
            return
        key = (col, round(alpha, 3))
        tables = self._lut_cache.get(key)
        if tables is None:
            ia = 1.0 - alpha
            tables = tuple(bytes(int(v * ia + ch * alpha) for v in range(256))
                           for ch in col)
            self._lut_cache[key] = tables
        buf = self.buf
        i = (y * W + x0) * 3
        n = x1 - x0 + 1
        for ch in range(3):
            seg = bytes(buf[i + ch:i + ch + n * 3:3]).translate(tables[ch])
            buf[i + ch:i + ch + n * 3:3] = seg

    # color spec: tuple = solid, (top, bottom) = vertical gradient
    def row_color(self, spec, y, y0, y1):
        if isinstance(spec[0], tuple):
            t = 0.0 if y1 <= y0 else (y - y0) / (y1 - y0)
            return mix(spec[0], spec[1], max(0.0, min(1.0, t)))
        return spec

    def poly(self, pts, spec, alpha=1.0):
        pts = [(x * SS, y * SS) for x, y in pts]
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys)), int(max(ys))
        n = len(pts)
        for y in range(y0, y1 + 1):
            yy = y + 0.5
            xs = []
            for i in range(n):
                x1, yy1 = pts[i]
                x2, yy2 = pts[(i + 1) % n]
                if (yy1 <= yy < yy2) or (yy2 <= yy < yy1):
                    xs.append(x1 + (yy - yy1) / (yy2 - yy1) * (x2 - x1))
            if len(xs) < 2:
                continue
            xs.sort()
            col = self.row_color(spec, y, y0, y1)
            for k in range(0, len(xs) - 1, 2):
                if alpha >= 1.0:
                    self.span(y, xs[k], xs[k + 1], col)
                else:
                    self.blend_span(y, xs[k], xs[k + 1], col, alpha)

    def ellipse(self, cx, cy, rx, ry, spec, alpha=1.0, rot=0.0):
        if rot:
            pts = []
            ca, sa = math.cos(rot), math.sin(rot)
            for i in range(56):
                a = i / 56 * 2 * math.pi
                ex, ey = math.cos(a) * rx, math.sin(a) * ry
                pts.append((cx + ex * ca - ey * sa, cy + ex * sa + ey * ca))
            self.poly(pts, spec, alpha)
            return
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        y0, y1 = int(cy - ry), int(cy + ry)
        for y in range(y0, y1 + 1):
            t = (y + 0.5 - cy) / ry
            if abs(t) >= 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            col = self.row_color(spec, y, y0, y1)
            if alpha >= 1.0:
                self.span(y, cx - dx, cx + dx, col)
            else:
                self.blend_span(y, cx - dx, cx + dx, col, alpha)

    def circle(self, cx, cy, r, spec, alpha=1.0):
        self.ellipse(cx, cy, r, r, spec, alpha)

    def rrect(self, x, y, w, h, r, spec, alpha=1.0):
        pts = []
        for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                           (x + r, y + h - r, 90), (x + r, y + r, 180)):
            for i in range(9):
                a = math.radians(a0 + i * 11.25)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        self.poly(pts, spec, alpha)

    def line(self, p1, p2, width, col, alpha=1.0):
        x1, y1 = p1; x2, y2 = p2
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(2, int(dist / max(2.0, width * 0.35)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t,
                        width / 2, col, alpha)

    def stroke(self, pts, width, col, closed=False, alpha=1.0):
        seq = list(pts) + ([pts[0]] if closed else [])
        for a, b in zip(seq, seq[1:]):
            self.line(a, b, width, col, alpha)

    def bezier(self, p0, p1, p2, p3, width, col, alpha=1.0):
        prev = p0
        for i in range(1, 41):
            t = i / 40
            mt = 1 - t
            x = mt**3 * p0[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t**3 * p3[0]
            y = mt**3 * p0[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t**3 * p3[1]
            self.line(prev, (x, y), width, col, alpha)
            prev = (x, y)

    def bezier_pts(self, p0, p1, p2, p3, n=24):
        out = []
        for i in range(n + 1):
            t = i / n
            mt = 1 - t
            out.append((mt**3 * p0[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t**3 * p3[0],
                        mt**3 * p0[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t**3 * p3[1]))
        return out

    def shape(self, outline_pts, spec, outline_col=None, outline_w=7):
        if outline_col:
            self.stroke(outline_pts, outline_w * 2, outline_col, closed=True)
        self.poly(outline_pts, spec)


# palette
INK = (74, 44, 32)
CREAM = (255, 246, 226)
TEAL = (64, 158, 150)
TEAL_D = (38, 110, 108)
TEAL_L = (140, 216, 202)
ORANGE = (238, 128, 62)
RED = (205, 74, 60)
PINK = (248, 158, 142)
WHITE = (255, 252, 244)
FLOUR = (255, 250, 238)


def heart(c, cx, cy, s, col, alpha=1.0):
    pts = []
    for i in range(40):
        t = i / 40 * 2 * math.pi
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((cx + x * s / 16, cy - y * s / 16))
    c.poly(pts, col, alpha)


def star(c, cx, cy, r, col, alpha=1.0):
    pts = []
    for i in range(8):
        a = i * math.pi / 4 - math.pi / 2
        rr = r if i % 2 == 0 else r * 0.32
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    c.poly(pts, col, alpha)


def flour_dust(c, rng, cx, cy, spread_x, spread_y, count, rmax=5, alpha=0.85):
    for _ in range(count):
        x = cx + rng.gauss(0, spread_x)
        y = cy + rng.gauss(0, spread_y)
        r = rng.uniform(1.2, rmax)
        c.ellipse(x, y, r * rng.uniform(1.0, 2.0), r, FLOUR, alpha * rng.uniform(0.5, 1.0))


def draw():
    c = Canvas()
    rng = random.Random(20261217)

    # ---- background wall ----
    for y in range(H):
        t = y / H
        col = mix((252, 231, 196), (240, 196, 144), t)
        c.span(y, 0, W - 1, col)
    # warm sun glow behind robot
    for i in range(26, 0, -1):
        c.ellipse(512, 470, 190 + i * 14, 190 + i * 14, (255, 240, 200), 0.045)
    # wall tiles hint (very faint horizontal lines)
    for ty in range(120, 820, 92):
        c.line((0, ty), (1024, ty), 2, (226, 178, 128), 0.35)

    # arched window, left
    win = [(96, 470), (96, 250)]
    win += c.bezier_pts((96, 250), (96, 140), (160, 108), (196, 108), 14)[1:]
    win += c.bezier_pts((196, 108), (232, 108), (296, 140), (296, 250), 14)[1:]
    win += [(296, 470)]
    c.shape(win, ((214, 238, 238), (250, 236, 196)), (196, 138, 92), 6)
    c.line((196, 116), (196, 470), 7, (196, 138, 92))
    c.line((98, 300), (294, 300), 7, (196, 138, 92))
    c.circle(148, 196, 30, (255, 214, 120), 0.9)
    c.ellipse(238, 210, 42, 17, WHITE, 0.75)
    c.ellipse(262, 196, 30, 15, WHITE, 0.75)
    c.rrect(82, 466, 228, 18, 8, (176, 116, 72))
    # tiny plant on sill
    c.poly([(238, 466), (248, 432), (282, 432), (292, 466)], (198, 96, 66))
    for dx, dy in ((-14, -34), (0, -46), (15, -32)):
        c.ellipse(265 + dx, 432 + dy + 14, 9, 20, (96, 158, 92), rot=dx * 0.02)

    # shelf with jars, right
    c.rrect(742, 300, 238, 16, 7, (176, 116, 72))
    c.line((772, 316), (772, 344), 8, (150, 96, 58))
    c.line((950, 316), (950, 344), 8, (150, 96, 58))
    for jx, jh, jcol in ((772, 78, (240, 214, 170)), (838, 102, (222, 236, 226)),
                         (908, 66, (246, 220, 196))):
        c.rrect(jx, 300 - jh, 52, jh, 12, jcol)
        c.rrect(jx + 4, 292 - jh, 44, 14, 6, (176, 116, 72))
        c.ellipse(jx + 26, 300 - jh * 0.45, 15, 11, WHITE, 0.55)
    # hanging utensils, right (faint, simple)
    c.line((806, 386), (806, 452), 6, (170, 120, 84), 0.8)
    c.ellipse(806, 472, 17, 24, (196, 150, 104), 0.85)
    c.line((892, 386), (892, 448), 6, (170, 120, 84), 0.8)
    c.rrect(876, 448, 32, 40, 8, (196, 150, 104), 0.85)

    # ---- counter ----
    c.poly([(0, 828), (1024, 828), (1024, 1024), (0, 1024)],
           ((196, 126, 76), (150, 88, 52)))
    c.poly([(0, 828), (1024, 828), (1024, 852), (0, 852)], (222, 154, 96))
    c.line((0, 828), (1024, 828), 5, (128, 76, 44))
    for px in (150, 360, 640, 860):
        c.line((px, 856), (px - 26, 1024), 4, (140, 86, 50), 0.55)
    # checked cloth under robot
    cloth = [(252, 846), (772, 846), (828, 964), (196, 964)]
    c.poly(cloth, (250, 240, 222))
    for i in range(7):
        x = 300 + i * 74
        c.line((x, 848), (x - 18 + i * 6, 962), 13, RED, 0.32)
    for yy in (878, 916):
        c.line((228, yy), (800, yy), 13, RED, 0.32)
    c.stroke(cloth, 5, (196, 150, 110), closed=True)

    # soft shadow under robot
    for i in range(14, 0, -1):
        c.ellipse(512, 902, 190 + i * 9, 30 + i * 2.2, (96, 52, 34), 0.05)

    # rolling pin, left on counter
    c.line((96, 916), (252, 884), 34, ((232, 188, 140), (206, 156, 104)))
    c.line((96, 916), (252, 884), 34, INK, 0.0)
    c.line((70, 922), (100, 915), 15, (168, 104, 62))
    c.line((248, 885), (282, 877), 15, (168, 104, 62))
    flour_dust(c, rng, 180, 930, 80, 12, 40, 4, 0.7)
    # small flour bowl, right
    c.poly(c.bezier_pts((806, 884), (816, 936), (856, 952), (884, 952), 16) +
           c.bezier_pts((884, 952), (912, 952), (952, 936), (962, 884), 16)[1:],
           ((120, 176, 196), (84, 138, 164)))
    c.ellipse(884, 884, 78, 17, (84, 138, 164))
    c.ellipse(884, 880, 66, 13, FLOUR)
    c.ellipse(868, 868, 34, 15, FLOUR)
    flour_dust(c, rng, 884, 952, 70, 8, 34, 4, 0.75)

    # ---- robot legs & shoes ----
    for lx, shoe_x in ((452, 438), (572, 588)):
        c.line((lx, 776), (lx, 856), 40, TEAL_D)
        c.line((lx - 9, 786), (lx - 9, 848), 10, TEAL_L, 0.8)
    # left shoe flat, right shoe toe-tapping (proud little stance)
    for sx, sy, tilt in ((432, 866, 0), (604, 860, -10)):
        shoe = c.bezier_pts((sx - 40, sy + 14), (sx - 48, sy - 22),
                            (sx - 18, sy - 34), (sx + 8, sy - 30 + tilt), 12)
        shoe += c.bezier_pts((sx + 8, sy - 30 + tilt), (sx + 44, sy - 24 + tilt),
                             (sx + 64, sy - 4 + tilt), (sx + 62, sy + 14 + tilt), 12)[1:]
        shoe += [(sx - 40, sy + 14)]
        c.shape(shoe, ((232, 104, 80), (192, 66, 52)), (128, 52, 42), 4)
        c.ellipse(sx + 44, sy + 2 + tilt, 19, 13, CREAM, 0.95, rot=tilt * 0.01)
        c.line((sx - 44, sy + 14), (sx + 60, sy + 14 + tilt), 7, (128, 52, 42))
        c.line((sx - 22, sy - 24), (sx + 2, sy - 12 + tilt), 5, WHITE, 0.8)
        c.line((sx - 8, sy - 26 + tilt), (sx + 14, sy - 14 + tilt), 5, WHITE, 0.8)
    flour_dust(c, rng, 440, 862, 34, 8, 22, 3.6)
    flour_dust(c, rng, 600, 852, 34, 8, 22, 3.6)

    # ---- arms (behind loaf, hands drawn later over it) ----
    # left arm raised high to the tall side, right arm lower under the droop
    c.line((404, 566), (250, 664), 46, TEAL_D)
    c.line((250, 664), (284, 604), 42, TEAL)
    c.line((620, 566), (792, 652), 46, TEAL_D)
    c.line((792, 652), (748, 692), 42, TEAL)
    c.circle(250, 664, 27, ORANGE)
    c.circle(792, 652, 27, ORANGE)
    c.circle(250, 664, 12, (255, 196, 120))
    c.circle(792, 652, 12, (255, 196, 120))
    flour_dust(c, rng, 262, 640, 30, 30, 26, 4)

    # ---- body ----
    body = []
    body += c.bezier_pts((398, 520), (372, 640), (386, 760), (430, 800), 18)
    body += c.bezier_pts((430, 800), (478, 824), (548, 824), (596, 800), 14)[1:]
    body += c.bezier_pts((596, 800), (640, 760), (654, 640), (628, 520), 18)[1:]
    body += c.bezier_pts((628, 520), (570, 492), (456, 492), (398, 520), 14)[1:]
    c.shape(body, ((110, 196, 186), (52, 140, 138)), INK, 6)
    c.ellipse(448, 620, 34, 120, WHITE, 0.20, rot=0.10)   # enamel sheen
    # shoulder caps
    c.circle(404, 562, 40, ((238, 150, 84), (214, 108, 54)))
    c.circle(622, 562, 40, ((238, 150, 84), (214, 108, 54)))
    # neck + collar
    c.rrect(478, 470, 68, 44, 12, (120, 130, 138))
    c.ellipse(512, 522, 92, 26, RED)
    c.ellipse(512, 514, 92, 24, (224, 96, 80))

    # apron (visible below / beside the loaf)
    apron = [(428, 586), (598, 586), (632, 792), (394, 792)]
    c.shape(apron, ((255, 250, 238), (238, 226, 202)), (196, 168, 132), 4)
    c.line((452, 586), (486, 528), 15, WHITE)
    c.line((574, 586), (540, 528), 15, WHITE)
    c.rrect(466, 740, 94, 48, 12, (246, 238, 220))
    c.stroke([(466, 740), (560, 740), (560, 788), (466, 788)], 4,
             (196, 168, 132), closed=True)
    heart(c, 513, 762, 15, RED, 0.9)
    flour_dust(c, rng, 513, 700, 78, 52, 60, 4.6, 0.8)
    # floury handprint on apron
    c.ellipse(448, 668, 17, 21, FLOUR, 0.9)
    for fx, fy in ((430, 640), (444, 632), (458, 634), (468, 646)):
        c.ellipse(fx, fy, 6, 13, FLOUR, 0.9)

    # ---- head ----
    # ear dials
    c.circle(356, 382, 34, ((238, 150, 84), (206, 102, 50)))
    c.circle(668, 382, 34, ((238, 150, 84), (206, 102, 50)))
    c.circle(356, 382, 15, (255, 206, 140))
    c.circle(668, 382, 15, (255, 206, 140))
    head = []
    head += c.bezier_pts((512, 238), (640, 238), (676, 306), (672, 392), 20)
    head += c.bezier_pts((672, 392), (668, 468), (600, 502), (512, 502), 16)[1:]
    head += c.bezier_pts((512, 502), (424, 502), (356, 468), (352, 392), 16)[1:]
    head += c.bezier_pts((352, 392), (348, 306), (384, 238), (512, 238), 20)[1:]
    c.shape(head, ((168, 224, 212), (96, 182, 174)), INK, 6)
    # face plate
    face = []
    face += c.bezier_pts((512, 282), (618, 282), (642, 340), (638, 404), 18)
    face += c.bezier_pts((638, 404), (634, 464), (580, 484), (512, 484), 14)[1:]
    face += c.bezier_pts((512, 484), (444, 484), (390, 464), (386, 404), 14)[1:]
    face += c.bezier_pts((386, 404), (382, 340), (406, 282), (512, 282), 18)[1:]
    c.poly(face, ((255, 248, 230), (252, 232, 200)))
    c.ellipse(430, 330, 30, 62, WHITE, 0.35, rot=0.25)   # sheen
    # rivets
    for rx, ry in ((382, 300), (642, 300), (382, 452), (642, 452)):
        c.circle(rx, ry, 7, TEAL_D)
        c.circle(rx - 2, ry - 2, 2.6, TEAL_L)
    # rosy cheeks
    c.ellipse(432, 424, 30, 17, PINK, 0.75)
    c.ellipse(592, 424, 30, 17, PINK, 0.75)
    # eyes: big, glossy, glancing proudly up-left toward the tall side
    for ex in (462, 562):
        c.ellipse(ex, 382, 27, 34, (52, 38, 34))
        c.ellipse(ex - 6, 372, 17, 22, (84, 58, 48))
        c.circle(ex - 9, 364, 9, WHITE)
        c.circle(ex + 8, 394, 4.5, WHITE, 0.9)
    # raised earnest eyebrows
    c.bezier((428, 336), (448, 320), (476, 318), (494, 330), 9, INK)
    c.bezier((530, 330), (548, 318), (576, 320), (596, 336), 9, INK)
    # proud open smile with tongue
    mouth = c.bezier_pts((472, 432), (486, 466), (538, 466), (552, 432), 18)
    mouth += c.bezier_pts((552, 432), (532, 446), (492, 446), (472, 432), 12)[1:]
    c.poly(mouth, (122, 52, 44))
    c.ellipse(512, 452, 22, 10, (240, 128, 122))
    c.bezier((472, 432), (486, 466), (538, 466), (552, 432), 6, INK)
    # tiny nose rivet
    c.circle(512, 414, 6, ORANGE)
    # flour smudge on cheek + chin
    flour_dust(c, rng, 606, 448, 18, 10, 18, 3.8, 0.9)
    flour_dust(c, rng, 414, 372, 16, 26, 24, 4, 0.9)

    # ---- chef hat, tilted jauntily ----
    hat_cx, hat_cy = 500, 232
    for dx, dy, r in ((-96, 6, 62), (-38, -34, 74), (34, -40, 78),
                      (98, -2, 60), (0, -6, 82)):
        c.circle(hat_cx + dx, hat_cy + dy - dx * 0.10, r,
                 ((255, 253, 246), (238, 228, 210)))
    for dx, dy, r in ((-96, 6, 62), (98, -2, 60)):
        c.ellipse(hat_cx + dx, hat_cy + dy - dx * 0.10 + r * 0.55,
                  r * 0.8, r * 0.34, (232, 218, 196), 0.8)
    c.ellipse(hat_cx - 30, hat_cy - 66, 56, 30, WHITE, 0.8, rot=-0.15)
    # hat band (slanted)
    band = [(392, 252), (620, 228), (626, 282), (398, 306)]
    c.shape(band, ((255, 250, 240), (236, 224, 200)), (204, 182, 148), 4)
    for bx in (462, 528, 586):
        c.line((bx, 252 - (bx - 440) * 0.10), (bx + 3, 292 - (bx - 440) * 0.10),
               4, (228, 212, 182), 0.8)
    flour_dust(c, rng, 510, 190, 110, 40, 46, 4.6, 0.9)
    # a flour puff escaping the hat
    for dx, dy, r in ((150, -86, 20), (178, -104, 14), (128, -108, 12)):
        c.circle(hat_cx + dx, hat_cy + dy, r, FLOUR, 0.85)

    # ---- THE LOAF: hilariously lopsided ----
    # Tall proud dome on the left, sagging droopy slide down to the right.
    loaf = []
    loaf += c.bezier_pts((292, 700), (252, 622), (256, 536), (316, 486), 20)
    loaf += c.bezier_pts((316, 486), (368, 442), (448, 440), (516, 482), 18)[1:]
    loaf += c.bezier_pts((516, 482), (606, 538), (700, 566), (756, 618), 18)[1:]
    loaf += c.bezier_pts((756, 618), (792, 652), (784, 700), (724, 722), 14)[1:]
    loaf += c.bezier_pts((724, 722), (580, 758), (410, 756), (336, 726), 16)[1:]
    loaf += c.bezier_pts((336, 726), (308, 720), (296, 712), (292, 700), 10)[1:]
    # soft shadow the loaf casts on the apron
    c.ellipse(520, 748, 240, 26, (150, 110, 70), 0.35)
    c.shape(loaf, ((238, 176, 96), (176, 104, 48)), (110, 62, 34), 6)
    # darker baked base band
    base = c.bezier_pts((282, 676), (420, 716), (640, 718), (772, 668), 20)
    base += c.bezier_pts((772, 668), (786, 700), (752, 728), (700, 736), 12)[1:]
    base += c.bezier_pts((700, 736), (540, 752), (392, 748), (318, 726), 14)[1:]
    base += c.bezier_pts((318, 726), (292, 712), (284, 694), (282, 676), 10)[1:]
    c.poly(base, (168, 96, 44), 0.55)
    # golden sheen on the tall dome
    c.ellipse(392, 510, 96, 52, (255, 214, 140), 0.38, rot=-0.35)
    c.ellipse(352, 492, 44, 22, (255, 236, 186), 0.45, rot=-0.35)
    # sagging fold lines on the droopy right side
    c.bezier((600, 618), (660, 648), (716, 668), (758, 690), 8, (146, 82, 38), 0.6)
    c.bezier((560, 660), (640, 688), (712, 700), (752, 706), 6, (146, 82, 38), 0.42)
    # scoring slashes: pointed leaf-shaped cuts marching down the slope,
    # opening wider as the loaf droops
    def slash(cx, cy, ang, length, width):
        for scale, col, dy in ((1.0, (146, 82, 38), 3), (0.86, (252, 228, 178), 0),
                               (0.55, (255, 242, 210), -2)):
            pts = []
            for i in range(25):
                t = i / 24
                along = (t - 0.5) * length * scale
                across = math.sin(t * math.pi) * width * scale
                pts.append((cx + along * math.cos(ang) - across * math.sin(ang),
                            cy + dy + along * math.sin(ang) + across * math.cos(ang)))
            for i in range(24, -1, -1):
                t = i / 24
                along = (t - 0.5) * length * scale
                across = -math.sin(t * math.pi) * width * 0.45 * scale
                pts.append((cx + along * math.cos(ang) - across * math.sin(ang),
                            cy + dy + along * math.sin(ang) + across * math.cos(ang)))
            c.poly(pts, col)
    slash(392, 502, -0.28, 118, 17)
    slash(492, 532, 0.05, 124, 19)
    slash(592, 578, 0.38, 126, 21)
    slash(684, 630, 0.55, 112, 19)
    # toasted crust speckles + flour dusting over the crust
    def in_loaf(x, y):
        inside = False
        for (x1, y1), (x2, y2) in zip(loaf, loaf[1:] + loaf[:1]):
            if (y1 <= y < y2) or (y2 <= y < y1):
                if x < x1 + (y - y1) / (y2 - y1) * (x2 - x1):
                    inside = not inside
        return inside
    for _ in range(240):
        x = rng.uniform(300, 750)
        top = 452 + max(0, x - 430) * 0.55
        y = rng.uniform(top + 26, 716)
        if in_loaf(x, y):
            c.ellipse(x, y, rng.uniform(1.5, 4), rng.uniform(1, 2.6),
                       (150, 88, 42), 0.35)
    flour_dust(c, rng, 420, 486, 110, 30, 70, 5, 0.7)
    flour_dust(c, rng, 640, 596, 100, 34, 46, 4.6, 0.55)

    # forearms wrap in front of the loaf's edges, elbows out
    c.line((238, 672), (278, 612), 40, TEAL)
    c.line((228, 660), (264, 606), 11, TEAL_L, 0.8)
    c.circle(238, 672, 23, ORANGE)
    c.circle(238, 672, 10, (255, 196, 120))
    c.line((800, 658), (754, 694), 40, TEAL)
    c.line((792, 646), (752, 678), 11, TEAL_L, 0.8)
    c.circle(800, 658, 23, ORANGE)
    c.circle(800, 658, 10, (255, 196, 120))
    flour_dust(c, rng, 252, 646, 20, 24, 20, 3.8, 0.85)

    # ---- hands gripping the loaf ----
    # left hand under tall side, fingers curled over the crust
    c.ellipse(272, 614, 34, 40, ((150, 206, 196), (104, 172, 164)), rot=0.2)
    for fx, fy, rot in ((252, 574, -0.5), (272, 562, -0.2), (294, 566, 0.15)):
        c.ellipse(fx, fy, 13, 24, (150, 206, 196), rot=rot)
    c.bezier((262, 566), (258, 592), (258, 614), (264, 636), 4, TEAL_D, 0.8)
    c.bezier((284, 568), (282, 594), (284, 618), (290, 638), 4, TEAL_D, 0.8)
    flour_dust(c, rng, 272, 600, 20, 24, 22, 4.0, 0.9)
    # right hand propping up the droopy tip from below
    c.ellipse(748, 700, 38, 32, ((150, 206, 196), (104, 172, 164)), rot=-0.3)
    for fx, fy, rot in ((716, 676, -0.4), (744, 666, -0.1), (772, 674, 0.3)):
        c.ellipse(fx, fy, 12, 22, (150, 206, 196), rot=rot)
    c.bezier((730, 664), (728, 688), (730, 708), (736, 724), 4, TEAL_D, 0.8)
    c.bezier((758, 666), (758, 690), (760, 710), (766, 724), 4, TEAL_D, 0.8)
    flour_dust(c, rng, 748, 692, 22, 16, 22, 4.0, 0.9)

    # steam curls + proud sparkles/hearts
    for sx, sy, sc in ((326, 482, 0.72), (706, 540, 0.75)):
        pts = []
        for i in range(31):
            t = i / 30
            pts.append((sx + math.sin(t * 5.2) * 16 * sc, sy - t * 92 * sc))
        c.stroke(pts, 9 * sc, WHITE, alpha=0.55)
    heart(c, 838, 452, 19, (240, 120, 110), 0.9)
    heart(c, 792, 392, 13, RED, 0.75)
    star(c, 238, 300, 20, (250, 196, 84))
    star(c, 856, 556, 17, (250, 196, 84))
    star(c, 168, 560, 14, (250, 196, 84), 0.9)

    # flour motes drifting in the warm light
    flour_dust(c, rng, 512, 520, 330, 260, 70, 3.0, 0.38)
    return c


def encode_png(c):
    # 2x box downsample + gentle vignette
    out = bytearray(1024 * 1024 * 3)
    buf = c.buf
    row = W * 3
    for y in range(1024):
        dy = (y - 512) / 512
        base0 = (2 * y) * row
        base1 = base0 + row
        obase = y * 1024 * 3
        for x in range(1024):
            dx = (x - 512) / 512
            vig = 1.0 - 0.16 * max(0.0, dx * dx + dy * dy - 0.55)
            i0 = base0 + 6 * x
            i1 = base1 + 6 * x
            o = obase + 3 * x
            out[o] = int((buf[i0] + buf[i0 + 3] + buf[i1] + buf[i1 + 3]) * 0.25 * vig)
            out[o + 1] = int((buf[i0 + 1] + buf[i0 + 4] + buf[i1 + 1] + buf[i1 + 4]) * 0.25 * vig)
            out[o + 2] = int((buf[i0 + 2] + buf[i0 + 5] + buf[i1 + 2] + buf[i1 + 5]) * 0.25 * vig)
    raw = bytearray()
    stride = 1024 * 3
    for y in range(1024):
        raw.append(0)
        raw += out[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", 1024, 1024, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    png = encode_png(draw())
    with open(os.path.join(out_dir, "entry.png"), "wb") as f:
        f.write(png)


if __name__ == "__main__":
    main()
