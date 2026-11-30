"""Stand-ins for the hardware, shared by the tests."""

import threading

from sa818tui.ports import Port
from sa818tui.protocol import Radio, Settings

ORIGINAL_FIELDS = "1,441.6250,441.6250,0000,1,0000"
ORIGINAL = Settings(True, "441.6250", "441.6250", "0000", 1, "0000")
PORT = Port("/dev/fake0", "3-1", 1)
OTHER_PORT = Port("/dev/fake1", "3-2", 2)

REPLY_NAMES = {
  "AT+DMOSETGROUP": "+DMOSETGROUP",
  "AT+DMOSETVOLUME": "+DMOSETVOLUME",
  "AT+SETFILTER": "+DMOSETFILTER",
  "AT+SETTAIL": "+DMOSETTAIL",
}


class FakeModule:
  """Behaves like serial.Serial with an SA818S connected to it."""

  def __init__(self, fields=ORIGINAL_FIELDS):
    """Start with `fields` stored in the module."""
    self.fields = fields
    self.sent = []
    self.opened_with = None
    self.closed = False
    # Ways to misbehave
    self.silent = False
    self.unanswered = 0  # number of commands to ignore before answering
    self.mute_after_write = False
    self.status = "0"
    self.connect_status = "0"
    self.ignore_writes = False
    self.noise = b""  # sent ahead of every reply
    self.error = None  # raised by every write
    # When set, commands starting with `hold_at` wait for `release`.
    self.hold_at = None
    self.held = threading.Event()
    self.release = threading.Event()
    self._output = b""

  def __call__(self, *args, **kwargs):
    """Act as the serial port factory."""
    self.opened_with = (args, kwargs)
    self.closed = False
    return self

  def reset_input_buffer(self):
    self._output = b""

  def write(self, data):
    if self.error:
      raise self.error
    command = data.decode("ascii").removesuffix("\r\n")
    if self.hold_at and command.startswith(self.hold_at):
      self.held.set()
      self.release.wait(5)
    self.sent.append(command)
    if self.silent:
      return
    if self.unanswered:
      self.unanswered -= 1
      return
    reply = self._answer(command)
    self._output += self.noise + f"{reply}\r\n".encode("ascii")

  def read_until(self, _expected):
    # Hand the reply over in two pieces, as a slow port can.
    cut = max(1, len(self._output) // 2)
    chunk, self._output = self._output[:cut], self._output[cut:]
    return chunk

  def close(self):
    self.closed = True

  def commands_setting_something(self):
    """Return the commands sent that change the module."""
    return [command for command in self.sent if "SET" in command]

  def _answer(self, command):
    name, _, value = command.partition("=")
    if name == "AT+DMOCONNECT":
      return f"+DMOCONNECT:{self.connect_status}"
    if name == "AT+VERSION":
      return "+VERSION:SA818S_V1.1"
    if name == "AT+DMOREADGROUP":
      return f"+DMOREADGROUP:{self.fields}"
    if name == "AT+DMOSETGROUP":
      if self.status == "0" and not self.ignore_writes:
        self.fields = value
      self.silent = self.mute_after_write
    return f"{REPLY_NAMES[name]}:{self.status}"


def radio_factory(module):
  """Return a replacement for Radio that talks to `module` without delays."""
  def factory(port, trace=None):
    return Radio(port, trace=trace, timeout=0.05, settle=0,
                 serial_factory=module)
  return factory
