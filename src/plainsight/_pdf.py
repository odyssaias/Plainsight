"""Tiny dependency-free PDF writer for plainsight reports.

Base-14 Helvetica only, so nothing has to be bundled or downloaded. Text is encoded to
cp1252 (WinAnsi), so curly quotes and dashes survive and anything outside Latin-1
degrades to '?'. Glyph widths are the Helvetica metrics (URW Nimbus Sans, which is
metric-compatible) for every WinAnsi byte, which is what makes real word wrap possible
without a font library.
"""
from __future__ import annotations

PAGE_W, PAGE_H = 612.0, 792.0          # US Letter
ML, MR, MT, MB = 54.0, 54.0, 58.0, 58.0
BODY = PAGE_W - ML - MR

REG, BOL, ITA = "F1", "F2", "F3"
FONTS = {REG: "Helvetica", BOL: "Helvetica-Bold", ITA: "Helvetica-Oblique"}

# --- Helvetica advance widths (1/1000 em) indexed by cp1252 byte ---------------------
HELV = (
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    278, 278, 355, 556, 556, 889, 667, 222, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    222, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584, 556,
    556, 0, 222, 556, 333, 1000, 556, 556, 333, 1000, 667, 333, 1000, 0, 611, 0,
    0, 222, 222, 333, 333, 350, 556, 1000, 333, 1000, 500, 333, 944, 0, 500, 667,
    278, 333, 556, 556, 556, 556, 260, 556, 333, 737, 370, 556, 584, 333, 737, 333,
    400, 584, 333, 333, 333, 556, 537, 278, 333, 333, 365, 556, 834, 834, 834, 611,
    667, 667, 667, 667, 667, 667, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278,
    722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611,
    556, 556, 556, 556, 556, 556, 889, 500, 556, 556, 556, 556, 278, 278, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 584, 611, 556, 556, 556, 556, 500, 556, 500,
)
HELVB = (
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    278, 333, 474, 556, 556, 889, 722, 278, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611,
    975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556,
    278, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
    611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584, 556,
    556, 0, 278, 556, 500, 1000, 556, 556, 333, 1000, 667, 333, 1000, 0, 611, 0,
    0, 278, 278, 500, 500, 350, 556, 1000, 333, 1000, 556, 333, 944, 0, 500, 667,
    278, 333, 556, 556, 556, 556, 280, 556, 333, 737, 370, 556, 584, 333, 737, 333,
    400, 584, 333, 333, 333, 611, 556, 278, 333, 333, 365, 556, 834, 834, 834, 611,
    722, 722, 722, 722, 722, 722, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278,
    722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611,
    556, 556, 556, 556, 556, 556, 889, 556, 556, 556, 556, 556, 278, 278, 278, 278,
    611, 611, 611, 611, 611, 611, 611, 584, 611, 611, 611, 611, 611, 556, 611, 556,
)
HELVI = (
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    278, 278, 355, 556, 556, 889, 667, 222, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    222, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584, 556,
    556, 0, 222, 556, 333, 1000, 556, 556, 333, 1000, 667, 333, 1000, 0, 611, 0,
    0, 222, 222, 333, 333, 350, 556, 1000, 333, 1000, 500, 333, 944, 0, 500, 667,
    278, 333, 556, 556, 556, 556, 260, 556, 333, 737, 370, 556, 584, 333, 737, 333,
    400, 584, 333, 333, 333, 556, 537, 278, 333, 333, 365, 556, 834, 834, 834, 611,
    667, 667, 667, 667, 667, 667, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278,
    722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611,
    556, 556, 556, 556, 556, 556, 889, 500, 556, 556, 556, 556, 278, 278, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 584, 611, 556, 556, 556, 556, 500, 556, 500,
)

_WIDTHS = {REG: HELV, BOL: HELVB, ITA: HELVI}


def encode(text: str) -> bytes:
    """cp1252 bytes; anything that cannot be shown (CJK, emoji) becomes '?'."""
    return str(text).encode("cp1252", "replace")


def width(text: str, font: str, size: float) -> float:
    table = _WIDTHS[font]
    return sum(table[b] for b in encode(text)) * size / 1000.0


def _esc(b: bytes) -> str:
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").decode("latin-1")


def _pdf_string(text: str) -> str:
    """UTF-16BE literal for metadata, so any name survives (cp1252 is not valid there)."""
    return "<FEFF" + str(text).encode("utf-16-be").hex().upper() + ">"


def _words(runs):
    """[(text, font)] -> words; a word is a list of (text, font) chunks (mixed fonts split it)."""
    words: list[list[tuple[str, str]]] = []
    cur: list[tuple[str, str]] = []
    for text, font in runs:
        for ch in str(text):
            if ch == " ":
                if cur:
                    words.append(cur)
                    cur = []
                continue
            if cur and cur[-1][1] == font:
                cur[-1] = (cur[-1][0] + ch, font)
            else:
                cur.append((ch, font))
    if cur:
        words.append(cur)
    return words


def _w_width(word, size: float) -> float:
    return sum(width(t, f, size) for t, f in word)


def _split_word(word, avail: float, size: float):
    """Hard-split a word that is wider than the whole line."""
    out: list[list[tuple[str, str]]] = []
    cur: list[tuple[str, str]] = []
    used = 0.0
    for text, font in word:
        for ch in text:
            w = width(ch, font, size)
            if cur and used + w > avail:
                out.append(cur)
                cur, used = [], 0.0
            cur.append((ch, font))
            used += w
    if cur:
        out.append(cur)
    return out


def _join(words) -> list[tuple[str, str]]:
    """Draw-ready chunks for one line: words separated by a space."""
    chunks: list[tuple[str, str]] = []
    for i, word in enumerate(words):
        for j, (text, font) in enumerate(word):
            if i and j == 0:
                text = " " + text
            if chunks and chunks[-1][1] == font:
                chunks[-1] = (chunks[-1][0] + text, font)
            else:
                chunks.append((text, font))
    return chunks


def wrap(runs, size: float, avail: float) -> list[list[tuple[str, str]]]:
    """Greedy word wrap over mixed-font runs -> lines of draw-ready chunks."""
    space = width(" ", REG, size)
    lines: list[list[tuple[str, str]]] = []
    line: list[list[tuple[str, str]]] = []
    used = 0.0
    for word in _words(runs):
        w = _w_width(word, size)
        if w > avail:
            if line:
                lines.append(_join(line))
                line, used = [], 0.0
            lines += [_join([piece]) for piece in _split_word(word, avail, size)]
            continue
        gap = space if line else 0.0
        if line and used + gap + w > avail:
            lines.append(_join(line))
            line, used = [word], w
        else:
            line.append(word)
            used += gap + w
    if line:
        lines.append(_join(line))
    return lines


class Doc:
    """A multi-page text document; `build()` returns PDF bytes."""

    def __init__(self, footer: str = ""):
        self.pages: list[list[str]] = [[]]
        self.y = PAGE_H - MT
        self.footer = footer

    # ---- primitives ------------------------------------------------------------
    def _op(self, s: str):
        self.pages[-1].append(s)

    def _text(self, chunks, size: float, indent: float, color: float, center: bool = False):
        if center:
            x = ML + (BODY - sum(width(t, f, size) for t, f in chunks)) / 2
        else:
            x = ML + indent
        self._op(f"{color:.2f} g")
        for text, font in chunks:
            self._op(f"BT /{font} {size:.2f} Tf {x:.2f} {self.y:.2f} Td ({_esc(encode(text))}) Tj ET")
            x += width(text, font, size)
        self._op("0 g")

    def new_page(self):
        self.pages.append([])
        self.y = PAGE_H - MT

    def space(self, h: float):
        self.y -= h
        if self.y < MB:
            self.new_page()

    def need(self, h: float):
        """Break the page early so a heading is not orphaned at the bottom."""
        if self.y - h < MB:
            self.new_page()

    def rule(self, gap: float = 7.0, shade: float = 0.75, weight: float = 0.6):
        self.space(gap)
        self._op(f"{shade:.2f} G {weight} w {ML:.2f} {self.y:.2f} m {PAGE_W - MR:.2f} {self.y:.2f} l S 0 G")
        self.space(gap)

    def para(self, runs, size: float = 10.0, leading: float = 13.6, indent: float = 0.0,
             color: float = 0.0, after: float = 0.0, center: bool = False, hang: float = 0.0):
        """`hang` indents every line after the first, so wrapped bullets stay aligned."""
        for i, chunks in enumerate(wrap(runs, size, BODY - indent - hang)):
            if self.y - leading < MB:
                self.new_page()
            self.y -= leading
            self._text(chunks, size, indent + (hang if i else 0.0), color, center)
        if after:
            self.space(after)

    def line(self, text: str, font: str = REG, size: float = 10.0, leading: float = 13.6,
             indent: float = 0.0, color: float = 0.0, after: float = 0.0, center: bool = False):
        self.para([(text, font)], size, leading, indent, color, after, center)

    def quote(self, text: str, indent: float = 15.0, color: float = 0.22):
        """Indented italic quote with a hairline rule down its left edge."""
        size, leading = 9.0, 12.4
        lines = wrap([(text, ITA)], size, BODY - indent - 4)
        top = self.y
        for chunks in lines:
            if self.y - leading < MB:
                self.new_page()
                top = self.y
            self.y -= leading
            self._text(chunks, size, indent, color)
        self._op(f"0.78 G 1.3 w {ML + 4:.2f} {top - 2:.2f} m {ML + 4:.2f} {self.y + 2.5:.2f} l S 0 G")

    # ---- output ----------------------------------------------------------------
    def _footer_ops(self, i: int, n: int) -> str:
        txt = f"{self.footer}   ·   page {i} of {n}"
        return (f"0.55 g 0.5 w {ML:.2f} 42 m {PAGE_W - MR:.2f} 42 l S "
                f"BT /{REG} 8 Tf {ML:.2f} 31 Td ({_esc(encode(txt))}) Tj ET 0 g")

    def build(self, title: str = "", subject: str = "", created: str = "") -> bytes:
        n = len(self.pages)
        for i, pg in enumerate(self.pages):
            pg.append(self._footer_ops(i + 1, n))

        cat_id, pages_id = 1, 2
        font_ids = {REG: 3, BOL: 4, ITA: 5}
        page_ids, content_ids, nxt = [], [], 6
        for _ in range(n):
            page_ids.append(nxt)
            content_ids.append(nxt + 1)
            nxt += 2
        info_id = nxt

        objs: dict[int, bytes] = {cat_id: f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()}
        objs[pages_id] = f"<< /Type /Pages /Count {n} /Kids [{' '.join(f'{i} 0 R' for i in page_ids)}] >>".encode()
        for key, name in FONTS.items():
            objs[font_ids[key]] = (f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} "
                                   f"/Encoding /WinAnsiEncoding >>").encode()
        res = " ".join(f"/{k} {v} 0 R" for k, v in font_ids.items())
        for i, (pid, cid) in enumerate(zip(page_ids, content_ids)):
            objs[pid] = (f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PAGE_W:.0f} {PAGE_H:.0f}] "
                         f"/Resources << /Font << {res} >> >> /Contents {cid} 0 R >>").encode()
            data = "\n".join(self.pages[i]).encode("latin-1", "replace")
            objs[cid] = b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream"
        objs[info_id] = (f"<< /Title {_pdf_string(title)} /Subject {_pdf_string(subject)} "
                         f"/Creator (plainsight) /Producer (plainsight) "
                         f"/CreationDate (D:{created}) >>").encode()

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = {}
        for i in range(1, info_id + 1):
            offsets[i] = len(out)
            out += b"%d 0 obj\n" % i + objs[i] + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (info_id + 1)
        out += b"".join(b"%010d 00000 n \n" % offsets[i] for i in range(1, info_id + 1))
        out += (b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                % (info_id + 1, cat_id, info_id, xref))
        return bytes(out)
