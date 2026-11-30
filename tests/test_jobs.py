"""Tests for the tasks performed on a radio."""

import unittest
from dataclasses import replace

from fakes import ORIGINAL, FakeModule, radio_factory

from sa818tui import jobs


class JobTest(unittest.TestCase):
  """Each job reports what happened."""

  def setUp(self):
    self.module = FakeModule()

  def run_job(self, job, *args):
    """Run a job on a connected fake radio."""
    with radio_factory(self.module)("fake") as radio:
      return job(*args, radio)

  def test_read_changes_nothing(self):
    outcome = self.run_job(jobs.read_settings)
    self.assertEqual(outcome.settings, ORIGINAL)
    self.assertEqual(outcome.firmware, "SA818S_V1.1")
    self.assertEqual(outcome.severity, "success")
    self.assertFalse(self.module.commands_setting_something())

  def test_program_verifies_and_logs_old_settings(self):
    wanted = replace(ORIGINAL, tx_freq="446.0000")
    outcome = self.run_job(jobs.program_settings, wanted)
    self.assertEqual(outcome.severity, "success")
    self.assertEqual(outcome.settings, wanted)
    self.assertIn("441.6250", outcome.log_lines[0])

  def test_program_notes_unreadable_old_settings(self):
    self.module.fields = "garbage"
    outcome = self.run_job(jobs.program_settings, ORIGINAL)
    self.assertEqual(outcome.severity, "success")
    self.assertIn("could not be read", outcome.log_lines[0])

  def test_program_reports_a_mismatch(self):
    self.module.ignore_writes = True
    wanted = replace(ORIGINAL, tx_freq="446.0000")
    outcome = self.run_job(jobs.program_settings, wanted)
    self.assertEqual(outcome.severity, "error")
    self.assertIn("differs", outcome.message)
    self.assertEqual(outcome.settings, ORIGINAL)

  def test_send_setting(self):
    outcome = self.run_job(
      jobs.send_setting, lambda radio: radio.set_volume(3), "Done.")
    self.assertEqual(self.module.sent[-1], "AT+DMOSETVOLUME=3")
    self.assertEqual(outcome.message, "Done. The radio accepted it.")
    self.assertIsNone(outcome.settings)


if __name__ == "__main__":
  unittest.main()
