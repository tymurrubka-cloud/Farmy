"""Geometry and docking-cycle checks. Run: python -m agroagent.selftest"""

from agroagent.layout import SAMPLE_PLOT, _inside, _xy, build_block
from agroagent.mission import meters
from agroagent.mission import Mission


def main() -> None:
    block = build_block(SAMPLE_PLOT["polygon"], row_spacing=2.2, vine_spacing=1.1)
    origin = (
        sum(point[0] for point in SAMPLE_PLOT["polygon"]) / 4,
        sum(point[1] for point in SAMPLE_PLOT["polygon"]) / 4,
    )
    ring = [_xy(origin, point) for point in SAMPLE_PLOT["polygon"]]
    outside = []
    for row in block["rows"]:
        for vine in row["vines"]:
            if not _inside(_xy(origin, (vine["lat"], vine["lon"])), ring):
                outside.append(vine["id"])
        for end in (row["home"], row["far"]):
            if not _inside(_xy(origin, (end["lat"], end["lon"])), ring):
                outside.append(row["id"] + " end")
    if outside:
        raise SystemExit(f"geometry left the parcel: {outside[:8]}")
    if block["vine_count"] < 10 or block["row_count"] < 2:
        raise SystemExit("rows or vines were not generated")
    if any(item["source"] != "simulated" for item in block["anomalies"]):
        raise SystemExit("anomalies must be labelled simulated")

    mission = Mission(block)
    mission.start()
    battery_before = mission.battery
    mission.step(40)
    if mission.battery >= battery_before:
        raise SystemExit("battery did not fall while moving")
    mission.charge(2)
    if mission.rejected_charges != 1 or mission.state == "CHARGING":
        raise SystemExit("charging started away from the dock")

    docks = 0
    for _ in range(20000):
        if mission.state == "COMPLETED":
            break
        if mission.state == "DOCKED":
            if meters(mission.pos, mission.dock) > 2:
                raise SystemExit("docked while still in the rows")
            docks += 1
            mission.charge(8)
            continue
        if mission.state == "CHARGING":
            mission.charge(1)
            continue
        mission.step(8)
    else:
        raise SystemExit(f"mission did not finish: {mission.snapshot()}")
    if mission.charges < 2:
        raise SystemExit(f"expected at least two charge cycles, got {mission.charges}")
    if docks < 2:
        raise SystemExit("robot did not reach the dock twice")
    print(
        f"PASS rows={block['row_count']} vines={block['vine_count']} "
        f"area_m2={block['area_m2']} charges={mission.charges} distance_m={mission.distance_m:.0f}"
    )


if __name__ == "__main__":
    main()
