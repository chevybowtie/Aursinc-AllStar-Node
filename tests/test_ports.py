"""Tests for finding serial ports."""

import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from sa818tui.ports import Port, find_ports


def adapter(device, location="3-1", vid=0x1A86, pid=0x7523):
  """Imitate an entry from pyserial's port list."""
  return SimpleNamespace(device=device, location=location, vid=vid, pid=pid)


class DetectionTest(unittest.TestCase):
  """Which of the system's serial ports are offered."""

  def find(self, *adapters, missing=()):
    """Run find_ports against a pretend system."""
    def stat(path):
      if path in missing:
        raise FileNotFoundError(path)
      return SimpleNamespace(st_ino=7)

    with mock.patch("sa818tui.ports.list_ports.comports",
                    return_value=list(adapters)), \
         mock.patch("sa818tui.ports.os.stat", side_effect=stat):
      return find_ports()

  def test_only_ch340_adapters(self):
    found = self.find(
      adapter("/dev/ttyUSB0"),
      adapter("/dev/ttyUSB1", vid=0x10C4, pid=0xEA60),
      adapter("/dev/ttyS0", location=None, vid=None, pid=None))
    self.assertEqual(found, [Port("/dev/ttyUSB0", "3-1", 7)])

  def test_interface_suffix_is_dropped(self):
    found = self.find(adapter("/dev/ttyUSB0", location="3-1.4:1.0"))
    self.assertEqual(found[0].usb_port, "3-1.4")

  def test_unknown_location(self):
    found = self.find(adapter("/dev/ttyUSB0", location=None))
    self.assertEqual(found[0].usb_port, "")

  def test_sorted_by_usb_port(self):
    found = self.find(adapter("/dev/ttyUSB0", "5-2"),
                      adapter("/dev/ttyUSB1", "1-4"))
    self.assertEqual([port.usb_port for port in found], ["1-4", "5-2"])

  def test_vanished_device_is_left_out(self):
    found = self.find(adapter("/dev/ttyUSB0"), missing={"/dev/ttyUSB0"})
    self.assertEqual(found, [])


class NamedPortTest(unittest.TestCase):
  """A port given with --port."""

  def test_existing(self):
    with tempfile.NamedTemporaryFile() as device:
      found = find_ports(device.name)
    self.assertEqual([port.device for port in found], [device.name])

  def test_missing(self):
    self.assertEqual(find_ports("/nonexistent/tty"), [])

  def test_recreated_device_compares_unequal(self):
    self.assertNotEqual(Port("/dev/ttyUSB0", "3-1", 1),
                        Port("/dev/ttyUSB0", "3-1", 2))


class LabelTest(unittest.TestCase):
  """How a port is named on screen."""

  def test_with_usb_port(self):
    self.assertEqual(Port("/dev/ttyUSB0", "3-1").label,
                     "USB port 3-1  (/dev/ttyUSB0)")

  def test_without_usb_port(self):
    self.assertEqual(Port("/dev/ttyAMA0").label, "/dev/ttyAMA0")


if __name__ == "__main__":
  unittest.main()
