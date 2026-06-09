# Airport Traffic Center Dataset

This context defines the domain language for the airport terminal-front traffic center dataset used by the modeling problem. It is a glossary, not an implementation spec.

## Language

**Airport Traffic Center**:
The landside area in front of airport terminals where arriving passengers transfer to road vehicles or rail transit. It includes pickup curbs, holding areas, parking access, bus bays, and terminal-front road segments.
_Avoid_: airport road in general, terminal only

**Roadway Congestion Demand**:
Passenger demand that becomes vehicle movement on terminal-front roads. It includes taxi/ride-hailing, bus/public bus, and private-car demand, but excludes rail transit.
_Avoid_: total passenger demand

**Taxi And Ride-Hailing Group**:
A flexible point-to-point roadway group covering taxis and ride-hailing vehicles. It is supply-sensitive and can create both passenger waiting and driver waiting.
_Avoid_: taxi only, online car only

**Bus Public Group**:
A scheduled or semi-scheduled roadway group covering airport buses and public buses. It uses fewer vehicles per passenger than small cars and is represented mainly through bay capacity and service frequency.
_Avoid_: bus passengers only

**Private Car Group**:
A private pickup/drop-off roadway group covering private cars entering parking or curbside pickup areas. It is less dispatchable than taxis and ride-hailing vehicles.
_Avoid_: social vehicles

**Rail Diversion**:
Arriving passenger demand assigned to metro or airport rail. It reduces roadway passenger demand but is not modeled as a terminal-front road queue.
_Avoid_: metro road capacity

**Logical Topology**:
A simplified graph of terminal-front traffic-center nodes and directed links used for bottleneck analysis and dispatch constraints. It is a modeling abstraction, not an airport engineering drawing.
_Avoid_: official facility map

**Node-Level Queue State**:
A time-indexed queue, wait, capacity, and congestion record attached to one traffic-center topology node. It is the shared state used by bottleneck analysis, prediction inputs, and dispatch evaluation.
_Avoid_: airport-level queue only

## Flagged Ambiguities

**Traffic mode** previously meant six passenger modes in v1. In v2, the canonical roadway modeling units are three roadway groups plus rail diversion: taxi and ride-hailing, bus/public bus, private car, and rail diversion outside roadway congestion.

**Topology** means a logical modeling graph in this project. It must not be described as a surveyed real airport road network unless a future source provides official geometry.

## Example Dialogue

Developer: Should metro passengers increase the congestion index?

Domain expert: No. Metro is rail diversion. It reduces roadway congestion demand, but it does not enter the road queue.

Developer: Should taxis and ride-hailing be separate modes?

Domain expert: They remain separate passenger modes for source traceability, but the v2 roadway model treats them as the taxi and ride-hailing group because both are flexible point-to-point pickup services.
