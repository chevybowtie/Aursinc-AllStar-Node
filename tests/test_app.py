"""Tests for the user interface, run without a terminal."""

import ast
import inspect
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from fakes import (ORIGINAL, ORIGINAL_FIELDS, OTHER_PORT, PORT, FakeModule,
                   radio_factory)
from textual.app import App
from textual.screen import ModalScreen
from textual.widgets import Collapsible

from sa818tui.app import BLANK_FORM, SA818App, main
from sa818tui.jobs import JobKind
from sa818tui.ports import Port, ScanError


class AppTestCase(unittest.IsolatedAsyncioTestCase):
  """An app connected to a fake module and a changeable list of ports."""

  async def asyncSetUp(self):
    self.module = FakeModule()
    self.ports = [PORT]
    self.app = SA818App(finder=lambda _: list(self.ports),
                        radio_factory=radio_factory(self.module),
                        poll_interval=0.05)

  def run_app(self, size=(80, 24)):
    """Start the app; use as `async with`, which yields the pilot."""
    return self.app.run_test(size=size)

  async def settle(self, pilot):
    """Wait until polling, jobs and their messages have finished."""
    for _ in range(6):
      await pilot.pause(0.05)
      await self.app.workers.wait_for_complete()

  def status(self):
    return str(self.app.query_one("#status").render())

  def value(self, name):
    return self.app.query_one(f"#{name}").value

  def set_value(self, name, value):
    self.app.query_one(f"#{name}").value = value

  def disabled(self, name):
    return self.app.query_one(f"#{name}").disabled

  async def hold(self, pilot, command):
    """Wait until a job is stopped just before sending `command`."""
    for _ in range(100):
      if self.module.held.is_set():
        return
      await pilot.pause(0.02)
    self.fail(f"{command} was never reached")

  async def start_held(self, pilot, command, action):
    """Run `action`, stopping its job just before it sends `command`."""
    self.module.hold_at = command
    action()
    await self.hold(pilot, command)

  async def resume(self, pilot):
    """Let a held job carry on."""
    self.module.hold_at = None
    self.module.release.set()
    await self.settle(pilot)


class StartupTest(AppTestCase):
  """What happens before the user does anything."""

  async def test_reads_without_writing(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.assertEqual(self.app.on_radio, ORIGINAL)
      self.assertEqual(self.value("tx_freq"), "441.6250")
      self.assertIn("Settings read", self.status())
    self.assertFalse(self.module.commands_setting_something())

  async def test_no_device(self):
    self.ports.clear()
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await pilot.press("f2")
      await pilot.press("f5")
      self.app.copy_from_radio()
      for name in ("read", "program", "copy", "set_volume"):
        self.assertTrue(self.disabled(name), name)
    self.assertEqual(self.module.sent, [])

  async def test_choices_made_before_the_first_read_are_kept(self):
    self.ports.clear()
    async with self.run_app() as pilot:
      self.set_value("rx_tone", "0012")
      await pilot.pause()
      self.ports.append(PORT)
      await self.settle(pilot)
      self.assertEqual(self.value("rx_tone"), "0012")
      self.assertEqual(self.value("tx_freq"), "")

  async def test_unknown_values_leave_a_warning(self):
    self.module.fields = "1,441.6250,441.6250,0099,1,0000"
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.assertIn("does not know", self.status())
      self.assertEqual(self.app._read_form(), BLANK_FORM)


class ProgrammingTest(AppTestCase):
  """Writing the form to a radio."""

  async def test_f2_programs_and_verifies(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.set_value("tx_freq", "446")
      self.set_value("rx_tone", "0012")
      self.set_value("wide", False)
      await pilot.press("f2")
      await self.settle(pilot)
      self.assertEqual(self.module.fields,
                       "0,446.0000,441.6250,0000,1,0012")
      self.assertIn("verified", self.status())

  async def test_button_programs(self):
    async with self.run_app(size=(100, 50)) as pilot:
      await self.settle(pilot)
      self.set_value("squelch", 4)
      await pilot.click("#program")
      await self.settle(pilot)
    self.assertEqual(self.module.fields, "1,441.6250,441.6250,0000,4,0000")

  async def test_invalid_form_is_not_sent(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.set_value("tx_freq", "12")
      await pilot.press("f2")
      await self.settle(pilot)
      self.assertIn("Not programmed", self.status())
    self.assertFalse(self.module.commands_setting_something())

  async def test_mismatch_is_reported(self):
    self.module.ignore_writes = True
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.set_value("tx_freq", "446.0000")
      await pilot.press("f2")
      await self.settle(pilot)
      self.assertIn("differs", self.status())

  async def test_copy_from_radio_restores_the_form(self):
    async with self.run_app(size=(100, 50)) as pilot:
      await self.settle(pilot)
      self.set_value("tx_freq", "446.0000")
      self.set_value("squelch", 7)
      await pilot.click("#copy")
      await self.settle(pilot)
      self.assertEqual(self.app._read_form(), ORIGINAL)

  async def test_silent_radio_clears_the_reading(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.module.silent = True
      await pilot.press("f5")
      await self.settle(pilot)
      self.assertIsNone(self.app.on_radio)
      self.assertFalse(self.app.busy)
      self.assertIn("not responding", self.status())


class DeviceTest(AppTestCase):
  """Plugging, unplugging and choosing dongles."""

  async def test_settings_carry_over_to_the_next_dongle(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.set_value("tx_freq", "446.0000")
      await pilot.press("f2")
      await self.settle(pilot)

      self.ports.clear()
      await self.settle(pilot)
      self.assertIsNone(self.app.on_radio)
      self.assertTrue(self.disabled("program"))
      self.assertIn("No dongle", self.status())

      self.module.fields = ORIGINAL_FIELDS
      self.ports.append(Port(PORT.device, PORT.usb_port, inode=99))
      await self.settle(pilot)
      self.assertEqual(self.app.on_radio, ORIGINAL)
      self.assertEqual(self.value("tx_freq"), "446.0000")
      await pilot.press("f2")
      await self.settle(pilot)
    self.assertEqual(self.module.fields, "1,446.0000,441.6250,0000,1,0000")

  async def test_choosing_another_dongle_reads_it(self):
    self.ports.append(OTHER_PORT)
    async with self.run_app() as pilot:
      await self.settle(pilot)
      reads = self.module.sent.count("AT+DMOREADGROUP")
      self.set_value("device", OTHER_PORT.device)
      await self.settle(pilot)
      self.assertEqual(self.app.selected_port, OTHER_PORT)
      self.assertEqual(self.module.sent.count("AT+DMOREADGROUP"), reads + 1)

  async def test_adding_a_dongle_keeps_the_selection(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.ports.insert(0, OTHER_PORT)
      await self.settle(pilot)
      self.assertEqual(self.app.selected_port, PORT)
      self.assertEqual(self.value("device"), PORT.device)

  async def test_failure_is_shown_after_the_dongle_is_unplugged(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.app.current_job = JobKind.READ
      self.ports.clear()
      self.app.poll_ports()
      self.app._job_failed(PORT, "Serial error.")
      await pilot.pause()
      self.assertIn("Serial error.", self.status())

  async def test_result_for_a_replaced_dongle_is_ignored(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.app.current_job = JobKind.READ
      self.ports[:] = [OTHER_PORT]
      self.app.poll_ports()
      self.assertIsNone(self.app.on_radio)
      self.app._job_failed(PORT, "Old error.")
      await self.settle(pilot)
      self.assertNotIn("Old error.", self.status())
      self.assertEqual(self.app.on_radio, ORIGINAL)  # the new one was read

  async def test_controls_are_locked_while_busy(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.app.current_job = JobKind.READ
      self.app._update_buttons()
      sent = len(self.module.sent)
      await pilot.press("f5")
      for name in ("read", "program", "device"):
        self.assertTrue(self.disabled(name), name)
      self.assertEqual(len(self.module.sent), sent)


class AudioTest(AppTestCase):
  """The write-only settings."""

  async def send(self, pilot, action):
    action()
    await self.settle(pilot)

  async def test_nothing_is_sent_without_a_volume(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await self.send(pilot, self.app.send_volume)
      self.assertIn("Choose a volume", self.status())
    self.assertFalse(self.module.commands_setting_something())

  async def test_volume(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.set_value("volume", 5)
      await self.send(pilot, self.app.send_volume)
      self.assertIn("Volume set to 5.", self.status())
      self.assertEqual(self.app.on_radio, ORIGINAL)
    self.assertEqual(self.module.commands_setting_something(),
                     ["AT+DMOSETVOLUME=5"])

  async def test_filters_and_tail_follow_the_lists(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await self.send(pilot, self.app.send_filters)
      await self.send(pilot, self.app.send_tail)
      self.set_value("highpass", "off")
      self.set_value("tail", "on")
      await self.send(pilot, self.app.send_filters)
      await self.send(pilot, self.app.send_tail)
      self.assertIn("Tail tone turned on.", self.status())
    self.assertEqual(self.module.commands_setting_something(), [
      "AT+SETFILTER=0,0,0", "AT+SETTAIL=0",
      "AT+SETFILTER=0,1,0", "AT+SETTAIL=1"])


class QuitTest(AppTestCase):
  """Leaving the program."""

  async def test_f10_quits_while_typing(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.app.query_one("#tx_freq").focus()
      await pilot.press("f10")
      await pilot.pause()
      self.assertEqual(self.app.return_code, 0)

  async def test_f10_quits_from_a_popup(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await self.app.push_screen(ModalScreen())
      await pilot.press("f10")
      await pilot.pause()
      self.assertEqual(self.app.return_code, 0)

  async def test_ctrl_q_does_not_quit(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await pilot.press("ctrl+q")
      await pilot.pause()
      self.assertIsNone(self.app.return_code)


class AllStarTest(AppTestCase):
  """The suggested AllStarLink settings."""

  def config(self):
    return str(self.app.query_one("#allstar").render())

  async def test_section_is_open_and_below_the_serial_log(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      sections = list(self.app.query(Collapsible))
      self.assertEqual(
        [(section.title, section.collapsed) for section in sections[-2:]],
        [("Serial log", True), ("AllStarLink settings", False)])

  async def test_follows_the_selected_dongle(self):
    self.ports.append(OTHER_PORT)
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.assertIn("devstr = 3-1:1.0", self.config())
      self.set_value("device", OTHER_PORT.device)
      await self.settle(pilot)
      self.assertIn("devstr = 3-2:1.0", self.config())

  async def test_stays_after_the_dongle_is_unplugged(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.ports.clear()
      await self.settle(pilot)
      self.assertIn("devstr = 3-1:1.0", self.config())

  async def test_before_any_dongle_is_seen(self):
    self.ports.clear()
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.assertIn("USB port not known", self.config())


class EarlyProgramTest(AppTestCase):
  """F2 pressed before the app can act on it."""

  async def test_during_the_automatic_read(self):
    self.ports.clear()
    async with self.run_app() as pilot:
      self.set_value("tx_freq", "446")
      self.set_value("rx_freq", "446")
      self.module.hold_at = "AT+DMOREADGROUP"
      self.ports.append(PORT)
      await self.hold(pilot, "AT+DMOREADGROUP")
      await pilot.press("f2")
      self.assertIn("Not programmed", self.status())
      await self.resume(pilot)
      self.assertIn("Not programmed", self.status())
      self.assertFalse(self.module.commands_setting_something())
      await pilot.press("f2")
      await self.settle(pilot)
      self.assertIn("verified", self.status())

  async def test_before_the_dongle_is_noticed(self):
    self.ports.clear()
    async with self.run_app() as pilot:
      await pilot.press("f2")
      self.ports.append(PORT)
      await self.settle(pilot)
      self.assertIn("Not programmed", self.status())

  async def test_during_an_audio_change(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await self.start_held(pilot, "AT+SETTAIL", self.app.send_tail)
      await pilot.press("f2")
      await self.resume(pilot)
      self.assertIn("Not programmed", self.status())

  async def test_second_press_while_programming_is_harmless(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await self.start_held(pilot, "AT+DMOSETGROUP", self.app.action_program)
      await pilot.press("f2")
      await self.resume(pilot)
      self.assertIn("verified", self.status())

  async def test_f5_does_not_dismiss_the_warning_while_busy(self):
    self.ports.clear()
    async with self.run_app() as pilot:
      self.module.hold_at = "AT+DMOREADGROUP"
      self.ports.append(PORT)
      await self.hold(pilot, "AT+DMOREADGROUP")
      await pilot.press("f2", "f5")
      await self.resume(pilot)
      self.assertIn("Not programmed", self.status())
      await pilot.press("f5")
      await self.settle(pilot)
      self.assertIn("Settings read", self.status())


class LostResultTest(AppTestCase):
  """Bad news about a write stays on screen."""

  async def fail_a_write(self, pilot):
    """Program a radio that ignores the new settings."""
    self.module.ignore_writes = True
    self.set_value("tx_freq", "446")
    await self.start_held(pilot, "AT+DMOSETGROUP", self.app.action_program)

  async def test_mismatch_after_unplugging(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await self.fail_a_write(pilot)
      self.ports.clear()
      await pilot.pause(0.2)
      await self.resume(pilot)
      self.assertIn("differs", self.status())

  async def test_error_noticed_before_the_unplugging(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.module.status = "1"
      await pilot.press("f2")
      await self.settle(pilot)
      self.ports.clear()
      await self.settle(pilot)
      self.assertIn("rejected", self.status())

  async def test_mismatch_survives_the_next_dongle_being_read(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await self.fail_a_write(pilot)
      self.ports[:] = [OTHER_PORT]
      await pilot.pause(0.2)
      await self.resume(pilot)
      self.assertEqual(self.app.on_radio, ORIGINAL)  # the new one was read
      self.assertIn("Earlier:", self.status())
      self.assertIn("differs", self.status())

  async def test_next_action_dismisses_it(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.module.status = "1"
      await pilot.press("f2")
      await self.settle(pilot)
      await pilot.press("f5")
      await self.settle(pilot)
      self.assertIn("Settings read", self.status())

  async def test_success_is_shown_after_unplugging(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await self.start_held(pilot, "AT+DMOSETGROUP", self.app.action_program)
      self.ports.clear()
      await pilot.pause(0.2)
      await self.resume(pilot)
      self.assertIn("verified", self.status())


class QuitDuringWriteTest(AppTestCase):
  """F10 must not cut off a write."""

  async def test_waits_for_programming_to_finish(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.set_value("tx_freq", "446")
      await self.start_held(pilot, "AT+DMOSETGROUP", self.app.action_program)
      await pilot.press("f10")
      self.assertIsNone(self.app.return_code)
      self.assertIn("then quitting", self.status())
      self.module.hold_at = None
      self.module.release.set()
      await pilot.pause(0.5)
      self.assertEqual(self.app.return_code, 0)
    self.assertEqual(self.module.sent[-1], "AT+DMOREADGROUP")  # verified

  async def test_stays_open_if_the_write_fails(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.module.status = "1"
      await self.start_held(pilot, "AT+DMOSETGROUP", self.app.action_program)
      await pilot.press("f10")
      await self.resume(pilot)
      self.assertIsNone(self.app.return_code)
      self.assertIn("F10 again", self.status())
      await pilot.press("f10")
      await pilot.pause()
      self.assertEqual(self.app.return_code, 0)

  async def test_a_read_does_not_delay_quitting(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await self.start_held(pilot, "AT+DMOREADGROUP", self.app.action_read)
      await pilot.press("f10")
      await pilot.pause()
      self.assertEqual(self.app.return_code, 0)
      self.module.release.set()


class PortProblemTest(AppTestCase):
  """Trouble finding the serial port."""

  async def test_failed_scan_keeps_the_dongle(self):
    scans = []

    def find(_device):
      scans.append(1)
      if len(scans) > 1:
        raise ScanError("vanished")
      return [PORT]

    self.app = SA818App(finder=find, radio_factory=radio_factory(self.module),
                        poll_interval=0.05)
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.assertGreater(len(scans), 1)
      self.assertEqual(self.app.selected_port, PORT)

  async def test_missing_named_port_is_named(self):
    self.app = SA818App(port="/dev/ttyTypo", finder=lambda _: [])
    async with self.run_app() as pilot:
      await pilot.pause()
      self.assertIn("/dev/ttyTypo was not found", self.status())

  async def test_named_port_that_disappears_is_named(self):
    self.app = SA818App(
      port=PORT.device, finder=lambda _: list(self.ports),
      radio_factory=radio_factory(self.module), poll_interval=0.05)
    async with self.run_app() as pilot:
      await self.settle(pilot)
      self.ports.clear()
      await self.settle(pilot)
      self.assertIn(f"{PORT.device} was not found", self.status())


class RobustnessTest(AppTestCase):
  """Guards against crashes found in review."""

  async def test_job_finishes_while_a_popup_is_open(self):
    async with self.run_app() as pilot:
      await self.settle(pilot)
      await self.app.push_screen(ModalScreen())
      self.app.action_read()
      self.ports.append(OTHER_PORT)
      await self.settle(pilot)
      self.assertFalse(self.app.busy)
      self.assertEqual(self.app.on_radio, ORIGINAL)

  def test_no_attribute_replaces_one_of_textuals(self):
    source = textwrap.dedent(inspect.getsource(SA818App.__init__))
    assigned = {node.attr for node in ast.walk(ast.parse(source))
                if isinstance(node, ast.Attribute)
                and isinstance(node.ctx, ast.Store)}
    self.assertIn("selected_port", assigned)
    self.assertEqual(assigned & set(dir(App())), set())

  def test_no_method_replaces_one_of_textuals(self):
    overridable = {"compose", "action_quit", "BINDINGS", "CSS", "TITLE"}
    # Textual adds some names to every subclass itself.
    automatic = set(vars(type("Empty", (App,), {})))
    clashes = {name for name in vars(SA818App)
               if hasattr(App, name) and not name.startswith("__")}
    self.assertEqual(clashes - overridable - automatic, set())


class CommandLineTest(unittest.TestCase):
  """Arguments given to the program."""

  def test_port_is_passed_on(self):
    for argv, port in (([], None), (["--port", "/dev/x"], "/dev/x")):
      with self.subTest(argv=argv), mock.patch("sa818tui.app.SA818App") as app:
        main(argv)
        app.assert_called_once_with(port=port)
        app.return_value.run.assert_called_once_with()

  def test_runs_as_a_module(self):
    result = subprocess.run(
      [sys.executable, "-m", "sa818tui", "--help"], capture_output=True,
      text=True, check=True, cwd=Path(__file__).parent.parent)
    self.assertIn("--port", result.stdout)


if __name__ == "__main__":
  unittest.main()
