"""
The loader: picks which copy of the firmware runs, then starts it (fdvl_main.run).

  - the files on the drive's top level: the copy that was flashed (or copied by a developer).
    It is never changed by an update, so it is always there to fall back to.
  - fw_a/ or fw_b/: a copy written by an update from the setup page (fdvl_update). A copy
    counts only once its manifest.json exists, and the update writes that last.

Which copy is active lives in the power-safe store (record "U"):
    {"active": "fw_a" | "" (top level), "trial": "fw_b" | None, "tries": n, ...}
A new copy is first a "trial": it gets MAX_TRIES starts to run for a minute (it then confirms
itself and becomes "active"). A copy that keeps crashing, freezing or failing to load is
dropped, and the clock goes back to the copy that ran before.

Keep this file small and unchanged: an update cannot replace it (nor boot.py, safemode.py,
settings.toml, or the top-level fdvl_store.py and fdvl_config.py that boot.py and this file use).
"""
import sys
import microcontroller

SLOTS = ("fw_a", "fw_b")
MAX_TRIES = 3


def complete(slot):
    """The copy in this folder was written completely (its manifest is the last file written)."""
    if slot not in SLOTS:
        return False
    try:
        import json
        with open("/" + slot + "/manifest.json") as f:
            return "version" in json.load(f)
    except Exception:
        return False


def pick():
    try:
        from fdvl_store import Store
        store = Store(microcontroller.nvm)
        if not store.update:
            return ""
        st = dict(store.update)
        active = st.get("active") or ""
        if not complete(active):
            active = ""
        trial = st.get("trial")
        if not trial:
            return active
        if complete(trial) and st.get("tries", 0) < MAX_TRIES:
            st["tries"] = st.get("tries", 0) + 1
            store.set_update(st)
            return trial
        print("Update", trial, "did not start, back to", active or "the top level")
        st["failed"] = st.get("trial_version") or trial
        st["trial"] = None
        st["tries"] = 0
        store.set_update(st)
        return active
    except Exception as e:
        print("Update state unreadable:", e)
        return ""


def forget_modules():
    """So the chosen copy imports its own modules, not the top-level ones loaded above."""
    for name in list(sys.modules):
        if name.startswith("fdvl_") or name == "neopixel":
            del sys.modules[name]


slot = pick()
forget_modules()
if slot:
    sys.path.insert(0, "/" + slot)
    try:
        import fdvl_main
    except Exception as e:  # a damaged copy: run the top level now; a trial is dropped after MAX_TRIES
        print("Firmware in", slot, "does not load:", e)
        sys.path.remove("/" + slot)
        forget_modules()
        slot = ""
if not slot:
    import fdvl_main

objects = fdvl_main.objects  # the main objects, for the emulator and tests
fdvl_main.run(slot)
