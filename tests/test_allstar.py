"""Tests for the suggested AllStarLink settings."""

import unittest

from sa818tui.allstar import device_string, suggested_config


def settings(text, section):
  """Return the name/value pairs following a "; file.conf" heading."""
  body = text.split(f"; {section}\n")[1].split("\n\n")[0]
  lines = (line.split(";")[0] for line in body.splitlines())
  return {name.strip(): value.strip()
          for name, found, value in (line.partition("=") for line in lines)
          if found}


class DeviceStringTest(unittest.TestCase):
  """Naming the sound device."""

  def test_first_interface_of_the_usb_port(self):
    self.assertEqual(device_string("3-1"), "3-1:1.0")
    self.assertEqual(device_string("1-5.2"), "1-5.2:1.0")


class ConfigTest(unittest.TestCase):
  """The suggested configuration."""

  def test_radio_interface(self):
    values = settings(suggested_config("3-1"), "simpleusb.conf")
    expected = {"devstr": "3-1:1.0", "hdwtype": "0",
                "carrierfrom": "usbinvert", "ctcssfrom": "no",
                "invertptt": "no", "deemphasis": "no", "preemphasis": "no"}
    self.assertEqual({name: values[name] for name in expected}, expected)

  def test_node_settings(self):
    values = settings(suggested_config("3-1"), "rpt.conf")
    self.assertEqual(values, {"rxchannel": "SimpleUSB/1999", "duplex": "1"})

  def test_unknown_usb_port_leaves_devstr_empty(self):
    values = settings(suggested_config(), "simpleusb.conf")
    self.assertEqual(values["devstr"], "")

  def test_fits_an_80_column_terminal(self):
    for usb_port in ("", "3-1", "10-4.4.4.4"):
      with self.subTest(usb_port=usb_port):
        lines = suggested_config(usb_port).splitlines()
        self.assertLessEqual(max(map(len, lines)), 72)


if __name__ == "__main__":
  unittest.main()
