from contextlib import closing
from datetime import date
from statistics import mean

from database.db import get_db


def shift_month(month, offset):
    year, index = divmod(month.year * 12 + month.month - 1 + offset, 12)
    return date(year, index + 1, 1)


def linear_prediction(values):
    """Fit ordinary least squares over successive month indices."""
    center = (len(values) - 1) / 2
    average = mean(values)
    slope = sum((i - center) * (value - average) for i, value in enumerate(values))
    slope /= sum((i - center) ** 2 for i in range(len(values)))
    return max(0.0, average + slope * (len(values) - center))


def trailing_average(values):
    return mean(values[-3:])


def forecast_spending(user_id, today):
    current = today.replace(day=1)
    start = shift_month(current, -12)
    with closing(get_db()) as db:
        rows = db.execute("""
            SELECT substr(date, 1, 7) AS month, SUM(amount) AS spending
            FROM expenses WHERE user_id = ? AND date >= ? AND date < ?
            GROUP BY substr(date, 1, 7) ORDER BY month
        """, (user_id, start.isoformat(), current.isoformat())).fetchall()

    totals = {row["month"]: row["spending"] for row in rows}
    labels = [shift_month(start, offset).isoformat()[:7] for offset in range(12)]
    first = next((i for i, month in enumerate(labels) if month in totals), len(labels))
    series = [{"month": month, "amount": totals.get(month, 0)} for month in labels[first:]]
    values = [point["amount"] for point in series]
    result = {"month": current.strftime("%B %Y"), "history": series, "estimate": None}
    if len(values) < 6:
        return result

    candidates = {"Linear regression": linear_prediction, "Three-month average": trailing_average}
    scores = {
        name: mean(abs(predict(values[:i]) - values[i]) for i in range(3, len(values)))
        for name, predict in candidates.items()
    }
    model = min(scores, key=scores.get)
    return {
        **result,
        "estimate": round(candidates[model](values), 2),
        "model": model,
        "backtest_error": round(scores[model], 2),
    }
