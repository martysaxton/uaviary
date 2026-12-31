"""The aircraft a user can fly by name, against numbers added up here from the parts each one is built of."""

import json
import math
from pathlib import Path

import pytest

from flight_samples import flight_events
from test_session import Runtime, root      # noqa: F401 (root is a fixture)

RESOURCES = Path(__file__).resolve().parents[1] / "unreal/Uaviary/Resources"

# The 5-inch quad's parts in grams. README.md says who published each figure and which are estimates.
FPV5_PARTS_G = {
    "frame": 136.5, "flight controller and motor controllers": 34.0, "video unit with antenna": 39.4, "receiver": 2.2,
    "battery strap": 7.5, "wiring": 15.0, "motors": 4 * 37.1, "propellers": 4 * 4.1, "battery": 230.0,
}
# T-Motor's test of this motor with this propeller: turns per minute and grams of thrust. The last line is full throttle, at 23.4 V.
FPV5_BENCH = [(13095.6, 224.2), (19649.8, 530.6), (23946.6, 802.9), (28481.8, 1141.7), (33632.9, 1572.5)]
FPV5_VOLTAGE = 6 * 3.7


def fpv5_hover():
    """The share of full speed that carries a quarter of the weight, from each line of the test. Thrust follows speed squared."""
    share = sum(FPV5_PARTS_G.values()) / 4
    fastest = FPV5_BENCH[-1][0] * FPV5_VOLTAGE / 23.4
    return [rpm * math.sqrt(share / thrust) / fastest for rpm, thrust in FPV5_BENCH]


# Mass within 1 g of the parts and sizes within 1 mm. The X650's hover is the range its flights have always been held to,
# 5% either side of 0.6. The 5-inch quad gets the same 5% around what its propeller test gives.
LIMITS = {
    "x650": dict(mass_kg=(2.799, 2.801), wheelbase_m=(0.649, 0.651), propeller_m=(0.380, 0.382), hover_throttle=(0.57, 0.63)),
    "fpv5": dict(mass_kg=tuple(sum(FPV5_PARTS_G.values()) / 1000 + side for side in (-0.001, 0.001)),
                 wheelbase_m=(0.239, 0.241), propeller_m=(0.1285, 0.1305),
                 hover_throttle=(0.95 * min(fpv5_hover()), 1.05 * min(fpv5_hover()))),
}


@pytest.fixture
def aircraft():
    from uaviary import aircraft
    return aircraft


def flown(aircraft, name):
    """AirSim's settings for one aircraft, and its vehicle in them."""
    chosen = json.loads((RESOURCES / "x650.json").read_text(encoding="utf-8"))
    aircraft.named(name).fit(chosen)
    assert list(chosen["Vehicles"]) == [name]
    return chosen, chosen["Vehicles"][name]


def test_both_aircraft_are_found_by_name_and_the_x650_comes_first(aircraft):
    assert list(aircraft.AIRCRAFT) == list(LIMITS) and aircraft.DEFAULT == "x650"
    for name in LIMITS:
        assert aircraft.named(name).name == name and aircraft.named(name).title


@pytest.mark.parametrize("name", ["x500", "X650", ""])
def test_an_unknown_name_is_refused_before_launch_with_the_known_ones(root, capsys, name):      # noqa: F811
    from uaviary.flight import fly

    runtime = Runtime()
    assert fly(root, "pilot.py", "runs/first", runtime=runtime, aircraft=name) == 2
    assert "x650, fpv5" in capsys.readouterr().err
    assert runtime.lease is None and not (root / "runs").exists()


@pytest.mark.parametrize("arguments, name", [([], "x650"), (["--aircraft", "fpv5"], "fpv5")])
def test_the_command_line_chooses_the_aircraft(tmp_path, monkeypatch, arguments, name):
    from uaviary import __main__, flight

    seen = {}
    (tmp_path / "moon.yml").touch()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(flight, "fly", lambda *_, **options: seen.update(options) or 0)
    assert __main__.main(["fly", "--pilot", "pilot.py", "--out", "runs/first", *arguments]) == 0
    assert seen["aircraft"] == name


@pytest.mark.parametrize("name", LIMITS)
def test_mass_size_and_hover_are_within_their_limits(aircraft, name):
    craft = aircraft.named(name)
    for quantity, (low, high) in LIMITS[name].items():
        assert low <= getattr(craft, quantity) <= high, quantity
    # Neighbouring propellers must not meet, and the body must stand on the ground.
    assert craft.propeller_m < craft.wheelbase_m / math.sqrt(2) and 0 < craft.body_height_m < craft.wheelbase_m


def test_the_x650_is_flown_with_unchanged_settings(aircraft):
    assert flown(aircraft, "x650")[0] == json.loads((RESOURCES / "x650.json").read_text(encoding="utf-8"))


def test_the_simulator_and_the_flight_controller_are_told_about_the_same_quad(aircraft):
    craft, (_, vehicle) = aircraft.named("fpv5"), flown(aircraft, "fpv5")
    frame, told = vehicle["Airframe"], vehicle["Px4"]["BootParameters"]
    rotor, rotors = frame["Rotor"], frame["Rotors"]
    assert frame["Mass"] == craft.mass_kg and rotor["PropellerDiameter"] == craft.propeller_m
    # PX4's motors 1 and 2 are opposite each other, and so are 3 and 4.
    for one, other in (rotors[:2], rotors[2:]):
        assert math.dist((one["X"], one["Y"]), (other["X"], other["Y"])) == pytest.approx(craft.wheelbase_m, abs=1e-4)
    # The simulator's thrust must follow the test, and hovering on it must need the stated throttle.
    newtons = lambda rpm: rotor["C_T"] * rotor["AirDensity"] * (rpm / 60) ** 2 * rotor["PropellerDiameter"] ** 4
    for rpm, thrust in FPV5_BENCH[1:]:
        assert newtons(rpm) == pytest.approx(thrust * 0.00980665, rel=0.03)
    assert rotor["MaxRPM"] == pytest.approx(FPV5_BENCH[-1][0] * FPV5_VOLTAGE / 23.4, rel=1e-3) and rotor["ControlIsSpeed"]
    hover = math.sqrt(craft.mass_kg * 9.80665 / 4 / newtons(rotor["MaxRPM"]))
    assert craft.hover_throttle == pytest.approx(hover, abs=1e-3) and told["MPC_THR_HOVER"] == craft.hover_throttle
    ratio = rotor["C_P"] * rotor["PropellerDiameter"] / (2 * math.pi * rotor["C_T"])
    assert told["CA_ROTOR_COUNT"] == len(rotors) == 4
    for number, place in enumerate(rotors):
        assert [told[f"CA_ROTOR{number}_P{axis}"] for axis in "XYZ"] == [place[axis] for axis in "XYZ"]
        turn = 1 if place["Direction"] == "CCW" else -1
        assert told[f"CA_ROTOR{number}_KM"] == pytest.approx(turn * ratio, rel=1e-3)


@pytest.mark.parametrize("name", LIMITS)
def test_the_flight_controller_knows_how_late_the_simulated_gps_is(aircraft, name):
    _, vehicle = flown(aircraft, name)
    # Otherwise its position lags behind the drone by the difference. AirSim counts in seconds, PX4 in milliseconds.
    assert vehicle["Px4"]["BootParameters"]["SENS_GNSS0_DELAY"] == round(1000 * vehicle["Sensors"]["Gps"]["UpdateLatency"]) == 200


@pytest.mark.parametrize("name", LIMITS)
def test_a_flight_and_its_recording_name_the_aircraft_and_its_size(aircraft, root, name):      # noqa: F811
    from uaviary import flight, recording

    runtime = Runtime("linux-x86_64")
    runtime.events = [event | {"vehicle": name} if "vehicle" in event else event for event in runtime.events]
    assert flight.fly(root, "pilot.py", "runs/first", runtime=runtime, aircraft=name) == 0
    assert runtime.argv[-2:] == ["--vehicle", name]
    assert json.loads((root / "runs/first/result.json").read_bytes())["vehicle"] == name
    saved, craft = recording.read(root / "runs/first"), aircraft.named(name)
    assert (saved.vehicle, saved.wheelbase_m, saved.body_height_m) == (name, craft.wheelbase_m, craft.body_height_m)


def test_watching_the_wrong_aircraft_fails_the_flight():
    from uaviary.flight import measure

    assert measure(flight_events(rendered=False), rendered=False)
    with pytest.raises(ValueError, match="another vehicle"):
        measure(flight_events(rendered=False), rendered=False, vehicle="fpv5")
