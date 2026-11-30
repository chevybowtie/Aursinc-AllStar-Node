"""Suggest AllStarLink (ASL3) settings for a dongle.

The names and meanings follow the sample configuration and the SimpleUSB driver
in https://github.com/AllStarLink/app_rpt.
"""

NODE = "1999"  # the placeholder used in AllStarLink's sample files

TEMPLATE = """\
; Suggested starting values. Replace {node} with your node number.
; Receive, tone filtering and transmit keying were tested on one dongle.
; Set the audio levels with simpleusb-tune-menu, using an antenna or
; dummy load.

; simpleusb.conf
[{node}](node-main)
{devstr}
hdwtype = 0               ; standard C-Media wiring (tested)
eeprom = 0
carrierfrom = usbinvert   ; receive signal is active low (tested)
ctcssfrom = no            ; the radio checks any RX tone itself (tested)
invertptt = no            ; ground to transmit (tested)
rxboost = no              ; set levels with simpleusb-tune-menu
deemphasis = no           ; assumes the radio's emphasis filter is on
preemphasis = no          ; same assumption
plfilter = yes            ; removes the tone from received audio

; rpt.conf
[{node}](node-main)
rxchannel = SimpleUSB/{node}
duplex = 1                ; simplex node"""


def device_string(usb_port):
  """Return AllStarLink's name for the sound device on a USB port.

  It is the sysfs name of the first USB interface, such as "3-1:1.0". The
  dongle uses the same USB port in its PROGRAM and USE orientations.
  """
  return f"{usb_port}:1.0"


def suggested_config(usb_port=""):
  """Return configuration text for the dongle on `usb_port`, if known."""
  if usb_port:
    devstr = (f"devstr = {device_string(usb_port):<17} "
              f"; the dongle on USB port {usb_port}")
  else:
    devstr = "devstr =                  ; USB port not known yet"
  return TEMPLATE.format(node=NODE, devstr=devstr)
