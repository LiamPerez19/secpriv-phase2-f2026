import unittest
from datetime import datetime, timedelta, timezone

from internal.cli import graph
from internal.cli.graph import (
    BASAL_BAR, BOLUS_BAR, HIGH_MARK, IN_RANGE, LABEL_WIDTH, LIMIT_LINE, LOW_MARK,
    charts, dosing_chart, glucose_chart,
)

START = datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc)
END = START + timedelta(hours=23, minutes=59)
WIDTH = 48


def plot(lines):
    """Just the plotted cells of each chart row (drop the y-axis labels)."""
    return [line[LABEL_WIDTH + 1:] for line in lines if "┤" in line]


class ColumnTests(unittest.TestCase):
    def test_start_and_end_map_to_the_edges(self):
        self.assertEqual(graph._column(START, START, END, 40), 0)
        self.assertEqual(graph._column(END, START, END, 40), 39)

    def test_outside_the_window_is_ignored(self):
        self.assertIsNone(graph._column(START - timedelta(minutes=1), START, END, 40))
        self.assertIsNone(graph._column(END + timedelta(minutes=1), START, END, 40))


class GlucoseChartTests(unittest.TestCase):
    def chart(self, points, height=10):
        return glucose_chart(points, START, END, 70, 180, WIDTH, height)

    def test_marks_show_high_low_and_in_range(self):
        lines = self.chart([(START, 100), (START + timedelta(hours=12), 250), (END, 50)])
        text = "\n".join(lines)
        self.assertIn(IN_RANGE, text)
        self.assertIn(HIGH_MARK, text)
        self.assertIn(LOW_MARK, text)
        rows = plot(lines)
        self.assertEqual(rows[0].count(HIGH_MARK), 1)       # the 250 sits at the top...
        self.assertIn(LOW_MARK, rows[-1] + rows[-2])         # ...and the 50 at the bottom
        self.assertEqual(rows[0][WIDTH // 2 - 1: WIDTH // 2 + 2].count(HIGH_MARK), 1)  # middle of the day

    def test_time_runs_left_to_right(self):
        rows = plot(self.chart([(START, 100), (END, 100)]))
        marked = [row for row in rows if IN_RANGE in row]
        self.assertEqual(len(marked), 1)
        self.assertTrue(marked[0].startswith(IN_RANGE) and marked[0].rstrip().endswith(IN_RANGE))

    def test_limit_lines_are_drawn_and_labelled(self):
        lines = self.chart([(START, 100)])
        self.assertEqual(sum(row.count(LIMIT_LINE) == WIDTH for row in plot(lines)), 2)
        labels = {line.split("┤")[0].strip() for line in lines if "┤" in line}
        self.assertTrue({"70", "180"} <= labels)

    def test_rows_and_axis_have_the_same_width(self):
        lines = self.chart([(START + timedelta(minutes=m), 100 + m % 50) for m in range(0, 1400, 7)])
        body = [line for line in lines[1:]]
        self.assertEqual({len(line) for line in body}, {LABEL_WIDTH + 1 + WIDTH})

    def test_a_worrying_reading_is_not_averaged_away(self):
        # two readings land in the same column: one high, one normal
        points = [(START, 100), (START + timedelta(minutes=1), 260)]
        text = "\n".join(self.chart(points))
        self.assertIn(HIGH_MARK, text)
        self.assertNotIn(IN_RANGE, text)

    def test_nothing_to_plot(self):
        self.assertEqual(self.chart([]), ["No glucose readings in this period."])
        outside = [(START - timedelta(days=2), 100)]
        self.assertEqual(self.chart(outside), ["No glucose readings in this period."])


class DosingChartTests(unittest.TestCase):
    def chart(self, doses, height=4):
        return dosing_chart(doses, START, END, WIDTH, height)

    def bars(self, lines):
        return [row for row in plot(lines)]

    def test_bar_height_follows_units(self):
        doses = [(START, 4, "bolus"), (START + timedelta(hours=12), 2, "bolus")]
        rows = self.bars(self.chart(doses))
        tall = sum(row[0] == BOLUS_BAR for row in rows)
        short = sum(row[WIDTH // 2] == BOLUS_BAR for row in rows if len(row) > WIDTH // 2)
        self.assertEqual(tall, 4)    # the biggest dose fills the chart
        self.assertEqual(short, 2)   # half the units, half the height

    def test_bolus_and_basal_stack_in_one_column(self):
        doses = [(START, 3, "bolus"), (START, 3, "basal")]
        column = [row[0] for row in self.bars(self.chart(doses))]   # top to bottom
        self.assertEqual(column.count(BOLUS_BAR), 2)
        self.assertEqual(column.count(BASAL_BAR), 2)
        self.assertEqual(column[-1], BOLUS_BAR)                       # bolus is the bottom part

    def test_small_doses_are_still_visible(self):
        doses = [(START, 100, "basal"), (START + timedelta(hours=6), 0.1, "bolus")]
        rows = self.bars(self.chart(doses))
        self.assertTrue(any(row[graph._column(START + timedelta(hours=6), START, END, WIDTH)] == BOLUS_BAR
                            for row in rows))

    def test_time_labels_under_the_axis(self):
        lines = self.chart([(START, 1, "bolus")])
        self.assertIn("05:00", lines[-1])
        self.assertIn("04:59", lines[-1])

    def test_longer_than_a_day_labels_include_the_date(self):
        lines = dosing_chart([(START, 1, "bolus")], START, START + timedelta(days=3), WIDTH, 3)
        self.assertIn("01-01 05:00", lines[-1])

    def test_no_doses_still_draws_the_axis(self):
        lines = self.chart([])
        self.assertTrue(any("no doses" in line for line in lines))
        self.assertIn("05:00", lines[-1])


class SharedAxisTests(unittest.TestCase):
    def test_both_charts_line_up_column_for_column(self):
        at = START + timedelta(hours=12)
        lines = charts([(at, 100)], [(at, 2, "bolus")], START, END, 70, 180, WIDTH, 8, 4)
        glucose_x = next(row.index(IN_RANGE) for row in plot(lines) if IN_RANGE in row)
        dose_x = next(row.index(BOLUS_BAR) for row in plot(lines) if BOLUS_BAR in row)
        self.assertEqual(glucose_x, dose_x)

    def test_chart_size_stays_in_bounds(self):
        width, glucose_height, dosing_height = graph.chart_size()
        self.assertTrue(30 <= width <= 72)
        self.assertTrue(6 <= glucose_height <= 12 and 3 <= dosing_height <= 6)


if __name__ == "__main__":
    unittest.main()
