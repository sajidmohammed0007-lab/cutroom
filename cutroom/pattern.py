"""Draw a synthetic orbital test card as a sequence of RGB scan lines."""

from math import cos, pi, sin, sqrt

WIDTH, HEIGHT, FPS = 360, 640, 24
SECONDS = 6


def stripe(canvas, row, start, stop, ink):
    if not 0 <= row < HEIGHT:
        return
    left, right = max(0, round(start)), min(WIDTH, round(stop))
    if right > left:
        offset = 3 * (WIDTH * row + left)
        canvas[offset : offset + 3 * (right - left)] = ink * (right - left)


def disc(canvas, x, y, radius, colour):
    for dy in range(-radius, radius + 1):
        span = sqrt(radius**2 - dy**2)
        stripe(canvas, int(y) + dy, x - span, x + span, colour(dy / radius))


def orbit(canvas, radius, ink):
    for i in range(1600):
        theta = 2 * pi * i / 1600
        x = 180 + radius * cos(theta)
        y = 295 + radius * sin(theta)
        stripe(canvas, int(y), x, x + 1, ink)


def background():
    canvas = bytearray(WIDTH * HEIGHT * 3)
    for y in range(HEIGHT):
        fade = sin(pi * y / HEIGHT) ** 2
        stripe(canvas, y, 0, WIDTH, bytes((15, int(21 + 26 * fade), int(38 + 31 * fade))))
    for y in range(76, 575, 16):
        for x in range(20, WIDTH, 16):
            stripe(canvas, y, x, x + 1, b"Ei|")
    for radius in (120, 145, 174, 208):
        orbit(canvas, radius, b"Fby")
    return canvas


def glow(t):
    return bytes((255, round(147 - 69 * t), round(97 - 30 * t)))


def frames():
    sky = background()
    for n in range(SECONDS * FPS):
        a = 2 * pi * n / (SECONDS * FPS)
        frame = sky.copy()
        disc(frame, 180, 295, 101, glow)
        for k in range(44):
            # Two moving wave fronts cross the lower limb of the sun.
            for x in range(0, WIDTH, 2):
                y = 327 + 5 * k + 18 * sin(x / 57 + a + k / 13) + 10 * cos(x / 36 - a)
                ink = bytes((16, 42, 61)) if k < 14 else bytes((38, 153 - k, 167 - k))
                stripe(frame, int(y), x, x + 2, ink)
                if k < 14:
                    stripe(frame, int(y) + 1, x, x + 2, ink)
        disc(
            frame,
            180 + 145 * cos(a + 0.72),
            295 + 145 * sin(a + 0.72),
            14,
            lambda _: b"\xfb\xf5\xda",
        )
        disc(
            frame, 180 + 120 * cos(a - 1.7), 295 + 120 * sin(a - 1.7), 5, lambda _: b"\x68\xff\xd6"
        )
        for y in (60, 584):
            stripe(frame, y, 22, 338, b"Tly")
        for y in range(583, 586):
            stripe(frame, y, 22, 22 + 316 * n / (SECONDS * FPS - 1), b"\x68\xff\xd6")
        yield frame
