"""Text charts for the terminal: glucose over time, and insulin doses over time.

Everything here is a pure function from data to a list of lines, so it can be tested
without a terminal or a database. Both charts share one time axis (the same window and the
same number of columns), so a dose lines up under the glucose reading that led to it.

    Glucose (mg/dL)
      200 ┤                  ▲
      180 ┤···················································
          ┤        ●●
       70 ┤·········  ▼
          └─────────────────────────────────────────────────
    Insulin delivered (units per column)
        5 ┤   █          ▒
        0 ┤
          └─────────────────────────────────────────────────
           05:00             11:00             17:00
"""

import math
import shutil
from collections import defaultdict
from datetime import datetime, timedelta

IN_RANGE, HIGH_MARK, LOW_MARK, LIMIT_LINE = "●", "▲", "▼", "·"
BOLUS_BAR, BASAL_BAR = "█", "▒"
LABEL_WIDTH = 5  # room for the y-axis numbers, e.g. " 180 "


def chart_size() -> tuple[int, int, int]:
    """(plot width, glucose chart height, dosing chart height) that fit this terminal."""
    columns, rows = shutil.get_terminal_size((80, 24))
    width = max(30, min(columns - LABEL_WIDTH - 2, 72))
    spare = max(0, rows - 16)  # lines left over once the text above the charts is counted
    glucose = max(6, min(12, spare * 2 // 3))
    dosing = max(3, min(6, spare - glucose))
    return width, glucose, dosing


def _column(at: datetime, start: datetime, end: datetime, width: int) -> int | None:
    """Which of the `width` columns this time falls in, or None if it is outside the window."""
    if at < start or at > end:
        return None
    span = (end - start).total_seconds()
    if span <= 0:
        return 0
    return min(width - 1, int((at - start).total_seconds() / span * (width - 1) + 0.5))


def _time_labels(start: datetime, end: datetime, width: int) -> str:
    fmt = "%H:%M" if end - start < timedelta(hours=24) else "%m-%d %H:%M"
    left, middle, right = (t.strftime(fmt) for t in (start, start + (end - start) / 2, end))
    line = [" "] * width
    line[: len(left)] = left
    line[width - len(right):] = right
    spot = (width - len(middle)) // 2
    if spot > len(left) + 1 and spot + len(middle) < width - len(right) - 1:
        line[spot: spot + len(middle)] = middle
    return " " * (LABEL_WIDTH + 1) + "".join(line)


def glucose_chart(points, start: datetime, end: datetime, low: float, high: float,
                  width: int = 60, height: int = 12) -> list[str]:
    """Plot (time, mg/dL) points. ▲ is above `high`, ▼ below `low`, ● in range.

    When several readings land in one column the most worrying one is shown
    (the highest if any is high, else the lowest if any is low, else the average).
    """
    columns = defaultdict(list)
    for at, value in points:
        x = _column(at, start, end, width)
        if x is not None:
            columns[x].append(float(value))
    if not columns:
        return ["No glucose readings in this period."]

    everything = [v for values in columns.values() for v in values]
    top = math.ceil((max(everything + [high]) + 10) / 10) * 10
    bottom = max(0, math.floor((min(everything + [low]) - 10) / 10) * 10)

    def row_of(value: float) -> int:
        return max(0, min(height - 1, round((top - value) / (top - bottom) * (height - 1))))

    grid = [[" "] * width for _ in range(height)]
    for limit in (low, high):
        grid[row_of(limit)] = [LIMIT_LINE] * width
    for x, values in columns.items():
        if max(values) > high:
            shown, mark = max(values), HIGH_MARK
        elif min(values) < low:
            shown, mark = min(values), LOW_MARK
        else:
            shown, mark = sum(values) / len(values), IN_RANGE
        grid[row_of(shown)][x] = mark

    labels = {0: top, height - 1: bottom, row_of(high): high, row_of(low): low}
    lines = ["Glucose (mg/dL)"]
    for r, row in enumerate(grid):
        label = f"{labels[r]:g}" if r in labels else ""
        lines.append(f"{label:>{LABEL_WIDTH}}┤{''.join(row)}")
    lines.append(" " * LABEL_WIDTH + "└" + "─" * width)
    return lines


def dosing_chart(doses, start: datetime, end: datetime, width: int = 60,
                 height: int = 5) -> list[str]:
    """Plot (time, units, kind) doses as bars, bolus (█) below basal (▒) in each column."""
    bolus, basal = defaultdict(float), defaultdict(float)
    for at, units, kind in doses:
        x = _column(at, start, end, width)
        if x is not None:
            (bolus if kind == "bolus" else basal)[x] += float(units)
    if not bolus and not basal:  # still draw the axis so the time labels are there
        return [f"Insulin delivered ({BOLUS_BAR} bolus  {BASAL_BAR} basal; units per column)",
                f"{'0':>{LABEL_WIDTH}}┤(no doses in this period)",
                " " * LABEL_WIDTH + "└" + "─" * width,
                _time_labels(start, end, width)]

    busiest = max(bolus.get(x, 0) + basal.get(x, 0) for x in set(bolus) | set(basal))

    def rows_for(units: float) -> int:
        return max(1, math.ceil(units / busiest * height)) if units > 0 else 0

    grid = [[" "] * width for _ in range(height)]
    for x in set(bolus) | set(basal):
        down, up = rows_for(bolus.get(x, 0)), rows_for(basal.get(x, 0))
        if down + up > height:  # rounding pushed past the top: trim the larger part
            if down >= up:
                down = height - up
            else:
                up = height - down
        for r in range(down):
            grid[height - 1 - r][x] = BOLUS_BAR
        for r in range(down, down + up):
            grid[height - 1 - r][x] = BASAL_BAR

    lines = [f"Insulin delivered ({BOLUS_BAR} bolus  {BASAL_BAR} basal; units per column)"]
    for r, row in enumerate(grid):
        label = f"{busiest:g}" if r == 0 else "0" if r == height - 1 else ""
        lines.append(f"{label:>{LABEL_WIDTH}}┤{''.join(row)}")
    lines.append(" " * LABEL_WIDTH + "└" + "─" * width)
    lines.append(_time_labels(start, end, width))
    return lines


def charts(readings, doses, start: datetime, end: datetime, low: float, high: float,
           width: int, glucose_height: int, dosing_height: int) -> list[str]:
    """Both charts on one shared time axis, ready to print."""
    if end <= start:
        end = start + timedelta(minutes=1)
    return (glucose_chart(readings, start, end, low, high, width, glucose_height)
            + dosing_chart(doses, start, end, width, dosing_height))
