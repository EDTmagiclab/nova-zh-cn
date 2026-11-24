"""Draws the NOVA Installer icon (4-point star on a dark rounded square) as PNG, ICO and ICNS. Run: python make_icon.py"""
from PIL import Image, ImageDraw, ImageFilter
import math, sys
from pathlib import Path

def star(size):
    S = size * 4                                    # draw large, shrink for smooth edges
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # background: rounded square with a diagonal gradient
    bg = Image.new("RGBA", (S, S))
    px = bg.load()
    c0, c1 = (14, 17, 26), (30, 38, 66)
    for y in range(S):
        for x in range(S):
            t = (x + y) / (2 * S)
            px[x, y] = tuple(int(c0[i] + (c1[i] - c0[i]) * t) for i in range(3)) + (255,)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, S - 1, S - 1), radius=int(S * 0.225), fill=255)
    img.paste(bg, (0, 0), mask)
    # glow
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    cx = cy = S / 2
    def star_poly(r_out, r_in, n=4, rot=-math.pi / 2):
        pts = []
        for i in range(n * 2):
            r = r_out if i % 2 == 0 else r_in
            a = rot + i * math.pi / n
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        return pts
    gd.polygon(star_poly(S * 0.40, S * 0.07), fill=(79, 124, 255, 150))
    glow = glow.filter(ImageFilter.GaussianBlur(S * 0.035))
    img = Image.alpha_composite(img, glow)
    # star with a vertical gradient
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    st = Image.new("RGBA", (S, S))
    sp = st.load()
    a0, a1 = (190, 205, 255), (79, 124, 255)
    for y in range(S):
        t = y / S
        col = tuple(int(a0[i] + (a1[i] - a0[i]) * t) for i in range(3)) + (255,)
        for x in range(S):
            sp[x, y] = col
    smask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(smask).polygon(star_poly(S * 0.36, S * 0.085), fill=255)
    layer.paste(st, (0, 0), smask)
    img = Image.alpha_composite(img, layer)
    return img.resize((size, size), Image.LANCZOS)

out = Path(__file__).parent
big = star(1024)
big.save(out / "icon.png")
sizes = [16, 24, 32, 48, 64, 128, 256]
big.save(out / "icon.ico", sizes=[(s, s) for s in sizes])
try:
    big.save(out / "icon.icns")
except Exception as e:
    print("icns not written:", e, file=sys.stderr)
print("written:", [p.name for p in sorted(out.glob("icon.*"))])
