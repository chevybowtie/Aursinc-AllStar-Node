"""Turn settings into text for the user."""

from .protocol import TONES


def describe(settings):
  """Return (name, value) pairs, in the same order as the form."""
  return (
    ("RX freq", f"{settings.rx_freq} MHz"),
    ("TX freq", f"{settings.tx_freq} MHz"),
    ("RX tone", TONES.get(settings.rx_tone, settings.rx_tone)),
    ("TX tone", TONES.get(settings.tx_tone, settings.tx_tone)),
    ("Bandwidth", "25 kHz wide" if settings.wide else "12.5 kHz narrow"),
    ("Squelch", str(settings.squelch)),
  )


def summarize(settings):
  """Describe settings on a single line."""
  return ", ".join(f"{name} {value}" for name, value in describe(settings))


def compare(on_radio, wanted, firmware=""):
  """List the radio's settings, marking those that differ from `wanted`.

  `wanted` is None when the form does not hold valid settings.
  """
  actual_rows = describe(on_radio)
  wanted_rows = describe(wanted) if wanted else actual_rows
  lines = [
    f"{' ' if actual == target else '*'} {actual[0]:<10}{actual[1]}"
    for actual, target in zip(actual_rows, wanted_rows)
  ]
  if wanted is None:
    verdict = "Form is incomplete or invalid."
  elif actual_rows == wanted_rows:
    verdict = "Matches the form."
  else:
    verdict = "* differs from the form"
  lines += ["", verdict]
  if firmware:
    lines.append(f"Firmware {firmware}")
  return "\n".join(lines)
