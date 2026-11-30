"""The terminal user interface."""

import argparse
from dataclasses import fields
from functools import partial

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import (Button, Collapsible, Footer, Header, Input, Label,
                             RichLog, Select, Static)

from . import jobs
from .allstar import suggested_config
from .display import compare
from .jobs import JobKind
from .ports import ScanError, find_ports
from .protocol import (NO_TONE, SQUELCH_LEVELS, TONES, VOLUME_LEVELS, Radio,
                       RadioError, Settings)

NO_DEVICE = ("No dongle in PROGRAM mode found. Plug one in, or flip its "
             "USB-C plug.")
MISSING_PORT = ("Serial port {} was not found. Check the --port path, or "
                "reconnect the adapter.")
NOT_READY = ("Not programmed: F2 was pressed before the app was ready. "
             "Press F2 again.")
BLANK_FORM = Settings(wide=True, tx_freq="", rx_freq="", tx_tone=NO_TONE,
                      squelch=1, rx_tone=NO_TONE)
# The form has one widget for each setting, with the setting's name as its id.
FORM_FIELDS = tuple(field.name for field in fields(Settings))

TONE_OPTIONS = [(name, code) for code, name in TONES.items()]
BANDWIDTH_OPTIONS = [("25 kHz (wide)", True), ("12.5 kHz (narrow)", False)]
SQUELCH_OPTIONS = [("0 (open)" if level == 0 else str(level), level)
                   for level in SQUELCH_LEVELS]
VOLUME_OPTIONS = [(str(level), level) for level in VOLUME_LEVELS]
ON_OFF_OPTIONS = [("On", "on"), ("Off", "off")]

# Buttons that talk to the radio, so need a dongle and no job running.
RADIO_BUTTONS = ("read", "program", "set_volume", "set_filters", "set_tail")


class SA818App(App, inherit_bindings=False):
  """Read and program the radio on a selected serial port."""

  TITLE = "SA818S programmer"

  CSS = """
  #status { height: auto; padding: 0 1; background: $panel; }
  #status.success { background: $success; color: $text; }
  #status.error { background: $error; color: $text; }
  #status.warning { background: $warning; color: $text; }
  #device-row { height: auto; }
  #device { width: 1fr; }
  #panels { height: auto; }
  .panel { height: auto; border: round $primary; padding: 0 1; }
  #current { width: 2fr; min-width: 30; }
  #form { width: 3fr; }
  .row { height: auto; }
  #form Label { width: 14; }
  #form Input, #form Select { width: 1fr; }
  #form Input { height: 1; border: none; padding: 0 1; }
  #form Input:focus { background: $primary; }
  #form SelectCurrent, #audio SelectCurrent {
    height: 1; border: none; padding: 0 1;
  }
  #form Select:focus > SelectCurrent, #audio Select:focus > SelectCurrent {
    border: none; background: $primary;
  }
  #audio { height: auto; }
  .group { height: auto; margin-bottom: 1; }
  .fields { height: auto; width: 34; }
  #audio Label { width: 18; }
  #audio Select { width: 16; }
  #audio Button { height: 1; min-width: 17; border: none; margin-left: 2; }
  #audio #set_filters { margin: 1 0 0 2; }
  .buttons { height: auto; align-horizontal: right; }
  .buttons Button { margin-left: 1; }
  #log { height: 12; }
  #allstar { width: auto; }
  """

  BINDINGS = [
    Binding("f5", "read", "Read radio"),
    Binding("f2", "program", "Program radio"),
    Binding("f10", "quit", "Quit", priority=True),
    # Replacing Textual's own bindings drops Ctrl+Q. Keep its Ctrl+C hint,
    # which tells the user how to quit.
    Binding("ctrl+c", "help_quit", show=False, system=True),
  ]

  def __init__(self, port=None, finder=find_ports, radio_factory=Radio,
               poll_interval=1.0):
    """Set up the app.

    `port` names a serial port to use instead of detecting adapters. The
    other arguments let tests replace the hardware.
    """
    super().__init__()
    self._requested_device = port
    self._find_ports = finder
    self._radio_factory = radio_factory
    self._poll_interval = poll_interval
    self.ports = []
    self.selected_port = None
    self.on_radio = None  # Settings last read from the selected dongle
    self.firmware = ""
    self.current_job = None  # the JobKind of the job now running
    self._job_port = None
    self._needs_read = False
    # (message, severity): bad news about a write, kept until the user acts
    self._alert = None
    self._quit_pending = False

  @property
  def busy(self):
    """Whether a job is running."""
    return self.current_job is not None

  # Layout

  def compose(self) -> ComposeResult:
    """Build the screen."""
    yield Header()
    yield Static(self._no_device_message(), id="status", markup=False)
    with VerticalScroll():
      with Horizontal(id="device-row"):
        yield Select([], prompt="No dongle found", id="device")
        yield Button("Read (F5)", id="read")
      with Horizontal(id="panels"):
        with Vertical(id="current", classes="panel"):
          yield Static("", id="reading", markup=False)
        with Vertical(id="form", classes="panel"):
          yield from self._compose_form()
      with Collapsible(title="Audio settings (cannot be read back)"):
        yield from self._compose_audio()
      with Collapsible(title="Serial log"):
        yield RichLog(id="log", wrap=True, markup=False)
      with Collapsible(title="AllStarLink settings", collapsed=False):
        yield Static(suggested_config(), id="allstar", markup=False)
    yield Footer()

  def _compose_form(self):
    """Build the fields for the settings to be programmed."""
    for name, label in (("rx_freq", "RX frequency"),
                        ("tx_freq", "TX frequency")):
      yield from self._labelled(label, Input(
        placeholder="MHz, e.g. 446.0000", id=name))
    yield from self._choice("RX tone", "rx_tone", TONE_OPTIONS,
                            BLANK_FORM.rx_tone)
    yield from self._choice("TX tone", "tx_tone", TONE_OPTIONS,
                            BLANK_FORM.tx_tone)
    yield from self._choice("Bandwidth", "wide", BANDWIDTH_OPTIONS,
                            BLANK_FORM.wide)
    yield from self._choice("Squelch", "squelch", SQUELCH_OPTIONS,
                            BLANK_FORM.squelch)
    with Horizontal(classes="buttons"):
      yield Button("Copy from radio", id="copy")
      yield Button("Program (F2)", variant="primary", id="program")

  def _compose_audio(self):
    """Build the write-only audio settings."""
    with Vertical(id="audio"):
      with Horizontal(classes="group"):
        with Vertical(classes="fields"):
          yield from self._labelled("Volume", Select(
            VOLUME_OPTIONS, prompt="Choose", id="volume"))
        yield Button("Set volume", id="set_volume")
      with Horizontal(classes="group"):
        with Vertical(classes="fields"):
          for label, name in (("Pre/de-emphasis", "emphasis"),
                              ("High-pass", "highpass"),
                              ("Low-pass", "lowpass")):
            yield from self._choice(label, name, ON_OFF_OPTIONS, "on")
        yield Button("Set filters", id="set_filters")
      with Horizontal(classes="group"):
        with Vertical(classes="fields"):
          yield from self._choice("Tail tone", "tail", ON_OFF_OPTIONS, "off")
        yield Button("Set tail tone", id="set_tail")

  def _labelled(self, label, widget):
    """Put a label to the left of a widget."""
    with Horizontal(classes="row"):
      yield Label(label)
      yield widget

  def _choice(self, label, name, options, value):
    """Build a labelled drop-down list that always has a value."""
    yield from self._labelled(label, Select(
      options, value=value, allow_blank=False, id=name))

  def on_mount(self):
    """Show the initial state and start watching for dongles."""
    self._widget("#current").border_title = "On the radio"
    self._widget("#form").border_title = "New settings"
    self._refresh_comparison()
    self._update_buttons()
    self.poll_ports()
    self.set_interval(self._poll_interval, self.poll_ports)

  def _widget(self, selector, widget_type=None):
    """Find a widget on the main screen, even while a popup covers it."""
    main_screen = self.screen_stack[0]
    if widget_type is None:
      return main_screen.query_one(selector)
    return main_screen.query_one(selector, widget_type)

  def _value(self, name):
    """Return the value of the form field or drop-down list called `name`."""
    return self._widget(f"#{name}").value

  # Devices

  def poll_ports(self):
    """Notice dongles being plugged in, unplugged or swapped."""
    try:
      ports = self._find_ports(self._requested_device)
    except ScanError:
      return  # try again at the next poll
    if ports == self.ports:
      return
    previous = self.selected_port
    self.ports = ports
    if previous not in ports:
      self._select_port(ports[0] if ports else None)
    self._list_ports()
    if previous and not ports:
      self._show_news(self._no_device_message())

  def _list_ports(self):
    """Fill the device list and highlight the selected port."""
    device_list = self._widget("#device", Select)
    device_list.set_options([(port.label, port.device) for port in self.ports])
    if self.selected_port:
      device_list.value = self.selected_port.device

  def _select_port(self, port):
    """Switch to another port, or to none, and read its radio."""
    self.selected_port = port
    self.on_radio = None
    self.firmware = ""
    self._needs_read = port is not None
    # Keep the last dongle's settings on screen after it is unplugged, as they
    # are needed once it has been flipped to USE.
    if port:
      self._widget("#allstar", Static).update(suggested_config(port.usb_port))
    self._refresh_comparison()
    self._update_buttons()
    self._read_if_needed()

  def _read_if_needed(self):
    """Read a newly selected dongle as soon as nothing else is running."""
    if self._needs_read and not self.busy:
      self._needs_read = False
      self._start_read()

  # Events

  def on_select_changed(self, event: Select.Changed):
    """React to a new device choice or an edited setting."""
    if event.select.id != "device":
      self._refresh_comparison()
      return
    for port in self.ports:
      if port.device == event.value and port != self.selected_port:
        self._select_port(port)

  def on_input_changed(self):
    """Compare the radio with the edited frequencies."""
    self._refresh_comparison()

  def on_button_pressed(self, event: Button.Pressed):
    """Run the action belonging to a button."""
    actions = {
      "read": self.action_read,
      "program": self.action_program,
      "copy": self.copy_from_radio,
      "set_volume": self.send_volume,
      "set_filters": self.send_filters,
      "set_tail": self.send_tail,
    }
    actions[event.button.id]()

  # Display

  def _show_status(self, message, severity=""):
    """Show a message in the status line."""
    status = self._widget("#status", Static)
    status.set_classes(severity)
    status.update(message)

  def _show_news(self, message, severity=""):
    """Show a routine message, unless an alert is still waiting."""
    self._show_status(*(self._alert or (message, severity)))

  def _raise_alert(self, message, severity, reminder=None):
    """Show bad news, and keep showing it (as `reminder`) until acted on."""
    self._alert = (reminder or message, severity)
    self._show_status(message, severity)

  def _no_device_message(self):
    """Say why there is nothing to talk to."""
    if self._requested_device:
      return MISSING_PORT.format(self._requested_device)
    return NO_DEVICE

  def _append_log(self, line):
    """Add a line to the serial log."""
    self._widget("#log", RichLog).write(line)

  def _refresh_comparison(self):
    """Show what is on the radio, marking where the form differs."""
    panel = self._widget("#reading", Static)
    if self.on_radio is None:
      panel.update("Nothing read yet.")
      return
    try:
      wanted = self._read_form().validated()
    except RadioError:
      wanted = None
    panel.update(compare(self.on_radio, wanted, self.firmware))

  def _update_buttons(self):
    """Enable only the controls that can be used now."""
    unavailable = self.selected_port is None or self.busy
    for name in RADIO_BUTTONS:
      self._widget(f"#{name}", Button).disabled = unavailable
    self._widget("#copy", Button).disabled = self.on_radio is None
    # Keep the result of a running job attached to the dongle on screen.
    self._widget("#device", Select).disabled = self.busy

  # Form

  def _read_form(self):
    """Return the form's contents as unvalidated Settings."""
    return Settings(**{name: self._value(name) for name in FORM_FIELDS})

  def copy_from_radio(self):
    """Fill the form with the settings last read."""
    if self.on_radio is None:
      return
    tones_known = {self.on_radio.rx_tone, self.on_radio.tx_tone} <= set(TONES)
    if not tones_known or self.on_radio.squelch not in SQUELCH_LEVELS:
      self._show_status("The radio reports values this program does not know. "
                        "The form was not changed.", "warning")
      return
    for name in FORM_FIELDS:
      self._widget(f"#{name}").value = getattr(self.on_radio, name)

  # Actions

  def action_read(self):
    """Read the selected radio, as asked by the user."""
    if not self.busy:
      self._alert = None
      self._start_read()

  def action_program(self):
    """Program the selected radio with the form's settings."""
    if (self.current_job is JobKind.PROGRAM
        and self._job_port == self.selected_port):
      return  # already doing what was asked
    if self.busy or self.selected_port is None:
      self._raise_alert(NOT_READY, "warning")
      return
    self._alert = None
    try:
      wanted = self._read_form().validated()
    except RadioError as err:
      self._raise_alert(f"Not programmed: {err}", "error")
      return
    self._start_job(JobKind.PROGRAM,
                    partial(jobs.program_settings, wanted))

  async def action_quit(self):
    """Quit, letting any write to a radio finish first."""
    if self.current_job in (None, JobKind.READ):
      self.exit()
    else:
      self._quit_pending = True
      self._show_status("Finishing the current write, then quitting...",
                        "warning")

  def send_volume(self):
    """Send the chosen volume to the radio."""
    level = self._value("volume")
    if level not in VOLUME_LEVELS:
      self._show_status("Choose a volume level first.", "warning")
      return
    self._send_setting(lambda radio: radio.set_volume(level),
                       f"Volume set to {level}.")

  def send_filters(self):
    """Send all three filter choices to the radio."""
    enabled = [self._value(name) == "on"
               for name in ("emphasis", "highpass", "lowpass")]
    self._send_setting(lambda radio: radio.set_filters(*enabled),
                       "Filters set.")

  def send_tail(self):
    """Send the tail tone choice to the radio."""
    choice = self._value("tail")
    self._send_setting(lambda radio: radio.set_tail(choice == "on"),
                       f"Tail tone turned {choice}.")

  def _send_setting(self, change, confirmation):
    """Start a job for a setting that cannot be read back."""
    self._alert = None
    self._start_job(JobKind.SETTING,
                    partial(jobs.send_setting, change, confirmation))

  # Jobs: serial work, kept off the UI thread

  def _start_read(self):
    """Read the selected radio."""
    self._start_job(JobKind.READ, jobs.read_settings)

  def _start_job(self, kind, job):
    """Run `job` on the selected port, unless another job is running."""
    if self.busy or self.selected_port is None:
      return
    self.current_job = kind
    self._job_port = self.selected_port
    self._update_buttons()
    self._show_status(f"{kind.value} {self.selected_port.label}")
    self._run_job(self.selected_port, job)

  @work(thread=True)
  def _run_job(self, port, job):
    """Open the radio, run the job and report back to the UI thread."""
    trace = partial(self.call_from_thread, self._append_log)
    try:
      trace(f"--- {port.label}")
      with self._radio_factory(port.device, trace=trace) as radio:
        outcome = job(radio)
    except RadioError as err:
      self.call_from_thread(self._job_failed, port, str(err))
    else:
      self.call_from_thread(self._job_succeeded, port, outcome)

  def _job_failed(self, port, message):
    """Report an error from a job."""
    kind, self.current_job = self.current_job, None
    self._append_log(f"Error: {message}")
    if port == self.selected_port:
      # A failed write leaves the radio's state unknown.
      self.on_radio = None
      self._refresh_comparison()
    text = f"{message} {port.label}"
    if kind is not JobKind.READ:
      # Reported even if the dongle has since been unplugged or replaced.
      self._raise_alert(text, "error", reminder=f"Earlier: {text}")
    elif self.selected_port in (port, None):
      self._show_status(text, "error")
    self._job_finished(succeeded=False, message=text)

  def _job_succeeded(self, port, outcome):
    """Show the result of a job."""
    self.current_job = None
    for line in outcome.log_lines:
      self._append_log(line)
    succeeded = outcome.severity == "success"
    text = f"{outcome.message} {port.label}"
    if not succeeded:
      self._raise_alert(text, outcome.severity, reminder=f"Earlier: {text}")
    elif self.selected_port in (port, None):
      self._show_news(text, outcome.severity)
    # Settings from a dongle that is no longer selected are out of date.
    if port == self.selected_port and outcome.settings is not None:
      self._show_reading(outcome.settings, outcome.firmware)
    self._job_finished(succeeded, text)

  def _show_reading(self, settings, firmware):
    """Take in settings just read, filling the form if it is untouched."""
    self.on_radio = settings
    self.firmware = firmware
    if self._read_form() == BLANK_FORM:
      self.copy_from_radio()
    self._refresh_comparison()

  def _job_finished(self, succeeded, message):
    """Free the controls, then quit if asked to, or start a waiting read."""
    if self._quit_pending:
      self._quit_pending = False
      if succeeded:
        self.exit(message=message)
        return
      # Stay open so that the problem can be seen.
      self._show_status(f"{message} Press F10 again to quit.", "error")
    self._update_buttons()
    self._read_if_needed()


def main(argv=None):
  """Parse the command line and run the app."""
  parser = argparse.ArgumentParser(
    prog="sa818-tui",
    description="Read and program SA818S radio dongles.")
  parser.add_argument(
    "--port", help="serial port to use [default: detect CH340 adapters]")
  args = parser.parse_args(argv)
  SA818App(port=args.port).run()
