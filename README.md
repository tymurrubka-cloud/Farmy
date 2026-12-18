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
# AgroAgent – AI-Powered Smart Vineyard Management

AgroAgent is an intelligent vineyard management system designed to help winegrowers monitor their vineyards, make better decisions, and automate everyday field operations.

The project combines artificial intelligence, mapping technology, environmental data, and autonomous ground robots to create a smarter and more efficient way of managing vineyards.

Users can select a vineyard area on an interactive map, define grape varieties and planting parameters, and generate a digital layout showing vineyard rows and individual vines. The system can then simulate a drone survey and plan the work of an autonomous ground robot.

The robot moves through vineyard rows, collects simulated field data, monitors its battery level, and automatically returns to its charging station when necessary. Once charged, it continues its work from where it stopped. Based on the collected information, AgroAgent can also suggest suitable locations for sensors and charging stations.

The AI component acts as an intelligent assistant, helping interpret field conditions, identify potential problems, and provide recommendations to support vineyard management.

**Our goal is to make vineyard management more precise, efficient, and accessible by bringing together AI, robotics, and smart agriculture technologies in one platform.**

The page is one map. After the parcel, choose the variety and spacing, then press GENERATE VINEYARD ROWS. Confirm the layout to open the ground survey. The robot marker moves along the row route. Charging starts only after that marker reaches the dock. After the survey, review sensors and the dock, then confirm the plan to start live operations.

NASA POWER (recent days and the latest summer) is a real request. Address search comes from OpenStreetMap. Farmland outlines come from Overpass when that service answers, otherwise from a small OpenStreetMap map extract: zoom in if the view is too large. An outline is a land-use tag, not planting permission. The drone pass, soil readings, anomalies and sensor sketch are simulated and labelled as such.
