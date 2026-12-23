from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from statistics import fmean, pstdev


def detect_anomalies(daily_spend: dict[date, Decimal], window: int = 7) -> list[dict]:
    """Flag increases above a rolling baseline of consecutive observed days."""
    anomalies = []
    for day in sorted(daily_spend):
        baseline_days = [day - timedelta(days=offset) for offset in range(1, window + 1)]
        if not all(previous in daily_spend for previous in baseline_days):
            continue
        baseline = [float(daily_spend[previous]) for previous in baseline_days]
        mean = fmean(baseline)
        deviation = pstdev(baseline)
        amount = daily_spend[day]
        if float(amount) > mean + max(3 * deviation, mean * 0.5):
            anomalies.append({"date": day, "amount": amount, "baseline": mean})
    return anomalies


def detect_idle_resources(
    samples: list[tuple[int, datetime, float]], end_date: date, days: int = 7
) -> list[dict]:
    """Find resources with a daily CPU average below 5% on average over the window."""
    start = end_date - timedelta(days=days - 1)
    daily = defaultdict(list)
    for resource_id, timestamp, value in samples:
        timestamp = timestamp.replace(tzinfo=UTC) if timestamp.tzinfo is None else timestamp
        day = timestamp.astimezone(UTC).date()
        if start <= day <= end_date:
            daily[resource_id, day].append(value)
    resources = sorted({resource_id for resource_id, _ in daily})
    result = []
    for resource_id in resources:
        dates = [start + timedelta(days=offset) for offset in range(days)]
        if not all((resource_id, day) in daily for day in dates):
            continue
        average = fmean(fmean(daily[resource_id, day]) for day in dates)
        if average < 5:
            result.append({"resource_id": resource_id, "average_cpu_percent": average, "days": days})
    return result
