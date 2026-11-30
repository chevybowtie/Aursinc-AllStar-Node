"""The tasks performed on a connected radio.

Each job takes an open Radio as its last argument and returns an Outcome.
"""

from dataclasses import dataclass
from typing import Optional

from .display import summarize
from .protocol import Settings


@dataclass(frozen=True)
class Outcome:
  """What a finished job has to tell the user."""

  message: str
  severity: str = "success"
  settings: Optional[Settings] = None  # None if the job read nothing
  firmware: str = ""
  log_lines: tuple = ()


def read_settings(radio):
  """Read the radio's firmware version and settings."""
  firmware = radio.version()
  return Outcome("Settings read from the radio.", settings=radio.read(),
                 firmware=firmware)


def program_settings(wanted, radio):
  """Program `wanted`, which must be validated, and verify the result."""
  firmware = radio.version()
  before, after = radio.program(wanted)
  if after == wanted:
    message, severity = "Programmed and verified by reading back.", "success"
  else:
    message = ("The radio accepted the command, but what it reports differs "
               "from the form.")
    severity = "error"
  return Outcome(message, severity, after, firmware,
                 (f"Before: {summarize(before)}",))


def send_setting(change, confirmation, radio):
  """Apply a setting that cannot be read back, by calling `change(radio)`."""
  change(radio)
  return Outcome(f"{confirmation} The radio accepted it.")
