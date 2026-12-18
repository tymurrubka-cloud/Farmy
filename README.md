# AgroAgent

Interactive vineyard twin for one block in Vienna.

```
python -m agroagent
```

Open http://127.0.0.1:8765

Checks without the browser:

```
python -m agroagent.selftest
```

The page is one map. After the parcel, choose the variety and spacing, then press GENERATE VINEYARD ROWS. Confirm the layout to open the ground survey. The robot marker moves along the row route. Charging starts only after that marker reaches the dock. After the survey, review sensors and the dock, then confirm the plan to start live operations.

NASA POWER (recent days and the latest summer) is a real request. Address search comes from OpenStreetMap. Farmland outlines come from Overpass when that service answers, otherwise from a small OpenStreetMap map extract: zoom in if the view is too large. An outline is a land-use tag, not planting permission. The drone pass, soil readings, anomalies and sensor sketch are simulated and labelled as such.
