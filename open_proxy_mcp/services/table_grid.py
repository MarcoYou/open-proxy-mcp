"""Expand HTML-like rows with colspan and rowspan into columns."""
from typing import Any


def grid_of(rows: list[list[dict[str, Any]]]) -> list[list[dict[str, Any]]]:
    """colspan·rowspan 을 채워 **진짜 직사각 행렬**로 편다.

    🔴 **260824 NH투자증권 실측 — 이걸 안 하면 27열짜리 온전한 표가 「행마다 열 수가
       다르다」로 읽힌다.** 예전에는 `sum(colspan)` 만 셌는데, `rowspan` 으로 위 행이
       아래 행의 열을 먹고 있으면 아래 행은 물리 칸이 모자란다. 그래서 머리 5행이
       27이 아니라 10으로 세어졌고, 멀쩡한 표에 🔴 오경보가 나갔다.
       **격자를 펴야 열 이름과 값이 같은 열 번호로 만난다** — 그게 이 함수의 전부다.

    이어받은 칸은 `spanned=True` 사본으로 표시한다(원본 셀 dict 는 건드리지 않는다).
    """
    out: list[list[dict[str, Any]]] = []
    carry: dict[int, tuple[int, dict[str, Any]]] = {}   # 시작열 → (남은 행수, 셀)
    for row in rows:
        line: list[dict[str, Any]] = []
        col = 0
        fresh: dict[int, tuple[int, dict[str, Any]]] = {}

        def _drain(col: int) -> int:
            while col in carry:
                _, up = carry[col]
                for _i in range(up.get("colspan", 1)):
                    line.append(dict(up, spanned=True))
                col += up.get("colspan", 1)
            return col

        for cell in row:
            col = _drain(col)
            span = cell.get("colspan", 1)
            line.append(cell)
            for _i in range(span - 1):
                line.append(dict(cell, spanned=True))
            if cell.get("rowspan", 1) > 1:
                fresh[col] = (cell["rowspan"] - 1, cell)
            col += span
        _drain(col)
        out.append(line)
        carry = {c: (n - 1, up) for c, (n, up) in carry.items() if n - 1 > 0}
        carry.update(fresh)
    return out
