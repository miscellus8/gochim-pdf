"""CFF 글꼴에서 쓰는 글자만 뽑아 작은 글꼴로 만든다.

글자가 수만 개인 한글 글꼴은 일반 도구로 줄이면 한 번에 0.2~0.8초가 걸려, 글을 고칠 때마다 멈칫하게 된다.
여기서는 필요한 글자의 모양만 읽고 공용 조각(서브루틴)을 풀어 넣어 몇 ms에 끝낸다. 힌트는 그대로 남긴다.
"""
import struct
from bisect import bisect_right


class Unsupported(Exception):
    """드물게 쓰이는 형식. 부르는 쪽에서 일반 도구로 처리한다."""


class _Index:
    def __init__(self, d, o):
        self.d, self.n = d, struct.unpack_from(">H", d, o)[0]
        self.size = d[o + 2] if self.n else 0
        self.o = o + 3
        self.base = self.o + (self.n + 1) * self.size - 1
        self.end = self.base + self._off(self.n) if self.n else o + 2

    def _off(self, i):
        a = self.o + i * self.size
        return int.from_bytes(self.d[a:a + self.size], "big")

    def __len__(self):
        return self.n

    def __getitem__(self, i):
        if not 0 <= i < self.n:
            raise Unsupported("범위를 벗어난 번호")
        return self.d[self.base + self._off(i):self.base + self._off(i + 1)]


def _dict(d):
    """DICT를 {연산자: (값 목록, 원래 바이트)}로 읽는다."""
    out, vals, i, start = {}, [], 0, 0
    while i < len(d):
        b = d[i]
        if b <= 21:
            i += 2 if b == 12 else 1
            out[(12, d[i - 1]) if b == 12 else b] = (vals, d[start:i])
            vals, start = [], i
        elif b == 28:
            vals.append(struct.unpack_from(">h", d, i + 1)[0])
            i += 3
        elif b == 29:
            vals.append(struct.unpack_from(">i", d, i + 1)[0])
            i += 5
        elif b == 30:
            i += 1
            while d[i] & 15 != 15 and d[i] >> 4 != 15:
                i += 1
            i += 1
            vals.append(None)                   # 실수 값은 원래 바이트로만 옮긴다
        elif 32 <= b <= 246:
            vals.append(b - 139)
            i += 1
        elif 247 <= b <= 254:
            vals.append((b - 247) * 256 + d[i + 1] + 108 if b <= 250 else -(b - 251) * 256 - d[i + 1] - 108)
            i += 2
        else:
            raise Unsupported("알 수 없는 값")
    return out


def _index(items):
    if not items:
        return b"\0\0"
    off, total = [1], 1
    for x in items:
        total += len(x)
        off.append(total)
    return struct.pack(">HB", len(items), 4) + struct.pack(f">{len(off)}I", *off) + b"".join(items)


def _int(v):
    return b"\x1d" + struct.pack(">i", v)


class Cff:
    def __init__(self, data):
        d = self.d = bytes(data)
        top = _Index(d, _Index(d, d[2]).end)
        self.gsubrs = _Index(d, _Index(d, top.end).end)
        t = self.top = _dict(top[0])
        if t.get((12, 6), ([2],))[0][0] != 2:
            raise Unsupported("Type 1 모양")
        self.chars = _Index(d, t[17][0][0])
        self.cid = (12, 30) in t
        self.fds = [_dict(x) for x in self._all(_Index(d, t[(12, 36)][0][0]))] if self.cid else [t]
        self.priv = {}
        self._select()
        self._charset()

    @staticmethod
    def _all(ix):
        return [ix[i] for i in range(len(ix))]

    def _select(self):
        """글자 번호 → 글꼴 묶음 번호."""
        self.fd = lambda g: 0
        if self.cid:
            d, o = self.d, self.top[(12, 37)][0][0]
            if d[o] == 0:
                self.fd = lambda g: d[o + 1 + g]
            elif d[o] == 3:
                n = struct.unpack_from(">H", d, o + 1)[0]
                rows = [struct.unpack_from(">HB", d, o + 3 + 3 * i) for i in range(n)]
                first = [r[0] for r in rows]
                self.fd = lambda g: rows[bisect_right(first, g) - 1][1]
            else:
                raise Unsupported("FDSelect")

    def _charset(self):
        """글자 번호 → PDF에 적는 코드(CID). 이름 방식 글꼴은 글자 번호를 그대로 쓴다."""
        self.code = lambda g: g
        o = self.top.get(15, ([0],))[0][0]
        if not self.cid or o <= 2:
            return
        d, n = self.d, len(self.chars)
        if d[o] == 0:
            self.code = lambda g: struct.unpack_from(">H", d, o + 2 * g - 1)[0] if g else 0
            return
        two, g, o, first, start = d[o] == 2, 1, o + 1, [0], [0]
        while g < n:
            s, left = struct.unpack_from(">HH" if two else ">HB", d, o)
            first.append(g)
            start.append(s)
            g += left + 1
            o += 4 if two else 3

        def code(g):
            i = bisect_right(first, g) - 1
            return start[i] + g - first[i]
        self.code = code

    def _private(self, k):
        """(서브루틴 위치를 뺀 Private 바이트, 서브루틴 목록)"""
        if k not in self.priv:
            size, o = self.fds[k].get(18, ([0, 0],))[0]
            p = _dict(self.d[o:o + size])
            subrs = _Index(self.d, o + p[19][0][0]) if 19 in p else ()
            self.priv[k] = b"".join(raw for op, (_, raw) in p.items() if op != 19), subrs
        return self.priv[k]

    def flat(self, g):
        """서브루틴을 모두 풀어 넣은 글자 모양."""
        local, glob = self._private(self.fd(g))[1], self.gsubrs
        out, stack, hints, depth = bytearray(), [], 0, 0

        def call(subrs):
            if not stack:
                raise Unsupported("빈 호출")
            v, at = stack.pop()
            del out[at:]
            n = len(subrs)
            return run(subrs[v + (107 if n < 1240 else 1131 if n < 33900 else 32768)])

        def run(b):
            nonlocal hints, depth
            depth += 1
            if depth > 12:
                raise Unsupported("깊은 호출")
            i, n = 0, len(b)
            while i < n:
                c = b[i]
                if c >= 32 or c == 28:
                    if c == 28:
                        v, k = struct.unpack_from(">h", b, i + 1)[0], 3
                    elif c <= 246:
                        v, k = c - 139, 1
                    elif c <= 250:
                        v, k = (c - 247) * 256 + b[i + 1] + 108, 2
                    elif c <= 254:
                        v, k = -(c - 251) * 256 - b[i + 1] - 108, 2
                    else:
                        v, k = 0, 5
                    stack.append((v, len(out)))
                    out.extend(b[i:i + k])
                    i += k
                    continue
                i += 1
                if c == 10 or c == 29:
                    if call(local if c == 10 else glob):
                        return True
                    continue
                if c == 11:
                    break
                if c == 12:
                    if not 34 <= b[i] <= 37:            # 계산 명령은 스택 높이를 알 수 없다
                        raise Unsupported("계산 명령")
                    out.extend(b[i - 1:i + 1])
                    i += 1
                elif c == 14:
                    if len(stack) >= 4:                 # 두 글자를 겹치는 옛 방식
                        raise Unsupported("겹친 글자")
                    out.append(c)
                    return True
                else:
                    k = 0
                    if c in (1, 3, 18, 23, 19, 20):
                        hints += len(stack) // 2
                        k = (hints + 7) // 8 if c in (19, 20) else 0
                    out.extend(b[i - 1:i + k])
                    i += k
                stack.clear()
            depth -= 1
            return False

        run(self.chars[g])
        return bytes(out)

    def subset(self, gids, name):
        """gids만 담은 CID 방식 CFF. 코드는 원래 글꼴과 같다."""
        order = sorted({0, *(g for g in gids if 0 <= g < len(self.chars))}, key=self.code)
        if order[0]:
            raise Unsupported("빈 글자 자리")
        used = sorted({self.fd(g) for g in order})
        glyphs = _index([self.flat(g) for g in order])
        codes = [self.code(g) for g in order]
        charset = b"\0" + struct.pack(f">{len(codes) - 1}H", *codes[1:])
        select = b"\0" + bytes(used.index(self.fd(g)) for g in order)
        privs = [self._private(k)[0] for k in used]
        keep = b"".join(self.top[k][1] for k in ((12, 7), 5) if k in self.top)      # 글꼴 배율과 테두리
        mats = [self.fds[k][(12, 7)][1] if self.cid and (12, 7) in self.fds[k] else b"" for k in used]
        head = b"\1\0\4\4" + _index([name.encode("ascii", "ignore")[:120] or b"Font"])
        strings = _index([b"Adobe", b"Identity"]) + b"\0\0"
        ros = _int(391) + _int(392) + _int(0) + b"\x0c\x1e"

        def top(cs, sel, gl, fda):
            return _index([ros + keep + _int(codes[-1] + 1) + b"\x0c\x22" + _int(cs) + b"\x0f" + _int(gl) + b"\x11" + _int(fda) + b"\x0c\x24" + _int(sel) + b"\x0c\x25"])
        at = len(head) + len(top(0, 0, 0, 0)) + len(strings)
        cs, sel = at, at + len(charset)
        gl = sel + len(select)
        p = gl + len(glyphs)
        fds = []
        for raw, m in zip(privs, mats):
            fds.append(m + _int(len(raw)) + _int(p) + b"\x12")
            p += len(raw)
        return b"".join((head, top(cs, sel, gl, p), strings, charset, select, glyphs, *privs, _index(fds)))
