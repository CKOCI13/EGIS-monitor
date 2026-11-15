"""Tests for the relay state machine (no D-Bus needed)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'dbus-egis-monitor'))
import egis_monitor as em  # noqa: E402

C, I, U = em.CONNECTED, em.ISOLATED, em.UNKNOWN


class TrackerTest(unittest.TestCase):
    def test_first_reading_is_not_a_switch(self):
        t = em.RelayTracker(debounce=2)
        self.assertIsNone(t.sample(0, C))
        self.assertEqual(t.state, C)
        self.assertEqual(t.total_switches, 0)

    def test_switch_needs_debounce(self):
        t = em.RelayTracker(debounce=2)
        t.sample(0, C)
        self.assertIsNone(t.sample(10, I))
        self.assertIsNone(t.sample(11, I))
        ev = t.sample(12, I, {'v12': 12.5})
        self.assertEqual(ev['state'], I)
        self.assertEqual(ev['time'], 10)          # switch time = when it first changed
        self.assertEqual(ev['context'], {'v12': 12.5})
        self.assertEqual(t.total_switches, 1)

    def test_bounce_is_ignored(self):
        t = em.RelayTracker(debounce=2)
        t.sample(0, C)
        for k in range(10):                       # flips every 0.5 s never settles
            t.sample(1 + k * 0.5, I if k % 2 == 0 else C)
        self.assertEqual(t.state, C)
        self.assertEqual(t.total_switches, 0)

    def test_lost_input_is_not_a_switch(self):
        t = em.RelayTracker(debounce=0)
        t.sample(0, C)
        t.sample(5, U)
        t.sample(6, C)
        self.assertEqual(t.total_switches, 0)

    def test_time_in_state(self):
        t = em.RelayTracker(debounce=0)
        for s in range(0, 11):
            t.sample(s, C)
        self.assertAlmostEqual(t.seconds[C], 10)
        t.sample(500, C)                          # gap > 60 s (script stopped): not counted
        self.assertAlmostEqual(t.seconds[C], 10)

    def test_cycling(self):
        t = em.RelayTracker(debounce=0, max_switches=3, window=3600)
        t.sample(0, C)
        for k in range(1, 5):
            t.sample(k * 60, I if k % 2 else C)
        self.assertEqual(t.total_switches, 4)
        self.assertTrue(t.cycling(300))
        self.assertFalse(t.cycling(300 + 3600))

    def test_totals_round_trip(self):
        t = em.RelayTracker(debounce=0)
        t.sample(0, C)
        t.sample(10, I)
        t2 = em.RelayTracker(totals=t.totals())
        self.assertEqual(t2.total_switches, 1)
        self.assertEqual(len(t2.events), 1)

    def test_timeline_covers_window(self):
        now = 100000.0
        events = [{'time': now - 3600, 'state': I}, {'time': now - 600, 'state': C}]
        segs = em.timeline(events, now, C, now - 600)
        self.assertEqual(segs[-1], (now - 600, now, C))
        self.assertEqual(segs[0][2], I)


if __name__ == '__main__':
    unittest.main()
