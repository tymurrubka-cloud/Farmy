"""Print the sample Nussberg plan in the terminal."""

from agroagent.layout import SAMPLE_PLOT
from agroagent.nasa import NasaError
from agroagent.plan import build_plan


def main() -> None:
    try:
        plan = build_plan(SAMPLE_PLOT["polygon"])
    except NasaError as exc:
        raise SystemExit(str(exc)) from exc
    stats = plan["stats"]
    layout = plan["layout"]
    print(f"{SAMPLE_PLOT['name']}  {plan['period']['label']}")
    print(
        f"temp {stats['avg_temp_c']} C   min {stats['min_temp_c']}   "
        f"max {stats['max_temp_c']}   rain {stats['rain_mm']} mm   "
        f"humidity {stats['avg_humidity_pct']}%   wind {stats['avg_wind_ms']} m/s from {stats['wind_from']}"
    )
    print(f"plot about {layout['area_ha']} ha")
    print(layout["patrol"]["summary"])
    print(f"dock  {layout['dock']['lat']}, {layout['dock']['lon']}")
    for sensor in layout["sensors"]:
        print(f"  {sensor['label']}: {sensor['lat']}, {sensor['lon']}")
    print()
    for signal in plan["signals"]:
        print(f"- {signal['title']}: {signal['text']}")


if __name__ == "__main__":
    main()
