"""Draws the pixel characters. Needs only Python. Run it after changing a part:

    python3 ui/pixels/draw.py

It writes ui/src/pixels.png, one row per look and one column per frame, and
ui/src/pixels.json with the rows and the frames and timings of each pose.
"""
import json
import struct
import zlib
from pathlib import Path

N = 24
PAL = {'o': '#241a2e',
       'b': '#7fa2ff', 'B': '#2f5fe6', 'd': '#1a3a9c', 'k': '#101a3c', 'e': '#c9f1ff', 'q': '#4a6aa8',
       'L': '#ff9a56', 'F': '#e0662a', 'f': '#a13d12', 'c': '#ffeeda', 'C': '#e8c6a4', 'n': '#2b1420',
       'r': '#e07ab0', 'R': '#b8407f', 'm': '#7f2456',
       'w': '#ffffff', 'W': '#cfd3de', 'g': '#8d93a6', 'G': '#5c6176',
       's': '#5cc3f2', 't': '#178a55',
       'y': '#ffd24a', 'Y': '#d99a1c'}

ROBOT = ["......oo......",
         ".....oeeo.....",
         "......oo......",
         ".oooooooooooo.",
         "obbbbbbbbbbbbo",
         "obBBBBBBBBBBdo",
         "obkkkkkkkkkkdo",
         "obkkkkkkkkkkdo",
         "obkkkkkkkkkkdo",
         "obkkkkkkkkkkdo",
         "oBBBBBBBBBBddo",
         ".oooooooooooo."]
FOX = [".oo..........oo.",
       "oLFo........oFFo",
       "oLfFo......oFfFo",
       "oLfFFooooooFFfFo",
       "oLFLLLLLLLLFFFFo",
       "oLFFFFFFFFFFFFfo",
       "oFFFFFFFFFFFFFfo",
       "oFFFFFFFFFFFFFfo",
       "occcccFnnFcccCCo",
       ".occccccccccCCo.",
       "..oooooooooooo.."]
HAT = ["...oooooo...",
       "..owwwwwWo..",
       ".owwWwwWwWo.",
       ".owwWwwWwWo.",
       "oWWWWWWWWWgo",
       "oooooooooooo"]
BODY = {'robot': ["obBBBBBBdo", "obBeeBBBdo", "oBBBBBBddo", "oooooooooo"],
        'fox': ["oLFccccFfo", "oLFccccFfo", "oFFFccFFfo", "oooooooooo"]}
TAIL = [["..ooo.", ".occCo", ".occCo", "oLFFfo", "oLFfo.", "oFfo.."],
        [".ooo..", "occCo.", "occCo.", "oLFFo.", "oLFFfo", "oFffo."]]
LAPTOP = [".oooooooooooo.",
          "oWWWWWWWWWWWgo",
          "oWggggggggggGo",
          "oWggggggggggGo",
          "oWgggg##ggggGo",
          "oWggggggggggGo",
          "oGGGGGGGGGGGGo",
          "oooooooooooooo"]
BATON = [".oo.", "oLFo", "oLFo", "oFfo", "owWo", "obBo", "obBo", "oBdo", ".oo."]
BANG = [".yyy.", "yyoyy", "yyoyy", "yyoyy", "yyyyy", "yyoyY", ".YYY."]
ZED = [["qqqqq", "...q.", "..q..", ".q...", "qqqqq"],
       ["qqq", ".q.", "qqq"]]
CAP = ["..oooooooo..",
       ".oggGGGGGGo.",
       "ogGGGyyGGGGo",
       "oGGGGGGGGGGo",
       "oooooooooooo",
       "ogggggggggGo",
       ".oooooooooo."]
CLIP = ["...oggo...", "oyyyggyyYo", "oywwwwwwYo", "oywGGGwwYo", "oywwwwwwYo", "oywGGGGwYo", "oywwwwwwYo", "oooooooooo"]
CLIP_OK = CLIP[:3] + ["oywwwwtwYo", "oywtwtwwYo", "oywwtwwwYo", "oywwwwwwYo", "oooooooooo"]
PAPER = ["oooooooooo", "owwwwwwoWo", "owGGGGwooo", "owwwwwwwwo", "owGGGGGGwo", "owwwwwwwwo", "owGGGGwtwo", "oooooooooo"]
PEN = ["...oo", "..oyo", ".oyo.", ".oo.."]
SWEAT = [".s.", "sse", ".s."]
SPARK = [".y.", "ywy", ".y."]
BERET = ["......oo....",
         "..ooooooooo.",
         ".orrRRRRRRRo",
         "orrRRRRRRRRo",
         "oRRRRRRRRmmo",
         ".oooooooooo."]
BAND = ["...oooooooooo...",
        "..ogggggggggGo..",
        ".ogoooooooooogo."]
CUP = ["ooo", "ogo", "wgo", "wgo", "ogo", "ooo"]


class Frame:
    def __init__(self):
        self.g = [['.'] * N for _ in range(N)]

    def put(self, part, x, y, **swap):
        for j, row in enumerate(part):
            for i, ch in enumerate(row):
                ch = swap.get('mark', 'w') if ch == '#' else ch
                if ch != '.' and 0 <= x + i < N and 0 <= y + j < N:
                    self.g[y + j][x + i] = ch

    def rows(self):
        return [''.join(r) for r in self.g]


def eyes(f, who, x, y, look, glasses):
    """x, y: top left of the head. look: open, shut, happy, down, left, right."""
    robot = who == 'robot'
    ink = 'e' if robot else 'n'
    left, right, top = (x + 4, x + 8, y + 7) if robot else (x + 4, x + 10, y + 6)
    if glasses:
        for ex in (left, right):
            f.put([row.replace("c", "k") if robot else row for row in (".ww.", "wccw", "wccw", ".ww.")], ex - 1, top - 1)
        f.put(["WW"], left + 3, top)
    dx = {'left': -1, 'right': 1}.get(look, 0)
    for ex in (left, right):
        if look == 'shut':
            f.put([('q' if robot else ink) * 2], ex, top + 1)
        elif look == 'happy':
            # An arch, three wide, reads as a smile at this size.
            f.put([ink * 2] if glasses else ["." + ink + ".", ink + "." + ink], ex, top)
        elif look == 'down':
            f.put([ink * 2], ex, top + 1)
        else:
            f.put([ink * 2, ink * 2], ex + (0 if glasses else dx), top)


def limb(who):
    return ('b', 'B', 'B') if who == 'robot' else ('L', 'F', 'c')


def arm_down(f, who, x, y, side):
    a, b, hand = limb(who)
    f.put(["oo.", "o" + b + "o", "o" + hand + "o", ".o."] if side < 0 else [".oo", "o" + b + "o", "o" + hand + "o", ".o."], x, y)


def arm_up(f, who, y, tilt=0, side=-1):
    """Raised arm outside the head. y is the shoulder row."""
    a, b, hand = limb(who)
    pts = [".ooo.", "o" + hand * 3 + "o", "o" + hand * 3 + "o", ".o" + b + "o.", ".o" + a + b + "o", "..o" + b + b, "...oo"]
    if side > 0:
        pts = [r[::-1] for r in pts]
    f.put(pts, (0 + tilt) if side < 0 else (N - 5 - tilt), y - 6)


def draw(who, hat=False, glasses=False, cap=False, beret=False, phones=False, pose='stand', look='open', lift=0, legs=0, tail=0,
         arms=('down', 'down'), hands=(0, 0), extras=(), dim=False):
    f = Frame()
    robot = who == 'robot'
    hx = 5 if robot else 4
    drop = {'stand': 0, 'sit': 1, 'laptop': 0, 'sleep': 5}[pose]
    head_h = 12 if robot else 11
    body_y = 18 + drop - lift
    head_y = body_y - head_h
    if not robot:
        f.put(TAIL[tail], 16, min(body_y - 1, 18) if pose != 'sleep' else 17)
    if pose != 'sleep':
        shoe = 'd' if robot else 'f'
        if pose == 'stand':
            for i, lx in enumerate((8, 13)):
                up = 1 if legs == i + 1 else 0
                f.put(["o" + shoe + "o", "ooo"], lx, 22 - lift - up)
        f.put(BODY[who], 7, body_y)
        if pose == 'sit':
            for lx in (6, 13):
                f.put([".ooo", "o" + shoe * 2 + "o", ".ooo"], lx, 21)
    if arms[0] == 'down' and pose in ('stand', 'sit'):
        arm_down(f, who, 5, body_y, -1)
    if arms[1] == 'down' and pose in ('stand', 'sit') :
        arm_down(f, who, 16, body_y, 1)
    f.put(ROBOT if robot else FOX, hx, head_y)
    if dim and robot:
        f.put(["oqqo"], hx + 5, head_y + 1)
    if hat:
        f.put(HAT, hx + (1 if robot else 2), head_y - (0 if robot else 1))
    if beret:
        f.put(BERET, hx + (1 if robot else 2), head_y - (0 if robot else 1))
    if cap:
        f.put(CAP, hx + (1 if robot else 2), head_y - (0 if robot else 2))
    eyes(f, who, hx, head_y, look, glasses)
    if phones:
        side = 1 if robot else 0
        f.put(BAND, 4, head_y + (1 if robot else 1))
        for x, cup in ((3, CUP), (18, [c[::-1] for c in CUP])):
            f.put(cup, x, head_y + 5 + side)
    if arms[0].startswith('up'):
        arm_up(f, who, body_y + 1 - (head_h - 11), int(arms[0][2:] or 0))
    if arms[1].startswith('up'):
        arm_up(f, who, body_y + 1 - (head_h - 11), int(arms[1][2:] or 0), 1)
    if pose == 'laptop':
        f.put(LAPTOP, 5, 16, mark='b' if robot else 'L')
        hand = limb(who)[2]
        for x, up in zip((2, 18), hands):
            f.put([".oo.", "o" + hand * 2 + "o", "o" + hand * 2 + "o", ".oo."], x, 19 - up)
    if pose == 'sleep' and not robot:
        f.put([".oooooo.", "oLLFFFco", "oFFFfcCo", ".oooooo."], 12, 20)
    for part, x, y in extras:
        f.put(part, x, y)
    return f.rows()


def clips(who, **look):
    d = lambda **k: draw(who, **look, **k)
    baton = lambda y: (BATON, 1, y)
    more = {
        # A coach's clipboard: the manager plans on it, then shows the finished plan.
        'plan': [(d(look='down', arms=('', 'down'), extras=[(CLIP, 7, 15), (PEN, 14, 15)]), 180),
                 (d(look='down', arms=('', 'down'), tail=1, extras=[(CLIP, 7, 15), (PEN, 12, 16)]), 180),
                 (d(look='down', arms=('', 'down'), extras=[(CLIP, 7, 15), (PEN, 14, 17)]), 180),
                 (d(look='down', arms=('', 'down'), tail=1, extras=[(CLIP, 7, 15), (PEN, 12, 18)]), 180),
                 (d(look='right', arms=('', 'down'), extras=[(CLIP, 7, 15), (PEN, 14, 17), (["qq", "qq"], 16, 1)]), 260),
                 (d(look='right', arms=('', 'down'), extras=[(CLIP, 7, 15), (PEN, 14, 17), (["qq.qq", "qq.qq"], 16, 1)]), 260),
                 (d(look='right', arms=('', 'down'), tail=1, extras=[(CLIP, 7, 15), (PEN, 14, 17), (["qq.qq.qq", "qq.qq.qq"], 16, 1)]), 480)],
        'ready': [(d(look='happy', extras=[(CLIP_OK, 7, 15)]), 500), (d(look='open', tail=1, extras=[(CLIP_OK, 7, 16)]), 900)],
        'show': [(d(extras=[(PAPER, 7, 14)]), 420), (d(tail=1, extras=[(PAPER, 7, 15)]), 900), (d(look='shut', extras=[(PAPER, 7, 15)]), 120)],
        'jog': [(d(legs=1, lift=1), 110), (d(tail=1), 90), (d(legs=2, lift=1), 110), (d(tail=1), 90)],
        'tired': [(d(legs=1, look='down', extras=[(SWEAT, 20, 5)]), 330), (d(look='down', tail=1, extras=[(SWEAT, 20, 7)]), 330),
                  (d(legs=2, look='down', extras=[(SWEAT, 20, 9)]), 330), (d(look='shut', tail=1), 330)],
    }
    return more | {
        'work': [(d(pose='laptop', look='down', hands=(1, 0)), 150), (d(pose='laptop', look='down', hands=(0, 1), tail=1), 150),
                 (d(pose='laptop', look='down', hands=(1, 0)), 150), (d(pose='laptop', look='down', hands=(0, 0), tail=1), 150),
                 (d(pose='laptop', look='down', hands=(0, 1)), 150), (d(pose='laptop', look='open', hands=(0, 0), tail=1), 420),
                 (d(pose='laptop', look='shut', hands=(0, 0), tail=1), 110)],
        'wait': [(d(pose='sit'), 1100), (d(pose='sit', look='shut'), 120), (d(pose='sit', tail=1), 700),
                 (d(pose='sit', look='left', tail=1), 800), (d(pose='sit', look='right'), 800)],
        'needs': [(d(arms=('up', 'down'), extras=[(BANG, 19, 0)]), 170), (d(arms=('up1', 'down'), tail=1, extras=[(BANG, 19, 0)]), 170),
                  (d(arms=('up', 'down'), extras=[(BANG, 19, 0)]), 170), (d(arms=('up1', 'down'), tail=1, extras=[(BANG, 19, 1)]), 170),
                  (d(arms=('down', 'down'), extras=[(BANG, 19, 1)]), 700)],
        'done': [(d(look='happy'), 160), (d(look='happy', lift=2, arms=('up', 'up'), tail=1), 110),
                 (d(look='happy', lift=4, arms=('up', 'up'), extras=[(SPARK, 0, 1), (SPARK, 21, 3)]), 170),
                 (d(look='happy', lift=2, arms=('up', 'up'), tail=1, extras=[(SPARK, 1, 0)]), 110), (d(look='happy', tail=1), 420)],
        'carry': [(d(legs=1, arms=('up', 'down'), extras=[baton(5)]), 130), (d(legs=0, arms=('up', 'down'), tail=1, extras=[baton(4)]), 110),
                  (d(legs=2, arms=('up', 'down'), extras=[baton(5)]), 130), (d(legs=0, arms=('up', 'down'), tail=1, extras=[baton(4)]), 110)],
        'walk': [(d(legs=1), 130), (d(tail=1), 110), (d(legs=2), 130), (d(tail=1), 110)],
        'reach': [(d(arms=('up', 'down')), 220), (d(arms=('up1', 'down'), tail=1), 220)],
        'sleep': [(d(pose='sleep', look='shut', dim=True), 700), (d(pose='sleep', look='shut', dim=True, extras=[(ZED[1], 18, 7)]), 600),
                  (d(pose='sleep', look='shut', dim=True, extras=[(ZED[1], 16, 7), (ZED[0], 19, 0)]), 900)],
    }


LOOKS = {'plain': {}, 'glasses': {'glasses': True}, 'hat': {'hat': True}, 'beret': {'beret': True},
         'phones': {'phones': True}, 'cap': {'cap': True}}


def png(rows):
    colors = {k: bytes(int(v[i:i + 2], 16) for i in (1, 3, 5)) + b'\xff' for k, v in PAL.items()} | {'.': bytes(4)}
    raw = b''.join(b'\0' + b''.join(colors[c] for c in row) for row in rows)
    part = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + part(b'IHDR', struct.pack('>IIBBBBB', len(rows[0]), len(rows), 8, 6, 0, 0, 0))
            + part(b'IDAT', zlib.compress(raw, 9)) + part(b'IEND', b''))


def main():
    sheet, looks, poses = [], [], {}
    for client, who in (('codex', 'robot'), ('claude', 'fox')):
        for look, extra in LOOKS.items():
            made = clips(who=who, **extra)
            baton = Frame()
            baton.put(BATON, 1, 5)
            made['baton'] = [(baton.rows(), 1000)]
            # Every look has the same poses, so they share one list of columns.
            if not poses:
                n = 0
                for pose, frames in made.items():
                    poses[pose] = [[n + i, ms] for i, (_, ms) in enumerate(frames)]
                    n += len(frames)
            looks.append(f'{client}-{look}')
            strip = [rows for frames in made.values() for rows, _ in frames]
            sheet += [''.join(rows[y] for rows in strip) for y in range(N)]
    out = Path(__file__).resolve().parents[1] / 'src'
    (out / 'pixels.png').write_bytes(png(sheet))
    (out / 'pixels.json').write_text(json.dumps({'size': N, 'columns': len(sheet[0]) // N, 'looks': looks, 'poses': poses}, separators=(',', ':')) + '\n')


if __name__ == '__main__':
    main()
