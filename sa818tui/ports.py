"""Find dongles that are in PROGRAM mode."""

import os
from dataclasses import dataclass

from serial.tools import list_ports

CH340_USB_ID = (0x1A86, 0x7523)  # vendor, product


class ScanError(Exception):
  """The list of serial ports could not be read."""


@dataclass(frozen=True)
class Port:
  """A serial port that may have a dongle on it."""

  device: str
  usb_port: str = ""
  # Changes when a device node is recreated, so a quick swap is noticed.
  inode: int = 0

  @property
  def label(self):
    """Name the port for the user."""
    if self.usb_port:
      return f"USB port {self.usb_port}  ({self.device})"
    return self.device


def find_ports(device=None):
  """Return the CH340 serial ports, or just `device` if one is named.

  Raise ScanError if the system's ports cannot be listed at the moment.
  """
  adapters = _detect_adapters()
  if device:
    # A named dongle, perhaps given as a link, still has a known USB port.
    candidates = [(device, adapters.get(os.path.realpath(device), ""))]
  else:
    candidates = adapters.items()
  ports = []
  for path, usb_port in candidates:
    inode = _inode(path)
    if inode is not None:
      ports.append(Port(path, usb_port, inode))
  return sorted(ports, key=lambda port: (port.usb_port, port.device))


def _detect_adapters():
  """Map each CH340 adapter's device to its USB port."""
  try:
    found = list_ports.comports()
  except (OSError, TypeError, ValueError) as err:
    # pyserial fails like this if a device is unplugged while it is read.
    raise ScanError(f"Cannot list the serial ports: {err}") from err
  # A location looks like "3-1" or "3-1:1.0"; the part after ":" is dropped.
  return {info.device: (info.location or "").split(":")[0]
          for info in found if (info.vid, info.pid) == CH340_USB_ID}


def _inode(device):
  """Return the inode of a device node, or None if it does not exist."""
  try:
    return os.stat(device).st_ino
  except OSError:
    return None
