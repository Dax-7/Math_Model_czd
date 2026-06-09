from __future__ import annotations

import csv
import json
import math
import random
from dataclasses import dataclass
from pathlib import Path

import numpy as np

try:
    import openpyxl
except ImportError as exc:  # pragma: no cover
    raise SystemExit("openpyxl is required to read the provided .xlsx source files.") from exc


RANDOM_SEED = 202406
SLOTS_PER_DAY = 96
MINUTES_PER_SLOT = 15
MODES = ["taxi", "ride_hailing", "airport_bus", "bus", "metro", "private_car"]
VEHICLE_MODES = ["taxi", "ride_hailing", "private_car"]
ROAD_GROUPS = ["taxi_ride_hailing", "bus_public", "private_car"]
STID_FEATURES = [
    "demand_vehicles",
    "supply_vehicles",
    "service_capacity_vehicles",
    "queue_length_vehicles",
    "passenger_wait_time_min",
    "driver_wait_time_min",
    "congestion_index",
]


@dataclass(frozen=True)
class AirportRecord:
    airport_code: str
    airport_name: str
    city: str
    airport_tier: str
    annual_passenger_throughput: int
    annual_movements: int
    passenger_source_note: str
    movement_source_note: str


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def ensure_dirs(root: Path) -> dict[str, Path]:
    paths = {
        "raw": root / "data" / "raw",
        "processed": root / "data" / "processed",
        "metadata": root / "data" / "metadata",
        "method_v1": root / "method" / "dataset_build_v1",
    }
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)
    return paths


def read_airport_rankings(source_dir: Path) -> dict[str, dict[str, int]]:
    path = source_dir / "民用运输机场吞吐量排名.xlsx"
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["机场吞吐量排名"]
    wanted = {"上海/浦东": "PVG", "杭州/萧山": "HGH"}
    rows: dict[str, dict[str, int]] = {}
    for row in ws.iter_rows(values_only=True):
        if not row or row[0] not in wanted:
            continue
        code = wanted[str(row[0])]
        rows[code] = {
            "annual_passenger_throughput": int(row[2]),
            "annual_movements": int(row[10]),
        }
    missing = {"PVG", "HGH"} - set(rows)
    if missing:
        raise ValueError(f"Missing airport rows in ranking workbook: {sorted(missing)}")
    return rows


def load_airports(source_dir: Path) -> list[AirportRecord]:
    ranking = read_airport_rankings(source_dir)
    return [
        AirportRecord(
            airport_code="PVG",
            airport_name="上海浦东国际机场",
            city="上海",
            airport_tier="一线城市机场",
            annual_passenger_throughput=ranking["PVG"]["annual_passenger_throughput"],
            annual_movements=ranking["PVG"]["annual_movements"],
            passenger_source_note="民用运输机场吞吐量排名.xlsx：上海/浦东旅客吞吐量",
            movement_source_note="民用运输机场吞吐量排名.xlsx：上海/浦东起降量",
        ),
        AirportRecord(
            airport_code="HGH",
            airport_name="杭州萧山国际机场",
            city="杭州",
            airport_tier="准一线城市机场",
            annual_passenger_throughput=ranking["HGH"]["annual_passenger_throughput"],
            annual_movements=ranking["HGH"]["annual_movements"],
            passenger_source_note="民用运输机场吞吐量排名.xlsx：杭州/萧山旅客吞吐量",
            movement_source_note="民用运输机场吞吐量排名.xlsx：杭州/萧山起降量",
        ),
    ]


def write_csv(path: Path, rows: list[dict[str, object]], fieldnames: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def slot_label(slot_id: int) -> tuple[str, str, int, int]:
    start_min = slot_id * MINUTES_PER_SLOT
    end_min = start_min + MINUTES_PER_SLOT
    start_hour, start_rem = divmod(start_min, 60)
    end_hour, end_rem = divmod(end_min % (24 * 60), 60)
    return f"{start_hour:02d}:{start_rem:02d}", f"{end_hour:02d}:{end_rem:02d}", start_hour, start_min


def period_type(hour: int) -> str:
    if 0 <= hour < 6:
        return "late_night"
    if 6 <= hour < 10:
        return "morning_peak"
    if 10 <= hour < 16:
        return "daytime_offpeak"
    if 16 <= hour < 21:
        return "evening_peak"
    return "night"


def make_time_slots(rng: random.Random) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    raw_weights: list[float] = []
    for slot_id in range(SLOTS_PER_DAY):
        start_time, end_time, hour, start_min = slot_label(slot_id)
        center_hour = (start_min + MINUTES_PER_SLOT / 2) / 60
        weight = (
            0.25
            + 0.65 * math.exp(-((center_hour - 8.1) / 2.0) ** 2)
            + 1.00 * math.exp(-((center_hour - 13.3) / 3.0) ** 2)
            + 1.25 * math.exp(-((center_hour - 19.6) / 2.4) ** 2)
            + 0.40 * math.exp(-((center_hour - 23.0) / 1.5) ** 2)
        )
        if hour < 5:
            weight *= 0.45
        weight *= rng.uniform(0.965, 1.035)
        raw_weights.append(weight)
        rows.append(
            {
                "slot_id": slot_id + 1,
                "start_time": start_time,
                "end_time": end_time,
                "hour": hour,
                "period_type": period_type(hour),
                "is_night": int(hour < 6 or hour >= 21),
                "is_peak": int(7 <= hour < 10 or 17 <= hour < 21),
                "arrival_time_weight": 0.0,
                "arrival_time_weight_source_type": "synthetic",
            }
        )
    total = sum(raw_weights)
    for row, raw_weight in zip(rows, raw_weights):
        row["arrival_time_weight"] = round(raw_weight / total, 8)
    return rows


def allocate_integer_total(total: int, weights: list[float]) -> list[int]:
    raw_values = [total * w / sum(weights) for w in weights]
    floors = [math.floor(v) for v in raw_values]
    remainder = total - sum(floors)
    order = sorted(range(len(raw_values)), key=lambda i: raw_values[i] - floors[i], reverse=True)
    for idx in order[:remainder]:
        floors[idx] += 1
    return floors


def airport_daily_arrivals(airport: AirportRecord) -> int:
    return round(airport.annual_passenger_throughput * 0.5 / 365)


def make_airport_basic(airports: list[AirportRecord]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for airport in airports:
        daily_arrivals = airport_daily_arrivals(airport)
        rows.append(
            {
                "airport_code": airport.airport_code,
                "airport_name": airport.airport_name,
                "city": airport.city,
                "airport_tier": airport.airport_tier,
                "annual_passenger_throughput": airport.annual_passenger_throughput,
                "annual_passenger_throughput_source_type": "real",
                "annual_movements": airport.annual_movements,
                "annual_movements_source_type": "real",
                "estimated_annual_arrival_passengers": round(airport.annual_passenger_throughput * 0.5),
                "estimated_annual_arrival_passengers_source_type": "calculated_from_real",
                "daily_arrival_passengers": daily_arrivals,
                "daily_arrival_passengers_source_type": "calculated_from_real",
                "daily_movements": round(airport.annual_movements / 365, 2),
                "daily_movements_source_type": "calculated_from_real",
                "arrival_departure_split_assumption": 0.5,
                "arrival_departure_split_source_type": "assumed",
                "passenger_source_note": airport.passenger_source_note,
                "movement_source_note": airport.movement_source_note,
            }
        )
    return rows


def base_mode_ratios(airport_code: str, period: str) -> dict[str, float]:
    taxi_ratio = {
        "late_night": 0.45,
        "morning_peak": 0.15,
        "daytime_offpeak": 0.15,
        "evening_peak": 0.22,
        "night": 0.45,
    }[period]
    if airport_code == "HGH":
        taxi_ratio = {
            "late_night": 0.38,
            "morning_peak": 0.14,
            "daytime_offpeak": 0.14,
            "evening_peak": 0.20,
            "night": 0.38,
        }[period]

    rest_by_period = {
        "late_night": {
            "ride_hailing": 0.27,
            "airport_bus": 0.10,
            "bus": 0.02,
            "metro": 0.04,
            "private_car": 0.12,
        },
        "morning_peak": {
            "ride_hailing": 0.22,
            "airport_bus": 0.14,
            "bus": 0.08,
            "metro": 0.25,
            "private_car": 0.16,
        },
        "daytime_offpeak": {
            "ride_hailing": 0.24,
            "airport_bus": 0.15,
            "bus": 0.08,
            "metro": 0.23,
            "private_car": 0.15,
        },
        "evening_peak": {
            "ride_hailing": 0.25,
            "airport_bus": 0.11,
            "bus": 0.05,
            "metro": 0.17,
            "private_car": 0.20,
        },
        "night": {
            "ride_hailing": 0.26,
            "airport_bus": 0.08,
            "bus": 0.02,
            "metro": 0.04,
            "private_car": 0.15,
        },
    }[period]
    rest_total = sum(rest_by_period.values())
    scale = (1 - taxi_ratio) / rest_total
    ratios = {"taxi": taxi_ratio}
    ratios.update({mode: value * scale for mode, value in rest_by_period.items()})
    correction = 1 - sum(ratios.values())
    ratios["private_car"] += correction
    return ratios


def mode_source_type(airport_code: str, mode: str, period: str) -> str:
    if mode == "taxi" and airport_code == "PVG" and period in {"late_night", "morning_peak", "daytime_offpeak", "night"}:
        return "real"
    if mode == "taxi" and airport_code == "PVG" and period == "evening_peak":
        return "real_adjusted"
    if mode == "taxi" and airport_code == "HGH":
        return "transferred_assumption"
    return "assumed"


def make_mode_choice_params(airports: list[AirportRecord]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for airport in airports:
        for period in ["late_night", "morning_peak", "daytime_offpeak", "evening_peak", "night"]:
            ratios = base_mode_ratios(airport.airport_code, period)
            row: dict[str, object] = {
                "airport_code": airport.airport_code,
                "period_type": period,
                "ratio_sum": round(sum(ratios.values()), 8),
                "ratio_sum_source_type": "calculated_from_real",
            }
            for mode in MODES:
                row[f"{mode}_ratio"] = round(ratios[mode], 6)
                row[f"{mode}_ratio_source_type"] = mode_source_type(airport.airport_code, mode, period)
            rows.append(row)
    return rows


def demand_vehicle_capacity(mode: str) -> float:
    return {"taxi": 1.5, "ride_hailing": 1.7, "private_car": 1.8}[mode]


def make_passenger_timeseries(
    airports: list[AirportRecord], time_slots: list[dict[str, object]]
) -> list[dict[str, object]]:
    weights = [float(row["arrival_time_weight"]) for row in time_slots]
    rows: list[dict[str, object]] = []
    for airport in airports:
        daily = airport_daily_arrivals(airport)
        arrivals = allocate_integer_total(daily, weights)
        for slot, arrival in zip(time_slots, arrivals):
            rows.append(
                {
                    "airport_code": airport.airport_code,
                    "slot_id": slot["slot_id"],
                    "start_time": slot["start_time"],
                    "end_time": slot["end_time"],
                    "period_type": slot["period_type"],
                    "arrival_passengers": arrival,
                    "arrival_passengers_source_type": "calculated_from_real",
                    "arrival_time_weight": slot["arrival_time_weight"],
                    "arrival_time_weight_source_type": slot["arrival_time_weight_source_type"],
                }
            )
    return rows


def allocate_modes(total: int, ratios: dict[str, float]) -> dict[str, int]:
    values = allocate_integer_total(total, [ratios[mode] for mode in MODES])
    return dict(zip(MODES, values))


def make_mode_demand(
    airports: list[AirportRecord], passenger_rows: list[dict[str, object]]
) -> list[dict[str, object]]:
    airport_codes = {airport.airport_code for airport in airports}
    rows: list[dict[str, object]] = []
    for base in passenger_rows:
        airport_code = str(base["airport_code"])
        if airport_code not in airport_codes:
            continue
        period = str(base["period_type"])
        arrival = int(base["arrival_passengers"])
        ratios = base_mode_ratios(airport_code, period)
        demand = allocate_modes(arrival, ratios)
        row: dict[str, object] = {
            "airport_code": airport_code,
            "slot_id": base["slot_id"],
            "start_time": base["start_time"],
            "end_time": base["end_time"],
            "period_type": period,
            "arrival_passengers": arrival,
            "arrival_passengers_source_type": "calculated_from_real",
        }
        for mode in MODES:
            row[f"{mode}_passengers"] = demand[mode]
            row[f"{mode}_passengers_source_type"] = "synthetic"
        rows.append(row)
    return rows


def make_facility_params() -> list[dict[str, object]]:
    configs = {
        "PVG": {
            "terminal_count": 2,
            "taxi_pickup_bays": 52,
            "ride_hailing_pickup_bays": 40,
            "private_car_pickup_bays": 44,
            "taxi_buffer_capacity": 520,
            "ride_hailing_buffer_capacity": 340,
            "curb_lane_capacity": 680,
        },
        "HGH": {
            "terminal_count": 2,
            "taxi_pickup_bays": 34,
            "ride_hailing_pickup_bays": 28,
            "private_car_pickup_bays": 32,
            "taxi_buffer_capacity": 330,
            "ride_hailing_buffer_capacity": 230,
            "curb_lane_capacity": 470,
        },
    }
    rows: list[dict[str, object]] = []
    for airport_code, params in configs.items():
        row: dict[str, object] = {"airport_code": airport_code}
        for key, value in params.items():
            row[key] = value
            row[f"{key}_source_type"] = "assumed"
        rows.append(row)
    return rows


def service_rates(airport_code: str, period: str) -> dict[str, int]:
    base = {
        "PVG": {"taxi": 390, "ride_hailing": 300, "private_car": 330},
        "HGH": {"taxi": 255, "ride_hailing": 210, "private_car": 240},
    }[airport_code]
    factor = {
        "late_night": 0.72,
        "morning_peak": 0.92,
        "daytime_offpeak": 1.00,
        "evening_peak": 0.88,
        "night": 0.78,
    }[period]
    return {mode: round(value * factor / 4) for mode, value in base.items()}


def make_service_capacity(
    passenger_rows: list[dict[str, object]]
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for base in passenger_rows:
        rates = service_rates(str(base["airport_code"]), str(base["period_type"]))
        row: dict[str, object] = {
            "airport_code": base["airport_code"],
            "slot_id": base["slot_id"],
            "start_time": base["start_time"],
            "end_time": base["end_time"],
            "period_type": base["period_type"],
        }
        for mode in VEHICLE_MODES:
            row[f"{mode}_service_capacity_vehicles"] = rates[mode]
            row[f"{mode}_service_capacity_vehicles_source_type"] = "assumed"
            row[f"{mode}_mean_service_time_min"] = round(MINUTES_PER_SLOT / max(rates[mode], 1), 3)
            row[f"{mode}_mean_service_time_min_source_type"] = "assumed"
        rows.append(row)
    return rows


def make_vehicle_supply(
    mode_demand_rows: list[dict[str, object]], service_rows: list[dict[str, object]]
) -> list[dict[str, object]]:
    service_index = {(row["airport_code"], row["slot_id"]): row for row in service_rows}
    rows: list[dict[str, object]] = []
    for demand in mode_demand_rows:
        key = (demand["airport_code"], demand["slot_id"])
        service = service_index[key]
        period = str(demand["period_type"])
        supply_factor = {
            "late_night": {"taxi": 0.90, "ride_hailing": 0.82, "private_car": 1.00},
            "morning_peak": {"taxi": 1.04, "ride_hailing": 1.02, "private_car": 1.00},
            "daytime_offpeak": {"taxi": 1.08, "ride_hailing": 1.06, "private_car": 1.00},
            "evening_peak": {"taxi": 0.97, "ride_hailing": 1.00, "private_car": 1.00},
            "night": {"taxi": 0.92, "ride_hailing": 0.88, "private_car": 1.00},
        }[period]
        row: dict[str, object] = {
            "airport_code": demand["airport_code"],
            "slot_id": demand["slot_id"],
            "start_time": demand["start_time"],
            "end_time": demand["end_time"],
            "period_type": period,
        }
        for mode in VEHICLE_MODES:
            demand_vehicles = math.ceil(int(demand[f"{mode}_passengers"]) / demand_vehicle_capacity(mode))
            capped_supply = int(service[f"{mode}_service_capacity_vehicles"])
            supply = min(capped_supply, round(demand_vehicles * supply_factor[mode]))
            if mode == "private_car":
                supply = demand_vehicles
            row[f"{mode}_demand_vehicles"] = demand_vehicles
            row[f"{mode}_demand_vehicles_source_type"] = "calculated_from_real"
            row[f"{mode}_supply_vehicles"] = max(0, supply)
            row[f"{mode}_supply_vehicles_source_type"] = "synthetic"
        rows.append(row)
    return rows


def make_queue_baseline(
    mode_demand_rows: list[dict[str, object]],
    supply_rows: list[dict[str, object]],
    service_rows: list[dict[str, object]],
) -> list[dict[str, object]]:
    supply_index = {(row["airport_code"], row["slot_id"]): row for row in supply_rows}
    service_index = {(row["airport_code"], row["slot_id"]): row for row in service_rows}
    state: dict[tuple[str, str], float] = {}
    rows: list[dict[str, object]] = []
    for demand in mode_demand_rows:
        airport_code = str(demand["airport_code"])
        slot_id = int(demand["slot_id"])
        supply = supply_index[(airport_code, slot_id)]
        service = service_index[(airport_code, slot_id)]
        row: dict[str, object] = {
            "airport_code": airport_code,
            "slot_id": slot_id,
            "start_time": demand["start_time"],
            "end_time": demand["end_time"],
            "period_type": demand["period_type"],
        }
        loads: list[float] = []
        total_queue = 0.0
        for mode in VEHICLE_MODES:
            demand_vehicles = float(supply[f"{mode}_demand_vehicles"])
            supplied = float(supply[f"{mode}_supply_vehicles"])
            capacity = float(service[f"{mode}_service_capacity_vehicles"])
            served = min(capacity, supplied, demand_vehicles + state.get((airport_code, mode), 0.0))
            queue = max(0.0, state.get((airport_code, mode), 0.0) + demand_vehicles - served)
            state[(airport_code, mode)] = queue
            load = 0.0 if capacity <= 0 else min(1.0, (demand_vehicles + queue) / capacity)
            loads.append(load)
            total_queue += queue
            row[f"{mode}_queue_length_vehicles"] = round(queue, 2)
            row[f"{mode}_queue_length_vehicles_source_type"] = "synthetic"
        passenger_wait = 1.5 + 0.10 * total_queue + 7.5 * max(loads)
        driver_wait = 2.0 + 0.08 * sum(
            max(0.0, float(supply[f"{mode}_supply_vehicles"]) - float(supply[f"{mode}_demand_vehicles"]))
            for mode in VEHICLE_MODES
        )
        row["passenger_wait_time_min"] = round(max(0.0, min(75.0, passenger_wait)), 2)
        row["passenger_wait_time_min_source_type"] = "synthetic"
        row["driver_wait_time_min"] = round(max(0.0, min(90.0, driver_wait)), 2)
        row["driver_wait_time_min_source_type"] = "synthetic"
        row["congestion_index"] = round(max(0.0, min(1.0, 0.55 * max(loads) + 0.45 * min(1.0, total_queue / 260))), 4)
        row["congestion_index_source_type"] = "synthetic"
        rows.append(row)
    return rows


def make_scenarios() -> list[dict[str, object]]:
    rows = [
        ("S0", "baseline", "基准日，无额外扰动", 1.00, 1.00, 1.00, 1.00, 1, 96, 0.45),
        ("S1", "arrival_surge_evening", "晚高峰到达旅客增加", 1.25, 1.00, 1.00, 1.00, 69, 84, 0.18),
        ("S2", "taxi_supply_shortage_night", "夜间出租车供给下降", 1.00, 0.72, 0.95, 1.00, 85, 96, 0.12),
        ("S3", "bad_weather_capacity_drop", "恶劣天气导致服务能力下降", 1.10, 0.90, 0.90, 0.78, 49, 88, 0.10),
        ("S4", "ride_hailing_platform_delay", "网约车接驾延迟", 1.00, 1.00, 0.65, 0.92, 57, 80, 0.08),
        ("S5", "lane_incident_short", "局部车道短时受阻", 1.05, 0.85, 0.85, 0.62, 73, 80, 0.07),
    ]
    return [
        {
            "scenario_id": scenario_id,
            "scenario_name": name,
            "description": desc,
            "passenger_arrival_multiplier": p_mul,
            "taxi_supply_multiplier": t_mul,
            "ride_hailing_supply_multiplier": rh_mul,
            "service_capacity_multiplier": c_mul,
            "start_slot_id": start,
            "end_slot_id": end,
            "scenario_probability": prob,
            "scenario_parameter_source_type": "assumed",
        }
        for scenario_id, name, desc, p_mul, t_mul, rh_mul, c_mul, start, end, prob in rows
    ]


def mode_to_group(mode: str) -> str:
    if mode in {"taxi", "ride_hailing"}:
        return "taxi_ride_hailing"
    if mode in {"airport_bus", "bus"}:
        return "bus_public"
    if mode == "private_car":
        return "private_car"
    if mode == "metro":
        return "rail_diversion"
    raise ValueError(f"Unknown mode: {mode}")


def passenger_to_vehicle_capacity_for_group(group: str) -> float:
    return {
        "taxi_ride_hailing": 1.6,
        "bus_public": 32.0,
        "private_car": 1.8,
    }[group]


def terminal_configs() -> dict[str, list[dict[str, object]]]:
    return {
        "PVG": [
            {
                "terminal_id": "PVG_T1",
                "terminal_name": "浦东 T1 交通中心",
                "passenger_share": 0.42,
                "taxi_buffer_capacity": 220,
                "ride_hailing_buffer_capacity": 160,
                "private_parking_capacity": 620,
                "taxi_service_capacity": 46,
                "ride_hailing_service_capacity": 37,
                "bus_public_service_capacity": 18,
                "private_car_service_capacity": 42,
                "curb_lane_capacity": 160,
            },
            {
                "terminal_id": "PVG_T2",
                "terminal_name": "浦东 T2 交通中心",
                "passenger_share": 0.58,
                "taxi_buffer_capacity": 300,
                "ride_hailing_buffer_capacity": 210,
                "private_parking_capacity": 820,
                "taxi_service_capacity": 62,
                "ride_hailing_service_capacity": 48,
                "bus_public_service_capacity": 24,
                "private_car_service_capacity": 55,
                "curb_lane_capacity": 210,
            },
        ],
        "HGH": [
            {
                "terminal_id": "HGH_T3",
                "terminal_name": "萧山 T3 交通中心",
                "passenger_share": 0.35,
                "taxi_buffer_capacity": 110,
                "ride_hailing_buffer_capacity": 85,
                "private_parking_capacity": 360,
                "taxi_service_capacity": 24,
                "ride_hailing_service_capacity": 20,
                "bus_public_service_capacity": 11,
                "private_car_service_capacity": 25,
                "curb_lane_capacity": 92,
            },
            {
                "terminal_id": "HGH_T4",
                "terminal_name": "萧山 T4 交通中心",
                "passenger_share": 0.65,
                "taxi_buffer_capacity": 220,
                "ride_hailing_buffer_capacity": 145,
                "private_parking_capacity": 560,
                "taxi_service_capacity": 42,
                "ride_hailing_service_capacity": 34,
                "bus_public_service_capacity": 17,
                "private_car_service_capacity": 41,
                "curb_lane_capacity": 145,
            },
        ],
    }


def make_transport_group_params(mode_params: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for row in mode_params:
        taxi_ride_hailing = float(row["taxi_ratio"]) + float(row["ride_hailing_ratio"])
        bus_public = float(row["airport_bus_ratio"]) + float(row["bus_ratio"])
        private_car = float(row["private_car_ratio"])
        rail_diversion = float(row["metro_ratio"])
        roadway_total = taxi_ride_hailing + bus_public + private_car
        rows.append(
            {
                "airport_code": row["airport_code"],
                "period_type": row["period_type"],
                "taxi_ride_hailing_ratio": round(taxi_ride_hailing, 6),
                "bus_public_ratio": round(bus_public, 6),
                "private_car_ratio": round(private_car, 6),
                "rail_diversion_ratio": round(rail_diversion, 6),
                "roadway_demand_ratio": round(roadway_total, 6),
                "all_ratio_sum": round(roadway_total + rail_diversion, 6),
                "grouping_source_type": "calculated_from_real",
                "definition_note": "v2 groups: taxi+ride_hailing, airport_bus+bus, private_car; metro is rail diversion outside roadway congestion.",
            }
        )
    return rows


def make_transport_group_demand(mode_demand_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for base in mode_demand_rows:
        taxi_ride_hailing_passengers = int(base["taxi_passengers"]) + int(base["ride_hailing_passengers"])
        bus_public_passengers = int(base["airport_bus_passengers"]) + int(base["bus_passengers"])
        private_car_passengers = int(base["private_car_passengers"])
        rail_diversion_passengers = int(base["metro_passengers"])
        roadway_passengers = taxi_ride_hailing_passengers + bus_public_passengers + private_car_passengers
        row = {
            "airport_code": base["airport_code"],
            "slot_id": base["slot_id"],
            "start_time": base["start_time"],
            "end_time": base["end_time"],
            "period_type": base["period_type"],
            "arrival_passengers": base["arrival_passengers"],
            "taxi_ride_hailing_passengers": taxi_ride_hailing_passengers,
            "taxi_ride_hailing_vehicles": math.ceil(taxi_ride_hailing_passengers / passenger_to_vehicle_capacity_for_group("taxi_ride_hailing")),
            "bus_public_passengers": bus_public_passengers,
            "bus_public_vehicles": math.ceil(bus_public_passengers / passenger_to_vehicle_capacity_for_group("bus_public")),
            "private_car_passengers": private_car_passengers,
            "private_car_vehicles": math.ceil(private_car_passengers / passenger_to_vehicle_capacity_for_group("private_car")),
            "rail_diversion_passengers": rail_diversion_passengers,
            "roadway_passengers": roadway_passengers,
            "roadway_passenger_share": round(roadway_passengers / max(1, int(base["arrival_passengers"])), 6),
            "source_type": "calculated_from_real",
        }
        rows.append(row)
    return rows


def make_topology_tables() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    nodes: list[dict[str, object]] = []
    edges: list[dict[str, object]] = []
    for airport_code, terminals in terminal_configs().items():
        for terminal in terminals:
            terminal_id = str(terminal["terminal_id"])
            node_specs = [
                ("ARR", "arrival_hall", "all_passengers", 0, 0, 0),
                ("METRO", "rail_diversion", "rail_diversion", 0, 0, 0),
                ("ROAD_ENTRY", "road_entry", "roadway_all", 0, terminal["curb_lane_capacity"], 1),
                ("TAXI_BUF", "vehicle_buffer", "taxi_ride_hailing", terminal["taxi_buffer_capacity"], 0, 1),
                ("RH_BUF", "vehicle_buffer", "taxi_ride_hailing", terminal["ride_hailing_buffer_capacity"], 0, 1),
                ("TAXI_PICKUP", "pickup_curb", "taxi_ride_hailing", 0, terminal["taxi_service_capacity"], 1),
                ("RH_PICKUP", "pickup_curb", "taxi_ride_hailing", 0, terminal["ride_hailing_service_capacity"], 1),
                ("BUS_BAY", "bus_bay", "bus_public", 0, terminal["bus_public_service_capacity"], 1),
                ("PRIVATE_PARK", "parking", "private_car", terminal["private_parking_capacity"], 0, 1),
                ("PRIVATE_PICKUP", "pickup_curb", "private_car", 0, terminal["private_car_service_capacity"], 1),
                ("MERGE", "road_merge", "roadway_all", 0, terminal["curb_lane_capacity"], 1),
                ("EXIT", "road_exit", "roadway_all", 0, terminal["curb_lane_capacity"], 1),
            ]
            for suffix, node_type, group, storage_capacity, service_capacity, is_road in node_specs:
                nodes.append(
                    {
                        "airport_code": airport_code,
                        "terminal_id": terminal_id,
                        "terminal_name": terminal["terminal_name"],
                        "node_id": f"{terminal_id}_{suffix}",
                        "node_type": node_type,
                        "transport_group": group,
                        "storage_capacity_vehicles": storage_capacity,
                        "service_capacity_vehicles_per_15min": service_capacity,
                        "is_road_congestion_node": is_road,
                        "source_type": "assumed",
                    }
                )

            edge_specs = [
                ("ARR", "METRO", "passenger_diversion", "rail_diversion", 0, 3.0, 0, 0),
                ("ARR", "ROAD_ENTRY", "passenger_to_road", "roadway_all", 0, 2.0, terminal["curb_lane_capacity"], 1),
                ("ROAD_ENTRY", "TAXI_BUF", "road_buffer_access", "taxi_ride_hailing", 1, 1.2, terminal["taxi_service_capacity"], 1),
                ("ROAD_ENTRY", "RH_BUF", "road_buffer_access", "taxi_ride_hailing", 1, 1.4, terminal["ride_hailing_service_capacity"], 1),
                ("TAXI_BUF", "TAXI_PICKUP", "pickup_access", "taxi_ride_hailing", 1, 1.5, terminal["taxi_service_capacity"], 1),
                ("RH_BUF", "RH_PICKUP", "pickup_access", "taxi_ride_hailing", 1, 1.8, terminal["ride_hailing_service_capacity"], 1),
                ("ROAD_ENTRY", "BUS_BAY", "bus_access", "bus_public", 1, 1.6, terminal["bus_public_service_capacity"], 1),
                ("ROAD_ENTRY", "PRIVATE_PARK", "parking_access", "private_car", 1, 2.5, terminal["private_car_service_capacity"], 1),
                ("PRIVATE_PARK", "PRIVATE_PICKUP", "pickup_access", "private_car", 1, 2.0, terminal["private_car_service_capacity"], 1),
                ("TAXI_PICKUP", "MERGE", "exit_merge", "taxi_ride_hailing", 1, 1.0, terminal["taxi_service_capacity"], 1),
                ("RH_PICKUP", "MERGE", "exit_merge", "taxi_ride_hailing", 1, 1.0, terminal["ride_hailing_service_capacity"], 1),
                ("BUS_BAY", "MERGE", "exit_merge", "bus_public", 1, 1.0, terminal["bus_public_service_capacity"], 1),
                ("PRIVATE_PICKUP", "MERGE", "exit_merge", "private_car", 1, 1.0, terminal["private_car_service_capacity"], 1),
                ("MERGE", "EXIT", "terminal_exit", "roadway_all", 2, 1.3, terminal["curb_lane_capacity"], 1),
            ]
            for idx, (source, target, edge_type, group, lanes, free_flow, capacity, is_roadway) in enumerate(edge_specs, start=1):
                edges.append(
                    {
                        "airport_code": airport_code,
                        "terminal_id": terminal_id,
                        "edge_id": f"{terminal_id}_E{idx:02d}",
                        "from_node": f"{terminal_id}_{source}",
                        "to_node": f"{terminal_id}_{target}",
                        "edge_type": edge_type,
                        "transport_group": group,
                        "lane_count": lanes,
                        "free_flow_time_min": free_flow,
                        "capacity_vehicles_per_15min": capacity,
                        "is_roadway": is_roadway,
                        "source_type": "assumed",
                    }
                )
    return nodes, edges


def day_type_for_date(date_index: int, date_obj) -> str:
    if date_index in {33, 34, 35}:
        return "holiday"
    day_of_week = date_obj.weekday()
    if day_of_week == 4:
        return "friday"
    if day_of_week == 5:
        return "saturday"
    if day_of_week == 6:
        return "sunday"
    return "weekday"


def day_type_multiplier(day_type: str) -> float:
    return {
        "weekday": 1.0,
        "friday": 1.08,
        "saturday": 0.92,
        "sunday": 1.10,
        "holiday": 1.28,
    }[day_type]


def weather_for_day(rng: random.Random) -> tuple[str, float]:
    draw = rng.random()
    if draw < 0.10:
        return "rain", 1.04
    if draw < 0.13:
        return "heavy_rain", 1.10
    return "normal", 1.00


def make_passenger_arrival_90days(
    airports: list[AirportRecord],
    passenger_rows: list[dict[str, object]],
    rng: random.Random,
    start_date: str = "2024-07-01",
    days: int = 90,
) -> list[dict[str, object]]:
    base_by_airport = {
        airport.airport_code: [row for row in passenger_rows if row["airport_code"] == airport.airport_code]
        for airport in airports
    }
    rows: list[dict[str, object]] = []
    for day_offset in range(days):
        date_obj = __import__("datetime").date.fromisoformat(start_date) + __import__("datetime").timedelta(days=day_offset)
        day_type = day_type_for_date(day_offset, date_obj)
        weather_type, weather_multiplier = weather_for_day(rng)
        for airport in airports:
            base_rows = base_by_airport[airport.airport_code]
            daily_target = round(airport_daily_arrivals(airport) * day_type_multiplier(day_type) * weather_multiplier)
            noisy_weights = [
                float(row["arrival_time_weight"]) * rng.uniform(0.94, 1.06)
                for row in base_rows
            ]
            arrivals = allocate_integer_total(daily_target, noisy_weights)
            for base, arrival in zip(base_rows, arrivals):
                rows.append(
                    {
                        "date": date_obj.isoformat(),
                        "day_index": day_offset + 1,
                        "day_type": day_type,
                        "weather_type": weather_type,
                        "airport_code": airport.airport_code,
                        "slot_id": base["slot_id"],
                        "start_time": base["start_time"],
                        "end_time": base["end_time"],
                        "period_type": base["period_type"],
                        "arrival_passengers": arrival,
                        "daily_multiplier": round(day_type_multiplier(day_type) * weather_multiplier, 4),
                        "source_type": "synthetic",
                    }
                )
    return rows


def mode_demand_from_arrival_row(arrival_row: dict[str, object]) -> dict[str, int]:
    ratios = base_mode_ratios(str(arrival_row["airport_code"]), str(arrival_row["period_type"]))
    return allocate_modes(int(arrival_row["arrival_passengers"]), ratios)


def make_rail_diversion_timeseries(arrival_90day_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for arrival in arrival_90day_rows:
        mode_demand = mode_demand_from_arrival_row(arrival)
        rows.append(
            {
                "date": arrival["date"],
                "day_index": arrival["day_index"],
                "day_type": arrival["day_type"],
                "weather_type": arrival["weather_type"],
                "airport_code": arrival["airport_code"],
                "slot_id": arrival["slot_id"],
                "start_time": arrival["start_time"],
                "end_time": arrival["end_time"],
                "period_type": arrival["period_type"],
                "rail_diversion_passengers": mode_demand["metro"],
                "rail_diversion_ratio": round(mode_demand["metro"] / max(1, int(arrival["arrival_passengers"])), 6),
                "roadway_passengers_after_diversion": int(arrival["arrival_passengers"]) - mode_demand["metro"],
                "source_type": "synthetic",
            }
        )
    return rows


def group_vehicle_demand_from_modes(mode_demand: dict[str, int]) -> dict[str, float]:
    taxi_vehicles = mode_demand["taxi"] / demand_vehicle_capacity("taxi")
    ride_hailing_vehicles = mode_demand["ride_hailing"] / demand_vehicle_capacity("ride_hailing")
    return {
        "taxi": taxi_vehicles,
        "ride_hailing": ride_hailing_vehicles,
        "bus_public": mode_demand["airport_bus"] / 35.0 + mode_demand["bus"] / 45.0,
        "private_car": mode_demand["private_car"] / demand_vehicle_capacity("private_car"),
    }


def supply_factor_for_group(group: str, period: str, weather_type: str) -> float:
    base = {
        "taxi": {"late_night": 0.88, "morning_peak": 1.03, "daytime_offpeak": 1.08, "evening_peak": 0.96, "night": 0.90},
        "ride_hailing": {"late_night": 0.82, "morning_peak": 1.02, "daytime_offpeak": 1.05, "evening_peak": 0.98, "night": 0.86},
        "bus_public": {"late_night": 0.75, "morning_peak": 1.00, "daytime_offpeak": 1.00, "evening_peak": 0.94, "night": 0.82},
        "private_car": {"late_night": 1.00, "morning_peak": 1.00, "daytime_offpeak": 1.00, "evening_peak": 1.00, "night": 1.00},
    }[group][period]
    if weather_type == "heavy_rain":
        return base * 0.82
    if weather_type == "rain":
        return base * 0.92
    return base


def terminal_share_index() -> dict[str, list[dict[str, object]]]:
    return terminal_configs()


def make_queue_node_level(
    arrival_90day_rows: list[dict[str, object]],
    topology_nodes: list[dict[str, object]],
) -> list[dict[str, object]]:
    nodes_by_terminal = {
        (node["airport_code"], node["terminal_id"], node["node_id"]): node
        for node in topology_nodes
    }
    service_nodes = {
        "taxi": "TAXI_PICKUP",
        "ride_hailing": "RH_PICKUP",
        "bus_public": "BUS_BAY",
        "private_car": "PRIVATE_PICKUP",
    }
    terminals = terminal_share_index()
    queue_state: dict[tuple[str, str, str, str], float] = {}
    rows: list[dict[str, object]] = []
    for arrival in arrival_90day_rows:
        airport_code = str(arrival["airport_code"])
        mode_demand = mode_demand_from_arrival_row(arrival)
        vehicle_demand = group_vehicle_demand_from_modes(mode_demand)
        for terminal in terminals[airport_code]:
            terminal_id = str(terminal["terminal_id"])
            terminal_share = float(terminal["passenger_share"])
            for demand_key, node_suffix in service_nodes.items():
                node_id = f"{terminal_id}_{node_suffix}"
                node = nodes_by_terminal[(airport_code, terminal_id, node_id)]
                demand_vehicles = vehicle_demand[demand_key] * terminal_share
                service_capacity = float(node["service_capacity_vehicles_per_15min"])
                supply_vehicles = min(
                    service_capacity,
                    demand_vehicles * supply_factor_for_group(demand_key, str(arrival["period_type"]), str(arrival["weather_type"])),
                )
                state_key = (airport_code, terminal_id, demand_key, node_id)
                prior_queue = queue_state.get(state_key, 0.0)
                served = min(service_capacity, prior_queue + supply_vehicles)
                queue = max(0.0, prior_queue + demand_vehicles - served)
                queue_state[state_key] = queue
                load_ratio = 0.0 if service_capacity <= 0 else min(1.6, (demand_vehicles + prior_queue) / service_capacity)
                congestion_index = max(0.0, min(1.0, 0.62 * min(1.0, load_ratio) + 0.38 * min(1.0, queue / max(1.0, service_capacity * 2))))
                passenger_wait = 1.2 + 2.8 * congestion_index + 0.18 * queue
                driver_wait = 1.0 + max(0.0, supply_vehicles - demand_vehicles) * 0.10
                if demand_key == "bus_public":
                    passenger_wait = 3.5 + 1.8 * congestion_index + 0.10 * queue
                    driver_wait = 1.0
                if demand_key == "private_car":
                    driver_wait = 0.0
                rows.append(
                    {
                        "date": arrival["date"],
                        "day_index": arrival["day_index"],
                        "day_type": arrival["day_type"],
                        "weather_type": arrival["weather_type"],
                        "airport_code": airport_code,
                        "terminal_id": terminal_id,
                        "node_id": node_id,
                        "node_type": node["node_type"],
                        "transport_group": "taxi_ride_hailing" if demand_key in {"taxi", "ride_hailing"} else demand_key,
                        "sub_mode": demand_key,
                        "slot_id": arrival["slot_id"],
                        "start_time": arrival["start_time"],
                        "end_time": arrival["end_time"],
                        "period_type": arrival["period_type"],
                        "arrival_passengers": arrival["arrival_passengers"],
                        "terminal_passenger_share": terminal_share,
                        "demand_vehicles": round(demand_vehicles, 3),
                        "supply_vehicles": round(supply_vehicles, 3),
                        "service_capacity_vehicles": round(service_capacity, 3),
                        "queue_length_vehicles": round(queue, 3),
                        "passenger_wait_time_min": round(min(90.0, passenger_wait), 3),
                        "driver_wait_time_min": round(min(90.0, driver_wait), 3),
                        "congestion_index": round(congestion_index, 5),
                        "source_type": "synthetic",
                    }
                )
    return rows


def make_mpc_state_capacity(
    topology_nodes: list[dict[str, object]],
    time_slots: list[dict[str, object]],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    congestion_nodes = [node for node in topology_nodes if int(node["is_road_congestion_node"]) == 1 and float(node["service_capacity_vehicles_per_15min"]) > 0]
    for node in congestion_nodes:
        for slot in time_slots:
            factor = {
                "late_night": 0.84,
                "morning_peak": 0.94,
                "daytime_offpeak": 1.00,
                "evening_peak": 0.90,
                "night": 0.86,
            }[str(slot["period_type"])]
            rows.append(
                {
                    "airport_code": node["airport_code"],
                    "terminal_id": node["terminal_id"],
                    "node_id": node["node_id"],
                    "node_type": node["node_type"],
                    "transport_group": node["transport_group"],
                    "slot_id": slot["slot_id"],
                    "period_type": slot["period_type"],
                    "base_service_capacity_vehicles": node["service_capacity_vehicles_per_15min"],
                    "effective_service_capacity_vehicles": round(float(node["service_capacity_vehicles_per_15min"]) * factor, 3),
                    "storage_capacity_vehicles": node["storage_capacity_vehicles"],
                    "capacity_source_type": "assumed",
                }
            )
    return rows


def build_stid_mapping(queue_node_rows: list[dict[str, object]], processed: Path) -> None:
    for airport_code in sorted({str(row["airport_code"]) for row in queue_node_rows}):
        airport_rows = [row for row in queue_node_rows if row["airport_code"] == airport_code]
        mapping = {
            "date2idx": {date: idx for idx, date in enumerate(sorted({str(row["date"]) for row in airport_rows}))},
            "slot2idx": {str(slot): idx for idx, slot in enumerate(sorted({int(row["slot_id"]) for row in airport_rows}))},
            "node2idx": {node: idx for idx, node in enumerate(sorted({str(row["node_id"]) for row in airport_rows}))},
            "feature_cols": STID_FEATURES,
        }
        (processed / f"stid_mapping_{airport_code.lower()}.json").write_text(
            json.dumps(mapping, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def write_stid_tensors(queue_node_rows: list[dict[str, object]], processed: Path) -> None:
    schema_rows = [
        {"feature_index": idx, "feature_name": feature, "source_type": "synthetic"}
        for idx, feature in enumerate(STID_FEATURES)
    ]
    write_csv(processed / "stid_feature_schema.csv", schema_rows, ["feature_index", "feature_name", "source_type"])
    for airport_code in sorted({str(row["airport_code"]) for row in queue_node_rows}):
        mapping = json.loads((processed / f"stid_mapping_{airport_code.lower()}.json").read_text(encoding="utf-8"))
        tensor = np.zeros(
            (
                len(mapping["date2idx"]),
                len(mapping["slot2idx"]),
                len(mapping["node2idx"]),
                len(STID_FEATURES),
            ),
            dtype=np.float32,
        )
        for row in queue_node_rows:
            if row["airport_code"] != airport_code:
                continue
            d = mapping["date2idx"][str(row["date"])]
            t = mapping["slot2idx"][str(row["slot_id"])]
            n = mapping["node2idx"][str(row["node_id"])]
            for feature_idx, feature in enumerate(STID_FEATURES):
                tensor[d, t, n, feature_idx] = float(row[feature])
        np.save(processed / f"stid_features_{airport_code.lower()}.npy", tensor)


def make_v2_scenarios() -> list[dict[str, object]]:
    rows = [
        ("S0", "baseline", "基准场景", 1.00, 1.00, 1.00, 1.00, 1.00, 1, 96, 0.40),
        ("S1", "arrival_surge_evening", "晚高峰到达旅客增加", 1.25, 1.00, 1.00, 1.00, 1.00, 69, 84, 0.18),
        ("S2", "taxi_ride_hailing_supply_shortage", "出租车与网约车供给下降", 1.00, 0.72, 1.00, 1.00, 1.00, 73, 96, 0.13),
        ("S3", "bus_public_frequency_drop", "机场巴士和公交发车频率下降", 1.00, 1.00, 0.70, 1.00, 1.00, 57, 84, 0.10),
        ("S4", "private_car_parking_pressure", "私家车停车与上客压力上升", 1.08, 1.00, 1.00, 1.35, 1.00, 65, 84, 0.08),
        ("S5", "heavy_rain_capacity_drop", "强降雨导致道路服务能力下降", 1.12, 0.88, 0.90, 1.05, 0.72, 45, 88, 0.07),
        ("S6", "rail_diversion_loss", "轨道交通分流能力下降，部分旅客转向道路", 1.00, 1.10, 1.06, 1.04, 0.92, 65, 96, 0.04),
    ]
    return [
        {
            "scenario_id": scenario_id,
            "scenario_name": name,
            "description": desc,
            "passenger_arrival_multiplier": arrival_mul,
            "taxi_ride_hailing_supply_multiplier": taxi_rh_mul,
            "bus_public_supply_multiplier": bus_mul,
            "private_car_demand_multiplier": private_mul,
            "service_capacity_multiplier": capacity_mul,
            "start_slot_id": start,
            "end_slot_id": end,
            "scenario_probability": prob,
            "scenario_parameter_source_type": "assumed",
        }
        for scenario_id, name, desc, arrival_mul, taxi_rh_mul, bus_mul, private_mul, capacity_mul, start, end, prob in rows
    ]


def validate(
    airports: list[AirportRecord],
    mode_params: list[dict[str, object]],
    passenger_rows: list[dict[str, object]],
    mode_demand_rows: list[dict[str, object]],
    service_rows: list[dict[str, object]],
    queue_rows: list[dict[str, object]],
) -> None:
    for row in mode_params:
        ratio_sum = sum(float(row[f"{mode}_ratio"]) for mode in MODES)
        if abs(ratio_sum - 1.0) > 1e-5:
            raise ValueError(f"Mode ratio sum is not 1 for {row['airport_code']} {row['period_type']}: {ratio_sum}")

    for airport in airports:
        rows = [row for row in passenger_rows if row["airport_code"] == airport.airport_code]
        if len(rows) != SLOTS_PER_DAY:
            raise ValueError(f"{airport.airport_code} has {len(rows)} slots, expected 96")
        actual = sum(int(row["arrival_passengers"]) for row in rows)
        expected = airport_daily_arrivals(airport)
        if abs(actual - expected) / expected >= 0.01:
            raise ValueError(f"{airport.airport_code} daily arrivals mismatch: {actual} vs {expected}")

    for row in mode_demand_rows:
        mode_total = sum(int(row[f"{mode}_passengers"]) for mode in MODES)
        if mode_total != int(row["arrival_passengers"]):
            raise ValueError(f"Mode passenger sum mismatch at {row['airport_code']} slot {row['slot_id']}")

    for row in service_rows:
        for mode in VEHICLE_MODES:
            if float(row[f"{mode}_service_capacity_vehicles"]) < 0 or float(row[f"{mode}_mean_service_time_min"]) < 0:
                raise ValueError(f"Negative service value at {row['airport_code']} slot {row['slot_id']}")

    for row in queue_rows:
        for mode in VEHICLE_MODES:
            if float(row[f"{mode}_queue_length_vehicles"]) < 0:
                raise ValueError(f"Negative queue length at {row['airport_code']} slot {row['slot_id']}")
        if float(row["passenger_wait_time_min"]) < 0 or float(row["driver_wait_time_min"]) < 0:
            raise ValueError(f"Negative wait time at {row['airport_code']} slot {row['slot_id']}")
        if not 0 <= float(row["congestion_index"]) <= 1:
            raise ValueError(f"Congestion index out of range at {row['airport_code']} slot {row['slot_id']}")


def validate_v2(
    group_params: list[dict[str, object]],
    topology_nodes: list[dict[str, object]],
    topology_edges: list[dict[str, object]],
    arrival_90day_rows: list[dict[str, object]],
    rail_rows: list[dict[str, object]],
    queue_node_rows: list[dict[str, object]],
    scenario_rows: list[dict[str, object]],
) -> None:
    for row in group_params:
        if abs(float(row["all_ratio_sum"]) - 1.0) > 1e-5:
            raise ValueError(f"v2 group ratio sum is not 1 for {row['airport_code']} {row['period_type']}")
        if float(row["rail_diversion_ratio"]) <= 0:
            raise ValueError(f"v2 rail diversion ratio must be positive for {row['airport_code']} {row['period_type']}")

    node_ids = {row["node_id"] for row in topology_nodes}
    for edge in topology_edges:
        if edge["from_node"] not in node_ids or edge["to_node"] not in node_ids:
            raise ValueError(f"Topology edge references unknown node: {edge['edge_id']}")
        if edge["transport_group"] == "rail_diversion" and int(edge["is_roadway"]) != 0:
            raise ValueError(f"Rail diversion edge must not be roadway: {edge['edge_id']}")

    if len(arrival_90day_rows) != 90 * SLOTS_PER_DAY * 2:
        raise ValueError(f"Unexpected 90-day arrival row count: {len(arrival_90day_rows)}")

    rail_keys = {(row["date"], row["airport_code"], row["slot_id"]) for row in rail_rows}
    arrival_keys = {(row["date"], row["airport_code"], row["slot_id"]) for row in arrival_90day_rows}
    if rail_keys != arrival_keys:
        raise ValueError("Rail diversion timeseries keys do not match arrival timeseries keys")

    for row in queue_node_rows:
        if row["transport_group"] == "rail_diversion":
            raise ValueError("Rail diversion must not appear in queue_node_level.csv")
        for field in STID_FEATURES:
            if float(row[field]) < 0:
                raise ValueError(f"Negative STID feature {field} at {row['node_id']} {row['date']} slot {row['slot_id']}")
        if not 0 <= float(row["congestion_index"]) <= 1:
            raise ValueError(f"v2 congestion index out of range at {row['node_id']} {row['date']} slot {row['slot_id']}")

    scenario_probability_sum = sum(float(row["scenario_probability"]) for row in scenario_rows)
    if abs(scenario_probability_sum - 1.0) > 1e-8:
        raise ValueError(f"Scenario probability sum is not 1: {scenario_probability_sum}")


def write_metadata(paths: dict[str, Path]) -> None:
    metadata = paths["metadata"]
    (metadata / "data_dictionary.md").write_text(
        """# 数据字典

本数据集以 15 分钟为基本时间粒度，每个机场每天 96 个时段。所有 CSV 均采用 UTF-8 BOM 编码，便于 Excel 直接打开。

## data/processed/airport_basic.csv

- `airport_code`: 机场代码，PVG/HGH。
- `airport_name`, `city`, `airport_tier`: 机场名称、城市和赛题分层。
- `annual_passenger_throughput`: 2024 年旅客吞吐量，单位人次。
- `annual_movements`: 2024 年飞机起降架次。
- `estimated_annual_arrival_passengers`: 按到达/出发各 50% 折算的年到达旅客量。
- `daily_arrival_passengers`: 年到达旅客量除以 365 得到的日均到达旅客量。
- `daily_movements`: 年起降架次除以 365 得到的日均起降架次。

## data/processed/time_slots.csv

- `slot_id`: 1-96 的 15 分钟时段编号。
- `start_time`, `end_time`, `hour`: 时段起止和小时。
- `period_type`: late_night、morning_peak、daytime_offpeak、evening_peak、night。
- `is_night`, `is_peak`: 夜间和高峰标记。
- `arrival_time_weight`: 到达旅客分时权重，所有时段合计约为 1。

## data/processed/passenger_arrival_timeseries.csv

- `arrival_passengers`: 机场-时段到达旅客量，按日均到达旅客量和分时权重生成。

## data/processed/mode_choice_params.csv

- `{mode}_ratio`: 各交通方式选择比例，mode 包括 taxi、ride_hailing、airport_bus、bus、metro、private_car。
- `ratio_sum`: 各方式比例和，校验值必须为 1。

## data/processed/passenger_mode_demand.csv

- `{mode}_passengers`: 机场-时段-交通方式旅客需求量。
- 各方式旅客数逐行相加等于 `arrival_passengers`。

## data/processed/airport_facility_params.csv

- `terminal_count`: 航站楼数量口径。
- `taxi_pickup_bays`, `ride_hailing_pickup_bays`, `private_car_pickup_bays`: 上客泊位数假设。
- `taxi_buffer_capacity`, `ride_hailing_buffer_capacity`: 蓄车/缓冲容量假设。
- `curb_lane_capacity`: 航站楼前道路综合通行能力假设。

## data/processed/service_capacity.csv

- `{mode}_service_capacity_vehicles`: 每 15 分钟可服务车辆数。
- `{mode}_mean_service_time_min`: 由时段长度除以服务车辆数得到的平均单车服务时间指标。

## data/processed/vehicle_supply_timeseries.csv

- `{mode}_demand_vehicles`: 按旅客需求和平均载客量折算的车辆需求。
- `{mode}_supply_vehicles`: 基线车辆供给流。

## data/processed/queue_baseline_simulation.csv

- `{mode}_queue_length_vehicles`: 基线队列长度，单位车。
- `passenger_wait_time_min`: 旅客平均等待时间，单位分钟。
- `driver_wait_time_min`: 司机平均等待时间，单位分钟。
- `congestion_index`: 拥堵指数，范围 0-1。

## data/processed/scenario_perturbation_config.csv

- `scenario_id`, `scenario_name`, `description`: 扰动场景标识。
- `passenger_arrival_multiplier`, `taxi_supply_multiplier`, `ride_hailing_supply_multiplier`, `service_capacity_multiplier`: 场景乘子。
- `start_slot_id`, `end_slot_id`: 扰动生效时段。
- `scenario_probability`: 场景权重，可用于后续鲁棒性评估。

## data/processed/transport_group_params.csv

- `taxi_ride_hailing_ratio`: 出租车和网约车合并后的道路需求比例。
- `bus_public_ratio`: 机场巴士和公交合并后的道路需求比例。
- `private_car_ratio`: 私家车道路需求比例。
- `rail_diversion_ratio`: 轨道交通分流比例，不进入道路拥堵队列。
- `roadway_demand_ratio`: 三类道路交通组比例之和。

## data/processed/passenger_transport_group_demand.csv

- `{group}_passengers`: 三类道路交通组对应旅客量。
- `{group}_vehicles`: 按平均载客量折算的车辆需求。
- `rail_diversion_passengers`: 轨道交通分流旅客量。
- `roadway_passenger_share`: 轨道分流后进入航站楼前道路系统的旅客占比。

## data/processed/traffic_center_nodes.csv

- `terminal_id`: 逻辑航站楼交通中心编号。
- `node_id`, `node_type`: 逻辑拓扑节点编号与类型。
- `transport_group`: 节点服务的交通组。
- `storage_capacity_vehicles`: 蓄车池或停车设施容量。
- `service_capacity_vehicles_per_15min`: 15 分钟服务能力。
- `is_road_congestion_node`: 是否进入道路拥堵建模。

## data/processed/traffic_center_edges.csv

- `from_node`, `to_node`: 有向拓扑边。
- `edge_type`: 边的功能类型。
- `lane_count`, `free_flow_time_min`, `capacity_vehicles_per_15min`: MPC 约束和瓶颈分析用参数。
- `is_roadway`: 是否为道路边；轨道分流边为 0。

## data/processed/passenger_arrival_90days.csv

- `date`, `day_type`, `weather_type`: 90 天面板外部特征。
- `arrival_passengers`: 分机场、分日期、分 15 分钟时段到达旅客量。
- `daily_multiplier`: 日期类型和天气共同形成的日需求乘子。

## data/processed/rail_diversion_timeseries.csv

- `rail_diversion_passengers`: 被轨道交通吸收的旅客量。
- `roadway_passengers_after_diversion`: 轨道分流后仍进入道路系统的旅客量。

## data/processed/queue_node_level.csv

- `terminal_id`, `node_id`, `transport_group`, `sub_mode`: 节点级道路排队状态索引。
- `demand_vehicles`, `supply_vehicles`, `service_capacity_vehicles`: STID/MPC 共用状态和约束输入。
- `queue_length_vehicles`, `passenger_wait_time_min`, `driver_wait_time_min`, `congestion_index`: 节点级拥堵状态。

## data/processed/mpc_state_capacity.csv

- 分节点、分时段的有效服务能力和存储容量，用于 MPC 调度约束。

## data/processed/stid_mapping_*.json 与 stid_features_*.npy

- `stid_mapping_*.json`: STID 的日期、时段、节点索引和特征列顺序。
- `stid_features_*.npy`: 形状为 `[date, slot, node, feature]` 的节点级特征张量。
- `stid_feature_schema.csv`: 张量最后一维的特征解释。

## source_type 字段

每个关键数值字段均带有对应的 `*_source_type` 字段：

- `real`: 直接来自已有真实数据。
- `calculated_from_real`: 由真实数据计算得到。
- `real_adjusted`: 以真实公开参数为基础，为适配时段或机场运行规律做轻微调整。
- `transferred_assumption`: 从 PVG 公开参数迁移到 HGH 的假设。
- `assumed`: 缺少真实观测时设置的建模前假设。
- `synthetic`: 由脚本按规则生成的可复现合成数据。
""",
        encoding="utf-8",
    )
    (metadata / "assumptions.md").write_text(
        """# 假设说明

1. 旅客吞吐量按到达与出发各 50% 拆分，得到日均到达旅客量。
2. 一天划分为 96 个 15 分钟时段；分时到达曲线用早间、午后、晚间和夜间多个峰形叠加生成，并用 `random_seed = 202406` 固定轻微波动。
3. PVG 出租车比例采用公开资料：白天约 15%，夜间约 45%，平均每辆出租车搭载约 1.5 名旅客；晚高峰在白天和夜间之间做过渡调整。
4. HGH 缺少同口径公开出租车比例，第一版按 PVG 规律下调后迁移，标记为 `transferred_assumption`。
5. 网约车、机场巴士、公交、地铁、私家车比例为第一版结构性假设，按时段变化并保证总和为 1。
6. 车辆需求由旅客需求除以平均载客量折算：出租车 1.5 人/车、网约车 1.7 人/车、私家车 1.8 人/车。
7. 上客泊位、缓冲容量、服务能力均为第一版场景化假设，不代表机场官方设施数据。
8. 排队基线是数据构建阶段的状态生成，不是调度模型；仅用于给后续分析提供可计算初始状态。
9. 扰动场景仅定义乘子和生效时段，不在本阶段求解调度方案。
10. 第二版将出租车与网约车合并为 `taxi_ride_hailing` 道路交通组，将机场巴士与公交合并为 `bus_public` 道路交通组，私家车独立为 `private_car` 道路交通组。
11. 轨道交通作为 `rail_diversion` 人流分流处理，只减少进入航站楼前道路系统的旅客量，不参与道路排队、车辆供给或拥堵指数计算。
12. 航站楼交通中心拓扑为逻辑拓扑，用于瓶颈分析、STID 节点状态构造和 MPC 容量约束，不代表官方工程图。
13. 90 天面板数据从 2024-07-01 开始生成，日期类型和天气扰动均为可复现合成特征；真实宏观客流仍来自 2024 年吞吐量。
14. 节点级队列由道路交通组车辆需求、供给系数和节点服务能力递推生成；该基线是调度前状态，不代表调度后的最优结果。
15. STID 张量只读取节点级状态索引和特征，不读取拓扑边；MPC 拓扑表只提供容量和连通约束。两者通过 `queue_node_level.csv` 的节点状态间接耦合。
""",
        encoding="utf-8",
    )
    (metadata / "sources.md").write_text(
        """# 来源说明

## 真实数据

1. `data/data_sources/民用运输机场吞吐量排名.xlsx`
   - 上海/浦东：2024 年旅客吞吐量 76,787,039 人次，起降量 528,074 架次。
   - 杭州/萧山：2024 年旅客吞吐量 48,053,915 人次，起降量 320,269 架次。
2. `data/data_sources/2024年上海浦东机场.xlsx`
   - 与排名表中的浦东机场起降量和旅客吞吐量口径一致，可作为交叉核对。
3. `data/data_sources/2024浦东机场.txt`
   - 记录浦东机场 2024 年运输生产情况。
4. `data/data_sources/2024杭州萧山.txt`
   - 记录杭州萧山机场旅客吞吐量、日均客流和航班起降量摘要。
5. `data/data_sources/浦东机场打车.txt`
   - 公开资料给出：白天约 15% 到达旅客选择出租车，夜间比例接近 45%，每辆车平均搭载旅客约 1.5 名。

## 计算数据

- 年到达旅客量、日均到达旅客量、日均起降架次由真实年量计算得到。
- 车辆需求由各方式旅客需求和平均载客量计算得到。

## 假设与合成数据

- 分时段到达曲线、非出租车交通方式比例、上客区设施参数、车辆供给流、排队状态和扰动场景为第一版可复现合成数据。
- 第二版新增的航站楼逻辑拓扑、三类道路交通组、90 天面板、节点级队列、STID 张量和 MPC 容量表均为可复现合成/计算数据。
- 轨道交通只作为人流分流，不作为道路车辆或道路瓶颈来源。
- 所有合成数据均服务于后续数学建模，不代表机场运营真实记录。
""",
        encoding="utf-8",
    )


def write_method_plan(paths: dict[str, Path]) -> None:
    method_dir = paths["method_v1"]
    (method_dir / "README.md").write_text(
        """# 第二版数据集构建方案

## 目标边界

第二版直接在第一版数据集上扩展，保留 PVG/HGH 的真实宏观口径和 v1 基础 CSV，同时新增 STID 预测模型与 MPC 调度器所需的节点级、面板型和拓扑型数据。本阶段仍只构建数据集，不写入调度求解代码。

研究对象为：

- PVG：上海浦东国际机场，一线城市机场样本。
- HGH：杭州萧山国际机场，准一线城市机场样本。

## v2 核心约定

1. 出租车和网约车合并为 `taxi_ride_hailing` 道路交通组。
2. 机场巴士和公交合并为 `bus_public` 道路交通组。
3. 私家车独立为 `private_car` 道路交通组。
4. 地铁/机场轨道交通作为 `rail_diversion` 人流分流，不进入道路拥堵队列。
5. 航站楼交通中心拓扑是逻辑拓扑，不代表官方工程图。

## 构建流程

1. 从 `data/data_sources/民用运输机场吞吐量排名.xlsx` 读取 PVG 和 HGH 的 2024 年旅客吞吐量、起降架次。
2. 按到达/出发各 50% 估算年到达旅客量，再除以 365 得到日均到达旅客量。
3. 生成 96 个 15 分钟时段及分时到达权重。
4. 将日均到达旅客量分配到 96 个时段，保证机场级日合计误差小于 1%。
5. 按时段交通方式比例生成出租车、网约车、机场巴士、公交、地铁、私家车旅客需求。
6. 将六种方式汇总为三类道路交通组和一类轨道分流，生成 `transport_group_params.csv` 与 `passenger_transport_group_demand.csv`。
7. 构建 PVG_T1、PVG_T2、HGH_T3、HGH_T4 四个逻辑航站楼交通中心拓扑，生成节点表和边表。
8. 生成 90 天 15 分钟粒度面板数据，加入日期类型和天气扰动。
9. 将道路交通组车辆需求分配到航站楼节点，递推生成 `queue_node_level.csv`。
10. 基于节点级状态生成 STID 索引、特征张量和 MPC 容量约束表。
11. 给出 v2 鲁棒性扰动场景配置。

## 数据口径

- PVG 出租车比例使用公开打车资料，白天约 15%，夜间约 45%，平均 1.5 人/车。
- HGH 出租车比例按 PVG 公开规律迁移并下调，标记为 `transferred_assumption`。
- 非出租车方式比例、设施能力、供给流和排队状态均为第一版合成/假设数据，并在 CSV 字段中标注 `source_type`。
- 第二版新增的拓扑、节点级队列、90 天面板、STID 张量和 MPC 容量表均为建模用合成数据，并继续标注 `source_type`。

## 生成命令

```powershell
python scripts/build_dataset.py
```

## 输出目录

- `data/processed/`: CSV 数据表。
- `data/metadata/`: 数据字典、假设说明和来源说明。
- `data/processed/stid_features_*.npy`: STID 节点级特征张量。
""",
        encoding="utf-8",
    )


def write_raw_readme(paths: dict[str, Path]) -> None:
    (paths["raw"] / "README.md").write_text(
        """# raw 数据目录

本仓库已有真实原始数据位于 `data/data_sources/`。为避免重复拷贝和口径混乱，第一版生成脚本直接读取 `data/data_sources/`，本目录保留给后续新增原始数据或清洗前中间件使用。
""",
        encoding="utf-8",
    )


def main() -> None:
    root = project_root()
    paths = ensure_dirs(root)
    source_dir = root / "data" / "data_sources"
    rng = random.Random(RANDOM_SEED)

    airports = load_airports(source_dir)
    airport_basic = make_airport_basic(airports)
    time_slots = make_time_slots(rng)
    passenger_rows = make_passenger_timeseries(airports, time_slots)
    mode_params = make_mode_choice_params(airports)
    mode_demand_rows = make_mode_demand(airports, passenger_rows)
    facility_rows = make_facility_params()
    service_rows = make_service_capacity(passenger_rows)
    supply_rows = make_vehicle_supply(mode_demand_rows, service_rows)
    queue_rows = make_queue_baseline(mode_demand_rows, supply_rows, service_rows)
    group_params = make_transport_group_params(mode_params)
    group_demand_rows = make_transport_group_demand(mode_demand_rows)
    topology_nodes, topology_edges = make_topology_tables()
    arrival_90day_rows = make_passenger_arrival_90days(airports, passenger_rows, rng)
    rail_diversion_rows = make_rail_diversion_timeseries(arrival_90day_rows)
    queue_node_rows = make_queue_node_level(arrival_90day_rows, topology_nodes)
    mpc_capacity_rows = make_mpc_state_capacity(topology_nodes, time_slots)
    scenario_rows = make_v2_scenarios()

    validate(airports, mode_params, passenger_rows, mode_demand_rows, service_rows, queue_rows)
    validate_v2(group_params, topology_nodes, topology_edges, arrival_90day_rows, rail_diversion_rows, queue_node_rows, scenario_rows)

    processed = paths["processed"]
    write_csv(
        processed / "airport_basic.csv",
        airport_basic,
        [
            "airport_code",
            "airport_name",
            "city",
            "airport_tier",
            "annual_passenger_throughput",
            "annual_passenger_throughput_source_type",
            "annual_movements",
            "annual_movements_source_type",
            "estimated_annual_arrival_passengers",
            "estimated_annual_arrival_passengers_source_type",
            "daily_arrival_passengers",
            "daily_arrival_passengers_source_type",
            "daily_movements",
            "daily_movements_source_type",
            "arrival_departure_split_assumption",
            "arrival_departure_split_source_type",
            "passenger_source_note",
            "movement_source_note",
        ],
    )
    write_csv(
        processed / "time_slots.csv",
        time_slots,
        [
            "slot_id",
            "start_time",
            "end_time",
            "hour",
            "period_type",
            "is_night",
            "is_peak",
            "arrival_time_weight",
            "arrival_time_weight_source_type",
        ],
    )
    write_csv(
        processed / "passenger_arrival_timeseries.csv",
        passenger_rows,
        [
            "airport_code",
            "slot_id",
            "start_time",
            "end_time",
            "period_type",
            "arrival_passengers",
            "arrival_passengers_source_type",
            "arrival_time_weight",
            "arrival_time_weight_source_type",
        ],
    )
    mode_param_fields = ["airport_code", "period_type"]
    for mode in MODES:
        mode_param_fields.extend([f"{mode}_ratio", f"{mode}_ratio_source_type"])
    mode_param_fields.extend(["ratio_sum", "ratio_sum_source_type"])
    write_csv(processed / "mode_choice_params.csv", mode_params, mode_param_fields)

    mode_demand_fields = [
        "airport_code",
        "slot_id",
        "start_time",
        "end_time",
        "period_type",
        "arrival_passengers",
        "arrival_passengers_source_type",
    ]
    for mode in MODES:
        mode_demand_fields.extend([f"{mode}_passengers", f"{mode}_passengers_source_type"])
    write_csv(processed / "passenger_mode_demand.csv", mode_demand_rows, mode_demand_fields)

    facility_fields = ["airport_code"]
    for field in [
        "terminal_count",
        "taxi_pickup_bays",
        "ride_hailing_pickup_bays",
        "private_car_pickup_bays",
        "taxi_buffer_capacity",
        "ride_hailing_buffer_capacity",
        "curb_lane_capacity",
    ]:
        facility_fields.extend([field, f"{field}_source_type"])
    write_csv(processed / "airport_facility_params.csv", facility_rows, facility_fields)

    service_fields = ["airport_code", "slot_id", "start_time", "end_time", "period_type"]
    for mode in VEHICLE_MODES:
        service_fields.extend(
            [
                f"{mode}_service_capacity_vehicles",
                f"{mode}_service_capacity_vehicles_source_type",
                f"{mode}_mean_service_time_min",
                f"{mode}_mean_service_time_min_source_type",
            ]
        )
    write_csv(processed / "service_capacity.csv", service_rows, service_fields)

    supply_fields = ["airport_code", "slot_id", "start_time", "end_time", "period_type"]
    for mode in VEHICLE_MODES:
        supply_fields.extend(
            [
                f"{mode}_demand_vehicles",
                f"{mode}_demand_vehicles_source_type",
                f"{mode}_supply_vehicles",
                f"{mode}_supply_vehicles_source_type",
            ]
        )
    write_csv(processed / "vehicle_supply_timeseries.csv", supply_rows, supply_fields)

    queue_fields = ["airport_code", "slot_id", "start_time", "end_time", "period_type"]
    for mode in VEHICLE_MODES:
        queue_fields.extend([f"{mode}_queue_length_vehicles", f"{mode}_queue_length_vehicles_source_type"])
    queue_fields.extend(
        [
            "passenger_wait_time_min",
            "passenger_wait_time_min_source_type",
            "driver_wait_time_min",
            "driver_wait_time_min_source_type",
            "congestion_index",
            "congestion_index_source_type",
        ]
    )
    write_csv(processed / "queue_baseline_simulation.csv", queue_rows, queue_fields)

    write_csv(
        processed / "transport_group_params.csv",
        group_params,
        [
            "airport_code",
            "period_type",
            "taxi_ride_hailing_ratio",
            "bus_public_ratio",
            "private_car_ratio",
            "rail_diversion_ratio",
            "roadway_demand_ratio",
            "all_ratio_sum",
            "grouping_source_type",
            "definition_note",
        ],
    )
    write_csv(
        processed / "passenger_transport_group_demand.csv",
        group_demand_rows,
        [
            "airport_code",
            "slot_id",
            "start_time",
            "end_time",
            "period_type",
            "arrival_passengers",
            "taxi_ride_hailing_passengers",
            "taxi_ride_hailing_vehicles",
            "bus_public_passengers",
            "bus_public_vehicles",
            "private_car_passengers",
            "private_car_vehicles",
            "rail_diversion_passengers",
            "roadway_passengers",
            "roadway_passenger_share",
            "source_type",
        ],
    )
    write_csv(
        processed / "traffic_center_nodes.csv",
        topology_nodes,
        [
            "airport_code",
            "terminal_id",
            "terminal_name",
            "node_id",
            "node_type",
            "transport_group",
            "storage_capacity_vehicles",
            "service_capacity_vehicles_per_15min",
            "is_road_congestion_node",
            "source_type",
        ],
    )
    write_csv(
        processed / "traffic_center_edges.csv",
        topology_edges,
        [
            "airport_code",
            "terminal_id",
            "edge_id",
            "from_node",
            "to_node",
            "edge_type",
            "transport_group",
            "lane_count",
            "free_flow_time_min",
            "capacity_vehicles_per_15min",
            "is_roadway",
            "source_type",
        ],
    )
    write_csv(
        processed / "passenger_arrival_90days.csv",
        arrival_90day_rows,
        [
            "date",
            "day_index",
            "day_type",
            "weather_type",
            "airport_code",
            "slot_id",
            "start_time",
            "end_time",
            "period_type",
            "arrival_passengers",
            "daily_multiplier",
            "source_type",
        ],
    )
    write_csv(
        processed / "rail_diversion_timeseries.csv",
        rail_diversion_rows,
        [
            "date",
            "day_index",
            "day_type",
            "weather_type",
            "airport_code",
            "slot_id",
            "start_time",
            "end_time",
            "period_type",
            "rail_diversion_passengers",
            "rail_diversion_ratio",
            "roadway_passengers_after_diversion",
            "source_type",
        ],
    )
    write_csv(
        processed / "queue_node_level.csv",
        queue_node_rows,
        [
            "date",
            "day_index",
            "day_type",
            "weather_type",
            "airport_code",
            "terminal_id",
            "node_id",
            "node_type",
            "transport_group",
            "sub_mode",
            "slot_id",
            "start_time",
            "end_time",
            "period_type",
            "arrival_passengers",
            "terminal_passenger_share",
            "demand_vehicles",
            "supply_vehicles",
            "service_capacity_vehicles",
            "queue_length_vehicles",
            "passenger_wait_time_min",
            "driver_wait_time_min",
            "congestion_index",
            "source_type",
        ],
    )
    write_csv(
        processed / "mpc_state_capacity.csv",
        mpc_capacity_rows,
        [
            "airport_code",
            "terminal_id",
            "node_id",
            "node_type",
            "transport_group",
            "slot_id",
            "period_type",
            "base_service_capacity_vehicles",
            "effective_service_capacity_vehicles",
            "storage_capacity_vehicles",
            "capacity_source_type",
        ],
    )
    write_csv(
        processed / "scenario_perturbation_config.csv",
        scenario_rows,
        [
            "scenario_id",
            "scenario_name",
            "description",
            "passenger_arrival_multiplier",
            "taxi_ride_hailing_supply_multiplier",
            "bus_public_supply_multiplier",
            "private_car_demand_multiplier",
            "service_capacity_multiplier",
            "start_slot_id",
            "end_slot_id",
            "scenario_probability",
            "scenario_parameter_source_type",
        ],
    )
    build_stid_mapping(queue_node_rows, processed)
    write_stid_tensors(queue_node_rows, processed)
    write_metadata(paths)
    write_method_plan(paths)
    write_raw_readme(paths)

    print("Dataset generated successfully.")
    print(f"random_seed={RANDOM_SEED}")
    print(f"airports={','.join(airport.airport_code for airport in airports)}")
    print(f"processed_dir={processed}")


if __name__ == "__main__":
    main()
