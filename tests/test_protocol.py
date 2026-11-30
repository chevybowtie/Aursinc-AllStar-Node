"""Tests for the serial protocol."""

import errno
import os
import tempfile
import termios
import unittest
from dataclasses import replace
from unittest import mock

import serial
from fakes import ORIGINAL, ORIGINAL_FIELDS, FakeModule, radio_factory

from sa818tui.protocol import (OPEN_ATTEMPTS, TONES, NoReplyError, Radio,
                               RadioError, Settings, UnreadableSettingsError,
                               parse_frequency)


class FrequencyTest(unittest.TestCase):
  """parse_frequency accepts only what the module can be given."""

  def test_normalises(self):
    cases = {"446": "446.0000", " 441.625 ": "441.6250",
             "446.01250": "446.0125"}
    for text, expected in cases.items():
      with self.subTest(text=text):
        self.assertEqual(parse_frequency(text), expected)

  def test_accepts_band_edges(self):
    for text in ("134", "174", "400", "470"):
      with self.subTest(text=text):
        self.assertEqual(parse_frequency(text), f"{text}.0000")

  def test_rejects(self):
    cases = {
      "": "not a frequency", "abc": "not a frequency",
      "446,5": "not a frequency", "NaN": "outside", "inf": "outside",
      "133.9875": "outside", "174.0125": "outside", "399.9875": "outside",
      "470.0125": "outside", "-446": "outside", "1e400": "outside",
      "446.005": "multiple", "446.00625": "multiple",
    }
    for text, reason in cases.items():
      with self.subTest(text=text), self.assertRaisesRegex(RadioError, reason):
        parse_frequency(text)


class ToneTest(unittest.TestCase):
  """The tone table matches the datasheet."""

  def test_size(self):
    self.assertEqual(len(TONES), 1 + 38 + 2 * 83)

  def test_codes(self):
    expected = {"0000": "None", "0001": "CTCSS 67.0 Hz",
                "0012": "CTCSS 100.0 Hz", "0038": "CTCSS 250.3 Hz",
                "023N": "DCS 023N", "754I": "DCS 754I"}
    for code, name in expected.items():
      with self.subTest(code=code):
        self.assertEqual(TONES[code], name)
    self.assertNotIn("0039", TONES)


class SettingsTest(unittest.TestCase):
  """Validation and the module's text format."""

  def test_fields_round_trip(self):
    self.assertEqual(Settings.from_fields(ORIGINAL_FIELDS), ORIGINAL)
    self.assertEqual(ORIGINAL.to_fields(), ORIGINAL_FIELDS)

  def test_parsing_tolerates_spaces_and_lower_case(self):
    settings = Settings.from_fields("0, 446.0000, 446.0000, 023n, 4, 754i")
    self.assertEqual((settings.wide, settings.tx_tone, settings.rx_tone),
                     (False, "023N", "754I"))

  def test_parsing_keeps_out_of_range_values(self):
    settings = Settings.from_fields("1,999.0000,446.0000,0099,12,0000")
    self.assertEqual((settings.tx_freq, settings.squelch), ("999.0000", 12))

  def test_parsing_rejects_the_wrong_shape(self):
    for text in ("", "1,441.6250", ORIGINAL_FIELDS + ",0",
                 "2,446,446,0000,1,0000", "1,446,446,0000,x,0000"):
      with self.subTest(text=text), self.assertRaises(RadioError):
        Settings.from_fields(text)

  def test_validated_normalises_frequencies(self):
    settings = replace(ORIGINAL, tx_freq="446", rx_freq="447.5").validated()
    self.assertEqual((settings.tx_freq, settings.rx_freq),
                     ("446.0000", "447.5000"))

  def test_validated_rejects(self):
    changes = [{"tx_freq": ""}, {"rx_freq": "300"}, {"squelch": 9},
               {"squelch": -1}, {"tx_tone": "0039"}, {"rx_tone": "999N"}]
    for change in changes:
      with self.subTest(change=change), self.assertRaises(RadioError):
        replace(ORIGINAL, **change).validated()


class ConnectionTest(unittest.TestCase):
  """Opening the port and shaking hands."""

  def setUp(self):
    self.module = FakeModule()
    self.make_radio = radio_factory(self.module)

  def test_port_settings(self):
    with self.make_radio("fake"):
      pass
    args, kwargs = self.module.opened_with
    self.assertEqual(args, ("fake", 9600))
    self.assertTrue(kwargs["exclusive"])
    self.assertTrue(self.module.closed)

  def test_open_failure(self):
    def refuse(*_args, **_kwargs):
      raise serial.SerialException("Permission denied")

    with self.assertRaisesRegex(RadioError, "Cannot open fake.*Permission"):
      with Radio("fake", serial_factory=refuse):
        pass

  def open_with(self, *outcomes):
    """Open a radio whose port fails with each of `outcomes` in turn."""
    factory = mock.Mock(side_effect=[*outcomes, self.module])
    with mock.patch("sa818tui.protocol.OPEN_RETRY_DELAY", 0):
      with Radio("fake", timeout=0.05, settle=0, serial_factory=factory):
        pass
    return factory

  def test_termios_error_while_opening(self):
    with self.assertRaisesRegex(RadioError, "Cannot open fake"):
      self.open_with(termios.error(5, "Input/output error"))

  def test_waits_for_a_new_device_to_become_accessible(self):
    denied = serial.SerialException(errno.EACCES, "Permission denied")
    factory = self.open_with(denied, denied)
    self.assertEqual(factory.call_count, 3)

  def test_gives_up_if_access_stays_denied(self):
    denied = serial.SerialException(errno.EACCES, "Permission denied")
    with self.assertRaisesRegex(RadioError, "Permission denied"):
      self.open_with(*[denied] * OPEN_ATTEMPTS)

  def test_other_open_errors_are_not_retried(self):
    missing = serial.SerialException(errno.ENOENT, "No such file")
    factory = mock.Mock(side_effect=missing)
    with self.assertRaises(RadioError):
      with Radio("fake", serial_factory=factory):
        pass
    self.assertEqual(factory.call_count, 1)

  @unittest.skipIf(os.geteuid() == 0, "root can open any file")
  def test_pyserial_reports_denied_access_by_error_number(self):
    with tempfile.NamedTemporaryFile() as device:
      os.chmod(device.name, 0)
      with self.assertRaises(serial.SerialException) as caught:
        serial.Serial(device.name)
    self.assertEqual(caught.exception.errno, errno.EACCES)

  def test_retries_until_answered(self):
    self.module.unanswered = 2
    with self.make_radio("fake"):
      pass
    self.assertEqual(self.module.sent, ["AT+DMOCONNECT"] * 3)

  def test_gives_up_on_a_silent_radio(self):
    self.module.silent = True
    with self.assertRaisesRegex(NoReplyError, "PROGRAM mode"):
      with self.make_radio("fake"):
        pass
    self.assertEqual(len(self.module.sent), 3)
    self.assertTrue(self.module.closed)

  def test_refusal_is_not_retried(self):
    self.module.connect_status = "1"
    with self.assertRaisesRegex(RadioError, "refused"):
      with self.make_radio("fake"):
        pass
    self.assertEqual(len(self.module.sent), 1)
    self.assertTrue(self.module.closed)

  def test_serial_errors_are_reported_as_such(self):
    errors = (OSError("gone"), serial.SerialException("gone"),
              termios.error(5, "gone"))
    for error in errors:
      self.module.error = error
      with self.subTest(error=error):
        with self.assertRaisesRegex(RadioError, "Serial error.*gone"):
          with self.make_radio("fake"):
            pass
        self.assertTrue(self.module.closed)

  def test_closing_twice_is_harmless(self):
    with self.make_radio("fake") as radio:
      radio.close()
    self.assertTrue(self.module.closed)


class CommandTest(unittest.TestCase):
  """Commands sent to a connected radio."""

  def setUp(self):
    self.module = FakeModule()
    self.trace = []
    context = radio_factory(self.module)("fake", trace=self.trace.append)
    self.radio = context.__enter__()
    self.addCleanup(context.__exit__, None, None, None)

  def test_version(self):
    self.assertEqual(self.radio.version(), "SA818S_V1.1")

  def test_read(self):
    self.assertEqual(self.radio.read(), ORIGINAL)

  def test_traffic_is_traced(self):
    self.assertEqual(self.trace, ["> AT+DMOCONNECT", "< +DMOCONNECT:0"])

  def test_unrelated_lines_are_skipped(self):
    self.module.noise = b"\xff garbage\r\n+DMOERROR\r\n"
    self.assertEqual(self.radio.version(), "SA818S_V1.1")

  def test_program_sends_tx_before_rx(self):
    wanted = Settings(False, "447.5", "442.5", "0012", 4, "023N")
    before, after = self.radio.program(wanted)
    self.assertIn("AT+DMOSETGROUP=0,447.5000,442.5000,0012,4,023N",
                  self.module.sent)
    self.assertEqual(before, ORIGINAL)
    self.assertEqual(after, wanted.validated())

  def test_invalid_settings_are_never_sent(self):
    for method in (self.radio.write, self.radio.program):
      with self.subTest(method=method.__name__):
        with self.assertRaises(RadioError):
          method(replace(ORIGINAL, tx_freq="1"))
    self.assertEqual(self.module.sent, ["AT+DMOCONNECT"])

  def test_program_replaces_unreadable_settings(self):
    self.module.fields = "1,441.6250,441.6250,0000,,0000"
    before, after = self.radio.program(ORIGINAL)
    self.assertIsNone(before)
    self.assertEqual(after, ORIGINAL)

  def test_unreadable_settings_have_their_own_error(self):
    self.module.fields = "garbage"
    with self.assertRaises(UnreadableSettingsError):
      self.radio.read()

  def test_program_does_not_write_if_the_radio_stops_answering(self):
    self.module.silent = True
    with self.assertRaises(NoReplyError):
      self.radio.program(ORIGINAL)
    self.assertFalse(self.module.commands_setting_something())

  def test_failed_read_back_says_settings_were_accepted(self):
    self.module.mute_after_write = True
    with self.assertRaisesRegex(RadioError, "accepted.*reading them back"):
      self.radio.program(ORIGINAL)

  def test_volume(self):
    self.radio.set_volume(8)
    self.assertEqual(self.module.sent[-1], "AT+DMOSETVOLUME=8")

  def test_volume_range(self):
    for level in (0, 9, None):
      with self.subTest(level=level), self.assertRaises(RadioError):
        self.radio.set_volume(level)
    self.assertFalse(self.module.commands_setting_something())

  def test_filters_use_one_for_bypass(self):
    cases = {(True, True, True): "0,0,0", (False, True, True): "1,0,0",
             (True, False, True): "0,1,0", (True, True, False): "0,0,1"}
    for enabled, flags in cases.items():
      with self.subTest(enabled=enabled):
        self.radio.set_filters(*enabled)
        self.assertEqual(self.module.sent[-1], f"AT+SETFILTER={flags}")

  def test_tail(self):
    for enabled, flag in ((True, "1"), (False, "0")):
      with self.subTest(enabled=enabled):
        self.radio.set_tail(enabled)
        self.assertEqual(self.module.sent[-1], f"AT+SETTAIL={flag}")

  def test_rejections(self):
    self.module.status = "1"
    cases = {
      "settings": lambda: self.radio.write(ORIGINAL),
      "volume": lambda: self.radio.set_volume(4),
      "filters": lambda: self.radio.set_filters(True, True, True),
      "tail tone": lambda: self.radio.set_tail(False),
    }
    for name, action in cases.items():
      with self.subTest(name=name):
        with self.assertRaisesRegex(RadioError, f"rejected the {name}"):
          action()

  def test_no_reply_names_the_command_without_its_values(self):
    self.module.silent = True
    with self.assertRaisesRegex(NoReplyError, r"AT\+DMOSETVOLUME$"):
      self.radio.set_volume(4)


if __name__ == "__main__":
  unittest.main()
