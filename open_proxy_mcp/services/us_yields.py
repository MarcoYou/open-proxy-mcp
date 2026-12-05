"""Previous-week comparison for percent-quoted US Treasury observations."""
from datetime import date, timedelta
from decimal import Decimal


def prior_week_start(day):
    return day - timedelta(days=min(day.weekday() + 7, (day - date.min).days))


def weekly_changes(observations, displayed_dates):
    """Compare to the final observation in the immediately preceding Mon–Sun week."""
    closes = {}
    for day in sorted(observations):
        closes[(day.toordinal() - 1) // 7] = day
    changes = {}
    for day in displayed_dates:
        previous = closes.get((day.toordinal() - 1) // 7 - 1)
        if previous is not None:
            delta = Decimal(str(observations[day])) - Decimal(str(observations[previous]))
            changes[day.isoformat()] = {"base_date": previous.isoformat(), "change_bp": float(delta * 100)}
    return changes


def bp_cell(changes, day):
    return f"{changes[day]['change_bp']:+.2f}" if day in changes else "—"


def weekly_note(changes, day):
    if day not in changes:
        return f"{day} 미국 10년물 · 전주 관측값이 없어 변동을 계산할 수 없습니다."
    return f"{day} 미국 10년물 · 전주 마지막 관측일 {changes[day]['base_date']} 대비 {bp_cell(changes, day)} bp (반올림 전 금리 기준)"
