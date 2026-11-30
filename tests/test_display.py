"""Tests for the text shown to the user."""

import unittest
from dataclasses import replace

from fakes import ORIGINAL

from sa818tui.display import compare, describe, summarize


class DescribeTest(unittest.TestCase):
  """Naming individual settings."""

  def test_values(self):
    settings = replace(ORIGINAL, wide=False, rx_tone="0012", tx_tone="023N")
    values = dict(describe(settings))
    self.assertEqual(values["RX tone"], "CTCSS 100.0 Hz")
    self.assertEqual(values["TX tone"], "DCS 023N")
    self.assertEqual(values["Bandwidth"], "12.5 kHz narrow")

  def test_unknown_tone_is_shown_as_is(self):
    values = dict(describe(replace(ORIGINAL, rx_tone="0099")))
    self.assertEqual(values["RX tone"], "0099")

  def test_summary_is_one_line(self):
    summary = summarize(ORIGINAL)
    self.assertNotIn("\n", summary)
    self.assertIn("TX freq 441.6250 MHz", summary)


class CompareTest(unittest.TestCase):
  """Marking differences between the radio and the form."""

  def marked(self, text):
    """Return the lines flagged as different."""
    return [line for line in text.splitlines()[:6] if line.startswith("*")]

  def test_match(self):
    text = compare(ORIGINAL, ORIGINAL)
    self.assertEqual(self.marked(text), [])
    self.assertIn("Matches the form.", text)

  def test_difference(self):
    text = compare(ORIGINAL, replace(ORIGINAL, squelch=5))
    self.assertEqual(len(self.marked(text)), 1)
    self.assertIn("Squelch", self.marked(text)[0])
    self.assertIn("differs from the form", text)

  def test_invalid_form(self):
    text = compare(ORIGINAL, None)
    self.assertEqual(self.marked(text), [])
    self.assertIn("incomplete or invalid", text)

  def test_firmware_is_optional(self):
    self.assertNotIn("Firmware", compare(ORIGINAL, ORIGINAL))
    self.assertIn("Firmware V1", compare(ORIGINAL, ORIGINAL, "V1"))


if __name__ == "__main__":
  unittest.main()
