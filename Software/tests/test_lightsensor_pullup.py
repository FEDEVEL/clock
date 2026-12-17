"""Light sensor pull-up: 10k or 100k fitted, detected from the RP2040's internal pull-up."""
import importlib.util, json, os, sys, types

import pytest

HERE = os.path.dirname(__file__)


def lightsensor():
    sys.modules.setdefault("analogio", types.SimpleNamespace(AnalogIn=None))
    spec = importlib.util.spec_from_file_location(
        "fdvl_lightsensor_t", os.path.join(HERE, "..", "RP2040 Files", "fdvl_lightsensor.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def reading(pullup_k, ldr_k):
    return int(65535 * ldr_k / (ldr_k + pullup_k))


@pytest.mark.parametrize("internal_k", [25, 29, 50, 80])   # RP2040 pull-up varies between chips
@pytest.mark.parametrize("ldr_k", [2, 20, 110, 500, 2000])  # sunlight ... dark room
@pytest.mark.parametrize("fitted", [10, 100])
def test_pullup_is_told_apart_in_any_light(fitted, ldr_k, internal_k):
    m = lightsensor()
    plain = reading(fitted, ldr_k)
    pulled = reading(fitted * internal_k / (fitted + internal_k), ldr_k)
    got = m.pullup_from_readings(plain, pulled)
    assert got in (fitted, None)
    if 3000 < plain < 60000:
        assert got == fitted


def test_measured_on_the_real_clock():
    # 2026-12-13, 100k fitted, office light: 35912 plain, 55406 with the internal pull-up
    assert lightsensor().pullup_from_readings(35912, 55406) == 100
    # 2026-12-17, board 2 (100k) in a dark room on CircuitPython 10.3.2: read as 10k before; now "can't tell"
    assert lightsensor().pullup_from_readings(63177, 63973) is None


def test_thresholds_follow_the_fitted_resistor():
    m = lightsensor()
    # same light: 10k evening room 59800 <-> 100k reads about 34000 (LDR ~104 kOhm)
    assert m.convert_reading(59800, 10, 100) == pytest.approx(33450, abs=100)
    assert m.convert_reading(30000, 10, 100) == pytest.approx(5101, abs=5)
    assert m.convert_reading(49000, 10, 100) == pytest.approx(14981, abs=5)
    assert m.convert_reading(30000, 10, 10) == 30000 or abs(m.convert_reading(30000, 10, 10) - 30000) <= 1



def _store_mod():
    spec = importlib.util.spec_from_file_location("fdvl_store_p", os.path.join(os.path.dirname(__file__), "..", "RP2040 Files", "fdvl_store.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_store_remembers_hardware_across_rewrites():
    """A detected pull-up is stored (only when it changes) and survives the log rewrites."""
    Store = _store_mod().Store
    nvm = bytearray(b"\xff" * 4096)
    st = Store(nvm)
    st.rewrite()
    st.set_hw("ldr_kohm", 100)
    end = st.end
    st.set_hw("ldr_kohm", 100)            # unchanged: nothing written
    assert st.end == end
    for i in range(200):                  # many events: the log is rewritten
        st.add_event(json.dumps({"n": i, "pad": "x" * 60}))
    assert st.rewrites >= 3
    assert Store(nvm).hw == {"ldr_kohm": 100}
