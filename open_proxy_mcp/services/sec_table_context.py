"""EDGAR HTML column periods, scale declarations and note conventions."""
import re

from .filing_table_context import TableContext

CELLS = "./td|./th"


class FilingTable(TableContext):
    cells = CELLS
    period = re.compile(r"\b(?:19|20)\d{2}\b|years? ended|months? ended", re.I)
    unit = re.compile(r"(?:\bin |\bof |^\s*\()(?:thousands|millions|billions)\b|per share", re.I)
    caption = re.compile(r"following table|table (?:below|above)|as follows|summarizes", re.I)
    note = re.compile(r"^(?:[*†‡]+|\([a-z\d]{1,2}\)(?![\d-])|\(\*\d*\))", re.I)
    marker = re.compile(r"\((\*?[a-z\d]{1,2})\)|([*†‡]+)(?!\w)", re.I)
    note_id = re.compile(r"^(?:\((\*?[a-z\d]{1,2})\)|([*†‡]+))", re.I)

    @staticmethod
    def boundary(node):
        return False

    @staticmethod
    def trim_note(text):
        return text
