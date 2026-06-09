from __future__ import annotations

import csv
import math
import random
from dataclasses import dataclass
from pathlib import Path

try:
    import openpyxl
except ImportError as exc:  # pragma: no cover
    raise SystemExit("openpyxl is required to read the provided .xlsx source files.") from exc


RANDOM_SEED = 202406
SLOTS_PER_DAY = 96
MINUTES_PER_SLOT = 15
MODES = ["taxi", "ride_hailing", "airport_bus", "bus", "metro", "private_car"]
VEHICLE_MODES = ["taxi", "ride_hailing", "private_car"]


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
- 所有合成数据均服务于后续数学建模，不代表机场运营真实记录。
""",
        encoding="utf-8",
    )


def write_method_plan(paths: dict[str, Path]) -> None:
    method_dir = paths["method_v1"]
    (method_dir / "README.md").write_text(
        """# 第一版数据集构建方案

## 目标边界

本阶段只构建“机场航站楼前交通中心调度优化”后续建模所需基础数据集，不构建调度模型，也不写入任何模型求解代码。

研究对象为：

- PVG：上海浦东国际机场，一线城市机场样本。
- HGH：杭州萧山国际机场，准一线城市机场样本。

## 构建流程

1. 从 `data/data_sources/民用运输机场吞吐量排名.xlsx` 读取 PVG 和 HGH 的 2024 年旅客吞吐量、起降架次。
2. 按到达/出发各 50% 估算年到达旅客量，再除以 365 得到日均到达旅客量。
3. 生成 96 个 15 分钟时段及分时到达权重。
4. 将日均到达旅客量分配到 96 个时段，保证机场级日合计误差小于 1%。
5. 按时段交通方式比例生成出租车、网约车、机场巴士、公交、地铁、私家车旅客需求。
6. 将出租车、网约车、私家车旅客需求折算为车辆需求，并生成车辆供给流。
7. 给出上客区服务能力与基础排队状态。
8. 给出鲁棒性扰动场景配置。

## 数据口径

- PVG 出租车比例使用公开打车资料，白天约 15%，夜间约 45%，平均 1.5 人/车。
- HGH 出租车比例按 PVG 公开规律迁移并下调，标记为 `transferred_assumption`。
- 非出租车方式比例、设施能力、供给流和排队状态均为第一版合成/假设数据，并在 CSV 字段中标注 `source_type`。

## 生成命令

```powershell
python scripts/build_dataset.py
```

## 输出目录

- `data/processed/`: CSV 数据表。
- `data/metadata/`: 数据字典、假设说明和来源说明。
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
    scenario_rows = make_scenarios()

    validate(airports, mode_params, passenger_rows, mode_demand_rows, service_rows, queue_rows)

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
        processed / "scenario_perturbation_config.csv",
        scenario_rows,
        [
            "scenario_id",
            "scenario_name",
            "description",
            "passenger_arrival_multiplier",
            "taxi_supply_multiplier",
            "ride_hailing_supply_multiplier",
            "service_capacity_multiplier",
            "start_slot_id",
            "end_slot_id",
            "scenario_probability",
            "scenario_parameter_source_type",
        ],
    )
    write_metadata(paths)
    write_method_plan(paths)
    write_raw_readme(paths)

    print("Dataset generated successfully.")
    print(f"random_seed={RANDOM_SEED}")
    print(f"airports={','.join(airport.airport_code for airport in airports)}")
    print(f"processed_dir={processed}")


if __name__ == "__main__":
    main()
