"""Runs when CircuitPython starts in safe mode (instead of code.py), for every reason except USER.

A short power dip while the clock starts (a wobbly USB plug) can crash the chip (HARD_FAULT) and leave
the clock dark in safe mode until it is unplugged. Measured 2026-12-16: 5 of 27 dips at 0.1-2 s.
For such passing faults restart normally instead. Problems that a restart can't fix (no file system,
USB set-up errors) or a restart asked for by the program stay in safe mode, so they can be repaired.

Hold the BOTTOM button while plugging in to stay in safe mode (for repairs).
"""
import digitalio
import microcontroller
import supervisor
import time

from fdvl_config import BTN_BOTTOM_PIN

R = supervisor.SafeModeReason
RESTART_ON = (R.HARD_FAULT, R.BROWNOUT, R.WATCHDOG, R.INTERRUPT_ERROR, R.NLR_JUMP_FAIL,
              R.GC_ALLOC_OUTSIDE_VM, R.SDK_FATAL_ERROR, R.STACK_OVERFLOW, R.NO_HEAP)

reason = supervisor.runtime.safe_mode_reason
button = digitalio.DigitalInOut(BTN_BOTTOM_PIN)
button.switch_to_input(pull=digitalio.Pull.UP)
held = not button.value  # pulled low = pressed
print("safe mode:", reason, "(BOTTOM held: stay)" if held else "")

if reason in RESTART_ON and not held:
    time.sleep(1)  # a short pause, so a fault that repeats can't restart the chip flat out
    microcontroller.reset()
