"""SA818S serial protocol, following the NiceRF SA818S datasheet V1.3."""

import errno
import termios
import time
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation

import serial

BAUDRATE = 9600
CONNECT_ATTEMPTS = 3
# A new device node may be listed before udev has set its permissions.
OPEN_ATTEMPTS = 6
OPEN_RETRY_DELAY = 0.25  # seconds
NO_TONE = "0000"
BANDS = ((Decimal(134), Decimal(174)), (Decimal(400), Decimal(470)))
FREQUENCY_STEP = Decimal("0.0125")  # MHz
SQUELCH_LEVELS = range(9)
VOLUME_LEVELS = range(1, 9)

# CTCSS tones in Hz. The position in this table, from 1, is the tone code.
CTCSS = (
  "67.0", "71.9", "74.4", "77.0", "79.7", "82.5", "85.4", "88.5", "91.5",
  "94.8", "97.4", "100.0", "103.5", "107.2", "110.9", "114.8", "118.8",
  "123.0", "127.3", "131.8", "136.5", "141.3", "146.2", "151.4", "156.7",
  "162.2", "167.9", "173.8", "179.9", "186.2", "192.8", "203.5", "210.7",
  "218.1", "225.7", "233.6", "241.8", "250.3",
)

# DCS codes. Each is sent with a suffix: N (normal) or I (inverted).
DCS = (
  "023", "025", "026", "031", "032", "043", "047", "051", "054", "065", "071",
  "072", "073", "074", "114", "115", "116", "125", "131", "132", "134", "143",
  "152", "155", "156", "162", "165", "172", "174", "205", "223", "226", "243",
  "244", "245", "251", "261", "263", "265", "271", "306", "311", "315", "331",
  "343", "346", "351", "364", "365", "371", "411", "412", "413", "423", "431",
  "432", "445", "464", "465", "466", "503", "506", "516", "532", "546", "565",
  "606", "612", "624", "627", "631", "632", "654", "662", "664", "703", "712",
  "723", "731", "732", "734", "743", "754",
)

# Every tone code the module accepts, mapped to its name.
TONES = {
  NO_TONE: "None",
  **{f"{code:04d}": f"CTCSS {hz} Hz" for code, hz in enumerate(CTCSS, 1)},
  **{f"{code}{suffix}": f"DCS {code}{suffix}"
     for code in DCS for suffix in "NI"},
}


class RadioError(Exception):
  """A problem worth showing to the user."""


class NoReplyError(RadioError):
  """The radio did not answer a command in time."""


class UnreadableSettingsError(RadioError):
  """The radio answered with settings that cannot be understood."""


def parse_frequency(text):
  """Validate a frequency in MHz and return it as the module expects it."""
  text = text.strip()
  try:
    frequency = Decimal(text)
  except InvalidOperation:
    raise RadioError(f"'{text}' is not a frequency in MHz") from None
  if not (frequency.is_finite()
          and any(low <= frequency <= high for low, high in BANDS)):
    raise RadioError(f"{text} MHz is outside 134-174 and 400-470 MHz")
  if frequency % FREQUENCY_STEP:
    raise RadioError(f"{text} MHz is not a multiple of 12.5 kHz")
  return f"{frequency:.4f}"


@dataclass(frozen=True)
class Settings:
  """The settings that can be both programmed and read back."""

  wide: bool
  tx_freq: str
  rx_freq: str
  tx_tone: str
  squelch: int
  rx_tone: str

  def validated(self):
    """Return a normalised copy, or raise RadioError."""
    for tone in (self.tx_tone, self.rx_tone):
      if tone not in TONES:
        raise RadioError(f"Unknown tone code '{tone}'")
    if self.squelch not in SQUELCH_LEVELS:
      raise RadioError("Squelch must be between 0 and 8")
    return replace(self, tx_freq=parse_frequency(self.tx_freq),
                   rx_freq=parse_frequency(self.rx_freq))

  def to_fields(self):
    """Format the settings as the module's comma-separated fields."""
    return ",".join((str(int(self.wide)), self.tx_freq, self.rx_freq,
                     self.tx_tone, str(self.squelch), self.rx_tone))

  @classmethod
  def from_fields(cls, text):
    """Parse the module's comma-separated fields.

    Values are not range checked, so that whatever the radio holds can be
    shown. Only text of the wrong shape raises UnreadableSettingsError.
    """
    try:
      wide, tx_freq, rx_freq, tx_tone, squelch, rx_tone = (
        field.strip() for field in text.split(","))
      return cls({"0": False, "1": True}[wide], tx_freq, rx_freq,
                 tx_tone.upper(), int(squelch), rx_tone.upper())
    except (KeyError, ValueError):
      raise UnreadableSettingsError(
        f"Unexpected settings from the radio: {text}") from None


def _discard(_line):
  """Ignore a line of serial traffic."""


class Radio:
  """One module on one serial port. Use as a context manager."""

  def __init__(self, port, trace=None, timeout=2.0, settle=0.3,
               serial_factory=serial.Serial):
    """Prepare to talk to the module on `port`; nothing is opened yet.

    `trace` is called with each line sent and received. `timeout` limits the
    wait for a reply, and `settle` is the pause after opening the port, both
    in seconds.
    """
    self.port = port
    self.timeout = timeout
    self.settle = settle
    self._trace = trace or _discard
    self._serial_factory = serial_factory
    self._serial = None

  def __enter__(self):
    """Open the port and check that the module answers."""
    self._open()
    try:
      time.sleep(self.settle)
      self._connect()
    except BaseException:
      self.close()
      raise
    return self

  def __exit__(self, *_exc_info):
    """Close the port."""
    self.close()

  def close(self):
    """Close the port if it is open."""
    if self._serial is not None:
      self._serial.close()
      self._serial = None

  def version(self):
    """Return the module's firmware version."""
    return self._query("AT+VERSION", "+VERSION:")

  def read(self):
    """Return the Settings stored in the module."""
    reply = self._query("AT+DMOREADGROUP", "+DMOREADGROUP:")
    return Settings.from_fields(reply)

  def write(self, settings):
    """Validate `settings` and store them in the module."""
    fields = settings.validated().to_fields()
    self._command(f"AT+DMOSETGROUP={fields}", "+DMOSETGROUP:", "settings")

  def program(self, settings):
    """Write `settings` and read them back. Return (before, after).

    `before` is None if the old settings could not be understood, which does
    not stop them being replaced.
    """
    settings = settings.validated()
    try:
      before = self.read()
    except UnreadableSettingsError:
      before = None
    self.write(settings)
    try:
      after = self.read()
    except RadioError as err:
      raise RadioError("The radio accepted the settings, but reading them "
                       f"back failed: {err}") from err
    return before, after

  def set_volume(self, level):
    """Set the audio output volume, from 1 to 8."""
    if level not in VOLUME_LEVELS:
      raise RadioError("Volume must be between 1 and 8")
    self._command(f"AT+DMOSETVOLUME={level}", "+DMOSETVOLUME:", "volume")

  def set_filters(self, emphasis, highpass, lowpass):
    """Set the audio filters. Each argument is True to enable that filter."""
    # The module's flags mean "bypass", so an enabled filter is sent as 0.
    flags = ",".join(str(int(not enabled))
                     for enabled in (emphasis, highpass, lowpass))
    self._command(f"AT+SETFILTER={flags}", "+DMOSETFILTER:", "filters")

  def set_tail(self, enabled):
    """Turn the transmit tail tone on or off."""
    self._command(f"AT+SETTAIL={int(enabled)}", "+DMOSETTAIL:", "tail tone")

  def _open(self):
    """Open the serial port for exclusive use.

    Denied access is retried briefly, in case the device has only just
    appeared.
    """
    for attempts_left in reversed(range(OPEN_ATTEMPTS)):
      try:
        self._serial = self._serial_factory(
          self.port, BAUDRATE, timeout=0.2, write_timeout=self.timeout,
          exclusive=True)
        return
      except (serial.SerialException, OSError, termios.error) as err:
        denied = getattr(err, "errno", None) in (errno.EACCES, errno.EPERM)
        if not (denied and attempts_left):
          raise RadioError(f"Cannot open {self.port}: {err}") from err
      time.sleep(OPEN_RETRY_DELAY)

  def _connect(self):
    """Perform the handshake, retrying if there is no answer."""
    for _ in range(CONNECT_ATTEMPTS):
      try:
        status = self._query("AT+DMOCONNECT", "+DMOCONNECT:")
      except NoReplyError:
        continue
      if status != "0":
        raise RadioError(f"The radio refused the connection (status {status})")
      return
    raise NoReplyError(f"The radio on {self.port} is not responding. Check "
                       "that the dongle is in PROGRAM mode.")

  def _command(self, command, prefix, description):
    """Send a command that the module answers with a status; require 0."""
    status = self._query(command, prefix)
    if status != "0":
      raise RadioError(
        f"The radio rejected the {description} (status {status})")

  def _query(self, command, prefix):
    """Send a command and return what follows `prefix` in the reply."""
    try:
      self._send(command)
      return self._await_reply(command, prefix)
    except (serial.SerialException, OSError, termios.error) as err:
      raise RadioError(f"Serial error on {self.port}: {err}") from err

  def _send(self, command):
    """Discard stale input and send one command line."""
    self._serial.reset_input_buffer()
    self._trace(f"> {command}")
    self._serial.write(f"{command}\r\n".encode("ascii"))

  def _await_reply(self, command, prefix):
    """Read lines until one starts with `prefix`, or time runs out."""
    deadline = time.monotonic() + self.timeout
    pending = b""
    while time.monotonic() < deadline:
      pending += self._serial.read_until(b"\n")
      while b"\n" in pending:
        raw_line, pending = pending.split(b"\n", 1)
        line = raw_line.decode("ascii", errors="replace").strip()
        self._trace(f"< {line}")
        if line.startswith(prefix):
          return line[len(prefix):].strip()
    name = command.split("=")[0]
    raise NoReplyError(f"No valid reply to {name}")
