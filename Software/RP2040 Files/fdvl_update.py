# fdvl_update.py
"""
Firmware updates from the setup page, over the USB data port (no USB drive needed).

The page sends a new copy of the firmware into the folder that is not in use (fw_a/ or fw_b/),
one file at a time in small chunks:
    {"command": "update_begin", "version": "2026.12.20", "files": [{"name": "fdvl_main.py", "size": 15530, "crc": 123}, ...]}
    {"command": "update_write", "name": "fdvl_main.py", "offset": 0, "data": "<base64>", "crc": <CRC-32 of the chunk>}
    ...
    {"command": "update_finish"}   -> every file read back and checked, manifest.json written last,
                                      the clock restarts into the new copy as a "trial"
    {"command": "update_abort"}    -> the unfinished copy is deleted
    {"command": "update_status"}   -> which copy runs, its version, the last failed update
    {"command": "update_reset"}    -> developers: run the top-level files again (restarts)
The copy that runs now is never touched, so a cut cable or a power cut during an update changes
nothing. code.py gives the new copy MAX_TRIES starts; once it has run CONFIRM_S seconds it
confirms itself here and becomes the active copy. Otherwise code.py goes back to the old one.
"""
import os
import time
import json
from binascii import crc32, a2b_base64

SLOTS = ("fw_a", "fw_b")
CONFIRM_S = 60        # a new copy that runs this long without a restart is kept
STATE_AFTER_S = 15    # store writes wait until the start-up is over (power dips, see fdvl_events)
MAX_FILES = 40
MAX_TOTAL = 400000    # bytes; the firmware is about 110 kB
FREE_MARGIN = 32768   # left free on the drive after an update
NAME_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789_."


def _valid_name(name):
    return (isinstance(name, str) and 0 < len(name) <= 40 and name[0] != "." and ".." not in name
            and all(c in NAME_CHARS for c in name) and name != "manifest.json"
            and (name.endswith(".py") or name.endswith(".mpy")))


def _crc_of_file(path):
    crc = 0
    with open(path, "rb") as f:
        while True:
            block = f.read(2048)
            if not block:
                return crc & 0xFFFFFFFF
            crc = crc32(block, crc)


def _clear_folder(folder):
    try:
        names = os.listdir(folder)
    except OSError:
        os.mkdir(folder)
        return
    # the manifest first: from then on the folder no longer counts as a complete copy
    if "manifest.json" in names:
        os.remove(folder + "/manifest.json")
    for name in names:
        if name != "manifest.json":
            os.remove(folder + "/" + name)


class Updater:
    def __init__(self, store, slot, version, events=None):
        self.store = store
        self.slot = slot          # the copy that runs: "" (top level), "fw_a" or "fw_b"
        self.version = version
        self.events = events
        self.started = time.monotonic()
        self.job = None           # the update being received
        self.restart_requested = False
        self.checked = False      # start-up state checked (confirm / failed update noted)

    # ------------------------------------------------------------ state
    def state(self):
        st = None if self.store is None else self.store.update
        return dict(st) if st else {}

    def _save(self, st):
        self.store.set_update(st)

    def is_trial(self):
        return bool(self.slot) and self.state().get("trial") == self.slot

    def info(self):
        st = self.state()
        return {"slot": self.slot or "top", "version": self.version, "trial": self.is_trial(),
                "failed": st.get("failed"), "receiving": None if self.job is None else self.job["version"]}

    def update(self):
        """Called every loop pass: confirms a new copy, notes an update that did not start."""
        if self.store is None:
            return
        up = time.monotonic() - self.started
        if not self.checked and up >= STATE_AFTER_S:
            self.checked = True
            st = self.state()
            trial = st.get("trial")
            if trial and trial != self.slot:
                # code.py tried the new copy, but it did not load: give up on it now
                st["failed"] = st.get("trial_version") or trial
                st["trial"] = None
                st["tries"] = 0
                self._save(st)
            if st.get("failed") and not st.get("failed_noted"):
                st["failed_noted"] = True
                self._save(st)
                self._event("update_failed", version=st["failed"], running=self.version)
        if up >= CONFIRM_S and self.is_trial():
            st = self.state()
            old = st.get("active") or ""
            st.update(active=self.slot, trial=None, tries=0, failed=None, failed_noted=None)
            self._save(st)
            print("Update confirmed:", self.version, "in", self.slot)
            self._event("update", version=self.version, slot=self.slot, old=old or "top")

    def _event(self, kind, **data):
        if self.events is not None:
            try:
                self.events.add(kind, **data)
            except Exception as e:
                print("event not logged:", e)

    # ------------------------------------------------------------ receiving a copy
    def target(self):
        """The folder for a new copy: not the one that runs, not the one to fall back to."""
        active = self.state().get("active") or ""
        for s in SLOTS:
            if s != self.slot and s != active:
                return s
        return None

    def begin(self, data):
        if self.store is None:
            raise OSError("no power-safe store")
        if self.is_trial():
            raise ValueError("the last update is still being tried, wait a minute")
        version = data.get("version")
        files = data.get("files")
        if not isinstance(version, str) or not 0 < len(version) <= 40:
            raise ValueError("bad version")
        if not isinstance(files, list) or not 0 < len(files) <= MAX_FILES:
            raise ValueError("bad file list")
        plan = {}
        total = 0
        for f in files:
            if not isinstance(f, dict) or not _valid_name(f.get("name")):
                raise ValueError("bad file entry {}".format(f))
            size, crc = f.get("size"), f.get("crc")
            if (isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= MAX_TOTAL
                    or isinstance(crc, bool) or not isinstance(crc, int)):
                raise ValueError("bad size or crc for {}".format(f["name"]))
            if f["name"] in plan:
                raise ValueError("{} listed twice".format(f["name"]))
            plan[f["name"]] = {"size": size, "crc": crc & 0xFFFFFFFF, "written": 0, "sum": 0}
            total += size
        if "fdvl_main.py" not in plan and "fdvl_main.mpy" not in plan:
            raise ValueError("fdvl_main is missing")
        if total > MAX_TOTAL:
            raise ValueError("firmware too large")
        # An update cut off in the middle (2026-12-19: another tool took the port) left its file open;
        # deleting the folder under an open file made every later write fail with EIO until a restart.
        try:
            self._close_file()
        except OSError:
            pass
        self.job = None
        folder = self.target()
        st = self.state()
        if st.get("trial") == folder:  # an earlier update that never started
            st.update(trial=None, tries=0)
            self._save(st)
        try:
            _clear_folder("/" + folder)
        except OSError as e:
            if e.args and e.args[0] == 30:
                raise OSError("the clock's drive is open on the computer (Bottom button held at start-up): "
                              "restart the clock without the button to update")
            raise
        try:
            v = os.statvfs("/")
            free = v[1] * v[4]  # fragment size x free blocks
        except (AttributeError, OSError):
            free = None
        if free is not None and free < total + FREE_MARGIN:
            raise OSError("not enough space on the clock ({} kB free, {} kB needed)".format(
                free // 1024, (total + FREE_MARGIN) // 1024))
        for name in plan:
            open("/" + folder + "/" + name, "wb").close()
        self.job = {"version": version, "folder": folder, "files": plan}
        return {"folder": folder, "free": free}

    def write(self, data):
        job = self.job
        if job is None:
            raise ValueError("no update started")
        name = data.get("name")
        f = job["files"].get(name)
        if f is None:
            raise ValueError("{} is not in this update".format(name))
        if data.get("offset") != f["written"]:
            return {"name": name, "written": f["written"], "resend": True}
        chunk = a2b_base64(data.get("data") or "")
        if data.get("crc") is not None and crc32(chunk) & 0xFFFFFFFF != data.get("crc"):
            return {"name": name, "written": f["written"], "resend": True}
        if f["written"] + len(chunk) > f["size"]:
            raise ValueError("{} is longer than announced".format(name))
        # The file stays open between chunks: closing it after every chunk rewrote the file system's
        # tables each time (about 0.5 s per chunk on the clock).
        if job.get("open_name") != name:
            self._close_file()
            job["out"] = open("/" + job["folder"] + "/" + name, "ab")
            job["open_name"] = name
        job["out"].write(chunk)
        f["written"] += len(chunk)
        f["sum"] = crc32(chunk, f["sum"])
        if f["written"] == f["size"]:
            self._close_file()
        return {"name": name, "written": f["written"]}

    def _close_file(self):
        job = self.job
        if job is not None and job.get("out") is not None:
            job["out"].close()
            job["out"] = None
            job["open_name"] = None

    def finish(self, data):
        job = self.job
        if job is None:
            raise ValueError("no update started")
        self._close_file()
        folder = "/" + job["folder"]
        for name, f in job["files"].items():
            if f["written"] != f["size"]:
                raise ValueError("{} incomplete ({} of {} bytes)".format(name, f["written"], f["size"]))
            if _crc_of_file(folder + "/" + name) != f["crc"]:  # read back from the flash
                self.abort()
                raise OSError("{} damaged when written, update deleted: try again".format(name))
        manifest = {"version": job["version"],
                    "files": {n: {"size": f["size"], "crc": f["crc"]} for n, f in job["files"].items()}}
        with open(folder + "/manifest.tmp", "w") as out:
            out.write(json.dumps(manifest))
        os.rename(folder + "/manifest.tmp", folder + "/manifest.json")
        try:
            os.sync()
        except AttributeError:
            pass
        st = self.state()
        st.update(trial=job["folder"], tries=0, trial_version=job["version"], failed=None, failed_noted=None)
        if "active" not in st:
            st["active"] = self.slot
        self._save(st)
        self.job = None
        self.restart_requested = True
        return {"folder": job["folder"], "version": manifest["version"], "restart": True}

    def abort(self, data=None):
        try:
            self._close_file()
        except OSError:
            pass
        job, self.job = self.job, None
        if job is not None:
            try:
                _clear_folder("/" + job["folder"])
            except OSError as e:
                print("could not delete the unfinished update:", e)
        return {"aborted": job is not None}

    def reset(self, data=None):
        """Developers: run the top-level files from the next start on (after copying new files)."""
        self._save({"active": "", "trial": None, "tries": 0})
        self.restart_requested = True
        return {"restart": True}

    def add_commands(self, settings_manager):
        for name, fn in (("update_begin", self.begin), ("update_write", self.write),
                         ("update_finish", self.finish), ("update_abort", self.abort),
                         ("update_status", lambda d: self.info()), ("update_reset", self.reset)):
            settings_manager.add_command(name, fn)
