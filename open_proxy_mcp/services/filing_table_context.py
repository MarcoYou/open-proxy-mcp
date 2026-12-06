"""Keep the source row, column headings and adjacent annotations together."""
import re
from itertools import islice

from .table_grid import grid_of

ROWS = "./tr|./thead/tr|./tbody/tr|./tfoot/tr"
AMOUNT = re.compile(r"^[$(−△▲+-]?\s*\d[\d,.]*\s*[%)]?$")


def cell_text(node):
    # Inline typography may split a single number across several elements.
    return " ".join("".join(node.itertext()).replace("\u200b", "").split())


def _row_markers(cells, marker_pattern):
    markers = set()
    for cell in cells:
        text = cell_text(cell)
        # Parenthesised numbers in a numeric cell can be negative amounts.
        if not AMOUNT.fullmatch(text):
            for m in marker_pattern.finditer(text):
                markers.add(next(g for g in m.groups() if g).lower())
        for ref in cell.xpath(".//sup|.//a[starts-with(@href,'#')]"):
            marker = cell_text(ref).strip("()[] ").lower()
            if re.fullmatch(r"\*?[a-z\d]{1,2}|[*†‡]+", marker):
                markers.add(marker)
    return markers


def _span(cell, key):
    value = cell.get(key, "")
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 3 and 1 <= int(value) <= 128 else 1


def _near(table, before, rules):
    """Immediate neighbours, crossing transparent wrappers but never a data table."""
    node = table
    for _ in range(6):
        for other in node.itersiblings(preceding=before):
            if rules.boundary(other):
                return
            if not isinstance(other.tag, str):
                continue
            # A one-cell layout table can carry units or an issuer's note.
            if other.tag == "table" or next(other.iterdescendants("table"), None) is not None:
                if len(other.xpath(".//tr")) > 2 or len(other.xpath(".//td|.//th|.//te|.//tu")) > 3:
                    return
            s = cell_text(other)
            if s and not re.fullmatch(r"[_─━―—–-]{3,}", s):
                text = rules.trim_note(s)
                yield text
                if text != s:
                    return
        node = node.getparent()
        if node is None or node.tag in {"body", "html", "td", "th", "section", "section-1", "section-2", "section-3"}:
            return


def _clip(text, limit=650):
    return text if len(text) <= limit else text[:limit] + "…"


class TableContext:
    """HTML grid and row provenance. Source conventions live in each reader."""

    def __init__(self, table):
        self.rows = table.xpath(ROWS)
        self.index = {row: i for i, row in enumerate(self.rows)}
        self.headers_at = {}
        self.prefix = []
        self.notes = []
        self.markers = []
        self.group_at = {}
        group_markers = set()
        caption = table.find("caption")
        if caption is not None and cell_text(caption):
            self.prefix.append(cell_text(caption))
        for s in islice(_near(table, True, self), 4):
            if len(s) > 850 or self.note.match(s) or not (self.unit.search(s) or (self.period.search(s) and (len(s) < 75 or self.caption.search(s)))):
                break
            self.prefix.insert(0, s)
            # Only one introductory sentence belongs to this table.
            if not (s.startswith("(") or self.unit.match(s)):
                break
        grid_rows = []
        leading = True
        headers = []
        for i, row in enumerate(self.rows):
            cells = row.xpath(self.cells)
            values = [cell_text(c) for c in cells]
            present = [s for s in values if s]
            grid_rows.append([dict(text=s, colspan=_span(c, "colspan"), rowspan=_span(c, "rowspan"))
                              for c, s in zip(cells, values)])
            markers = _row_markers(cells, self.marker)
            self.markers.append(markers)
            if len(present) == 1 and not AMOUNT.fullmatch(present[0]):
                group_markers = markers
            self.group_at[i] = group_markers
            if not present:
                continue
            # A tbody can use th for the row label. A numeric value marks a
            # data row even if its label contains a maturity year.
            stated = row.getparent().tag == "thead" or all(c.tag == "th" for c in cells)
            numeric = any(AMOUNT.fullmatch(s) and not self.period.fullmatch(s) for s in present)
            repeated_dates = len(present) >= 2 and all(self.period.search(v) for v in present)
            if not leading and (stated or repeated_dates):
                headers = []
                leading = True
            self.headers_at[i] = tuple(headers)
            if leading and (stated or (not numeric and len(headers) < 12 and
                    (any(self.period.search(s) or self.unit.search(s) for s in present)
                     or (len(present) > 1 and all(len(s) <= 110 for s in present))))):
                headers.append(i)
            else:
                leading = False
        self.grid = grid_of(grid_rows)
        self.table_markers = set().union(*(markers for row, markers in zip(grid_rows, self.markers)
            if not self.note.match(" ".join(c["text"] for c in row if c["text"]))))
        for s in islice(_near(table, False, self), 10):
            if not self.note.match(s):
                break
            self.notes.append(_clip(s))
        # Some issuers put footnotes in the final rows of the table itself.
        for values in reversed(grid_rows):
            present = [c["text"] for c in values if c["text"]]
            if not present:
                continue
            line = " ".join(present)
            if not self.note.match(line) or (len(present) > 2 or len(line) < 8):
                break
            if len(grid_rows) > 1:
                self.notes.insert(0, _clip(line))

    def around(self, row, excerpt):
        idx = self.index.get(row)
        if idx is None:
            return excerpt  # Nonstandard wrapper: keep the evidence, do not assign a column.
        before = list(self.prefix)
        headers = self.headers_at.get(idx, ())
        for h in headers:
            cells = self.rows[h].xpath(self.cells)
            before.append(" | ".join(cell_text(c) for c in cells if cell_text(c)))
        # A carried row label (e.g. division or product) belongs to later
        # physical rows too. Colspan fillers from this row are not row labels.
        carried = []
        for cell in self.grid[idx]:
            if not cell.get("spanned"):
                break
            if cell["text"] and cell["text"] not in carried:
                carried.append(cell["text"])
        if carried:
            excerpt = " | ".join([*carried, excerpt])
        # Non-empty column paths associate numeric values with merged headers.
        pairs = []
        for col, cell in enumerate(self.grid[idx]):
            value = cell["text"]
            if cell.get("spanned") or not AMOUNT.fullmatch(value):
                continue
            path = []
            for h in headers:
                if col >= len(self.grid[h]):
                    continue
                label = self.grid[h][col]["text"]
                if label and label not in path:
                    path.append(label)
            if path:
                pairs.append(" / ".join(path) + " = " + value)
        lines = [_clip(s) for s in dict.fromkeys(before) if s]
        lines.append(excerpt)
        if pairs:
            lines.append("열별 값 · " + _clip(" · ".join(pairs), 1000))
        markers = set(self.markers[idx]) | self.group_at[idx]
        for h in headers:
            markers.update(self.markers[h])
        notes = []
        for note in self.notes:
            match = self.note_id.match(note)
            if match:
                marker = next(g for g in match.groups() if g).lower()
                if marker not in markers:
                    if marker not in self.table_markers:
                        notes.append("적용 행 미표시 · " + note)
                    continue
            notes.append(note)
        for link in row.xpath('.//a[starts-with(@href,"#")]'):
            marker = cell_text(link).strip("()[] ")
            if not re.fullmatch(r"[0-9]{1,3}|[a-zA-Z]|[*†‡]+", marker):
                continue
            target = link.get("href")[1:]
            destinations = row.getroottree().xpath('//*[@id=$t or @name=$t]', t=target)
            if len(destinations) == 1:
                dest = destinations[0]
                while dest is not None and dest.tag not in {"p", "div", "tr", "li", "ix:footnote"}:
                    dest = dest.getparent()
                if dest is not None:
                    detail = cell_text(dest)
                    if 6 <= len(detail) <= 1200 and (self.note.match(detail) or dest.tag == "ix:footnote"):
                        notes.append(detail)
        if notes:
            lines.append("표 각주 · " + _clip(" ".join(dict.fromkeys(notes)), 1400))
        return "\n".join(lines)
