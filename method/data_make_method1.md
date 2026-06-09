

题目要求围绕航站楼前交通中心的车辆排队、旅客等待、道路拥堵、驾驶员收益不均进行建模。你给的 plan 里也强调：真实机场微观数据难以获得时，重点是“参数标定合理”，可以用公开统计数据、公开案例和合成时序数据构建实验数据。所以数据集构建应采用：

```text
真实宏观数据 + 浦东公开打车参数 + 可解释规则生成 + 参数标定 + 多场景扰动数据
```

---

# 浦东机场 + 杭州萧山机场数据集构建基础方案

## 1. 数据集定位

本数据集用于“机场航站楼前交通中心调度优化”赛题，服务于以下分析任务：

1. 描述浦东机场和杭州萧山机场的客流与车辆需求差异；
2. 构造分时段到达旅客量、出租车需求、网约车需求、公交/大巴/私家车需求；
3. 构造车辆供给流、蓄车池状态、上客区服务能力；
4. 生成拥堵、排队、等待时间等可用于后续建模的基础数据；
5. 为鲁棒性评估预留扰动场景数据。

数据集不追求完全复刻真实机场，而是构建一套**基于真实统计数据校准的可解释仿真数据集**。

---

## 2. 已有真实数据

目前真实数据包括：

```text
1. 2024 年全国民用运输机场生产统计公报；
2. 2024 年民用运输机场吞吐量排名；
3. 浦东机场、杭州萧山机场旅客吞吐量、起降架次等基础数据；
4. 浦东机场公开打车数据，例如：
   - 白天约 15% 到达旅客选择出租车；
   - 夜间约 45% 到达旅客选择出租车；
   - 平均每辆出租车搭载约 1.5 名旅客；
   - 可用作旅客打车需求和等待时间校准参数。
```

这些真实数据只覆盖宏观客流和部分浦东打车行为，缺少：

```text
1. 两机场逐 15 分钟真实到达旅客量；
2. 杭州萧山机场真实出租车/网约车选择比例；
3. 车辆逐时到达率；
4. 上客区真实服务时间；
5. 蓄车池实时车辆数；
6. 拥堵指数和队列长度。
```

因此需要通过规则化仿真补齐。

---

# 3. 数据集总体结构

建议最终生成以下 10 个文件：

```text
data/
├── raw/
│   ├── airport_2024_stats_raw.xlsx
│   ├── airport_rank_2024_raw.xlsx
│   ├── pvg_taxi_case_raw.txt
│   └── manual_airport_inputs.yaml
│
├── processed/
│   ├── airport_basic.csv
│   ├── airport_facility_params.csv
│   ├── time_slots.csv
│   ├── passenger_arrival_timeseries.csv
│   ├── mode_choice_params.csv
│   ├── passenger_mode_demand.csv
│   ├── vehicle_supply_timeseries.csv
│   ├── service_capacity.csv
│   ├── queue_baseline_simulation.csv
│   └── scenario_perturbation_config.csv
│
└── metadata/
    ├── data_dictionary.md
    ├── assumptions.md
    └── sources.md
```

其中最核心的是：

```text
airport_basic.csv
passenger_arrival_timeseries.csv
mode_choice_params.csv
passenger_mode_demand.csv
vehicle_supply_timeseries.csv
service_capacity.csv
queue_baseline_simulation.csv
scenario_perturbation_config.csv
```

---

# 4. 核心数据表设计

## 4.1 airport_basic.csv

用途：记录两座机场的基础真实数据。

字段：

```csv
airport_code,airport_name,city,city_level,annual_passengers,annual_movements,daily_avg_passengers,daily_avg_movements,estimated_daily_arrival_passengers,data_source,is_real
```

说明：

```text
annual_passengers：年旅客吞吐量，来自真实数据；
annual_movements：年航班起降架次，来自真实数据；
daily_avg_passengers = annual_passengers / 365；
daily_avg_movements = annual_movements / 365；
estimated_daily_arrival_passengers = daily_avg_passengers × 0.5；
is_real：标记该字段是否直接来自真实数据。
```

示例：

```csv
airport_code,airport_name,city,city_level,annual_passengers,annual_movements,daily_avg_passengers,daily_avg_movements,estimated_daily_arrival_passengers,data_source,is_real
PVG,上海浦东国际机场,上海,一线城市,真实值,真实值,计算值,计算值,计算值,2024机场公报/吞吐量排名,annual字段为真实
HGH,杭州萧山国际机场,杭州,准一线城市,真实值,真实值,计算值,计算值,计算值,2024机场公报/吞吐量排名,annual字段为真实
```

---

## 4.2 time_slots.csv

用途：构造一天内 96 个 15 分钟时段。

字段：

```csv
slot_id,start_time,end_time,hour,period_type,is_peak,is_night
```

建议划分：

```text
00:00–05:59：night
06:00–09:59：morning_peak
10:00–16:59：daytime
17:00–21:59：evening_peak
22:00–23:59：night
```

示例：

```csv
slot_id,start_time,end_time,hour,period_type,is_peak,is_night
0,00:00,00:15,0,night,0,1
1,00:15,00:30,0,night,0,1
...
32,08:00,08:15,8,morning_peak,1,0
```

---

## 4.3 passenger_arrival_timeseries.csv

用途：生成两个机场分 15 分钟到达旅客量。

字段：

```csv
airport_code,date_type,slot_id,start_time,end_time,arrival_passengers,arrival_flights,arrival_intensity_factor,is_synthetic,calibration_basis
```

### 生成逻辑

先从真实年数据得到日均到达旅客量：

```text
daily_arrival_passengers = annual_passengers / 365 × 0.5
```

然后用一天 96 个时段的权重分配：

```text
arrival_passengers[t] = daily_arrival_passengers × time_weight[t] × random_noise[t]
```

其中：

```text
sum(time_weight[t]) = 1
random_noise[t] 可设置为 0.9–1.1 之间的随机扰动
```

### 建议时段权重

可以用规则生成一天的客流曲线：

```text
00:00–05:59：低流量，但浦东保留一定夜间国际航班到达；
06:00–09:59：早高峰；
10:00–16:59：平峰；
17:00–21:59：晚高峰；
22:00–23:59：夜间回落，但出租车需求比例上升。
```

机场差异：

```text
PVG：
- 总客流规模更大；
- 国际航班更多；
- 夜间到达占比略高；
- 夜间出租车需求比例显著上升。

HGH：
- 总客流规模低于 PVG；
- 高峰更集中在白天和晚间；
- 夜间流量低于 PVG；
- 交通方式更依赖地铁、网约车、私家车组合。
```

---

## 4.4 mode_choice_params.csv

用途：记录不同机场、不同时段下旅客选择交通方式的比例。

字段：

```csv
airport_code,period_type,taxi_share,ride_hailing_share,airport_bus_share,public_bus_share,metro_share,private_car_share,avg_passengers_per_taxi,avg_passengers_per_ride_hailing,source_type
```

### 浦东机场参数

浦东机场使用真实公开打车数据标定：

```text
白天 taxi_share = 0.15
夜间 taxi_share = 0.45
avg_passengers_per_taxi = 1.5
```

其他方式比例用规则补齐，保证所有 share 之和为 1。

建议设置：

```csv
airport_code,period_type,taxi_share,ride_hailing_share,airport_bus_share,public_bus_share,metro_share,private_car_share,avg_passengers_per_taxi,avg_passengers_per_ride_hailing,source_type
PVG,morning_peak,0.15,0.22,0.08,0.03,0.32,0.20,1.5,1.7,taxi_real_other_assumed
PVG,daytime,0.15,0.20,0.09,0.04,0.34,0.18,1.5,1.7,taxi_real_other_assumed
PVG,evening_peak,0.18,0.23,0.07,0.03,0.29,0.20,1.5,1.7,taxi_adjusted_other_assumed
PVG,night,0.45,0.28,0.03,0.01,0.05,0.18,1.5,1.7,taxi_real_other_assumed
```

### 杭州萧山机场参数

杭州没有真实打车比例，采用“浦东参数迁移 + 城市修正”。

建议：

```text
杭州白天出租车比例略低或接近浦东；
杭州夜间出租车比例低于浦东或接近浦东；
杭州网约车比例略高；
杭州地铁/机场巴士在白天有明显分流。
```

示例：

```csv
airport_code,period_type,taxi_share,ride_hailing_share,airport_bus_share,public_bus_share,metro_share,private_car_share,avg_passengers_per_taxi,avg_passengers_per_ride_hailing,source_type
HGH,morning_peak,0.12,0.28,0.08,0.04,0.30,0.18,1.5,1.7,transferred_assumption
HGH,daytime,0.12,0.26,0.10,0.05,0.31,0.16,1.5,1.7,transferred_assumption
HGH,evening_peak,0.15,0.30,0.08,0.04,0.25,0.18,1.5,1.7,transferred_assumption
HGH,night,0.38,0.32,0.03,0.01,0.06,0.20,1.5,1.7,transferred_assumption
```

---

## 4.5 passenger_mode_demand.csv

用途：根据到达旅客量和出行方式比例，生成各交通方式需求。

字段：

```csv
airport_code,slot_id,start_time,end_time,arrival_passengers,taxi_passengers,ride_hailing_passengers,airport_bus_passengers,public_bus_passengers,metro_passengers,private_car_passengers,taxi_vehicle_demand,ride_hailing_vehicle_demand,private_car_vehicle_demand
```

### 计算公式

```text
taxi_passengers[t] = arrival_passengers[t] × taxi_share[t]

taxi_vehicle_demand[t] = taxi_passengers[t] / avg_passengers_per_taxi

ride_hailing_vehicle_demand[t] = ride_hailing_passengers[t] / avg_passengers_per_ride_hailing

private_car_vehicle_demand[t] = private_car_passengers[t] / avg_passengers_per_private_car
```

建议：

```text
avg_passengers_per_taxi = 1.5
avg_passengers_per_ride_hailing = 1.7
avg_passengers_per_private_car = 2.0
```

所有车辆需求建议向上取整。

---

## 4.6 airport_facility_params.csv

用途：记录两座机场交通中心服务能力参数。

字段：

```csv
airport_code,pickup_area_type,num_pickup_points,num_lanes,storage_pool_capacity,buffer_area_capacity,avg_boarding_time_sec,avg_vehicle_clearance_time_sec,source_type
```

交通方式至少包括：

```text
taxi
ride_hailing
airport_bus
public_bus
private_car
```

示例：

```csv
airport_code,pickup_area_type,num_pickup_points,num_lanes,storage_pool_capacity,buffer_area_capacity,avg_boarding_time_sec,avg_vehicle_clearance_time_sec,source_type
PVG,taxi,12,3,800,120,55,10,assumed_calibrated
PVG,ride_hailing,10,3,500,100,70,15,assumed_calibrated
PVG,private_car,8,2,0,80,80,20,assumed
HGH,taxi,8,2,400,80,60,10,assumed_calibrated
HGH,ride_hailing,8,2,300,70,75,15,assumed
HGH,private_car,6,2,0,60,85,20,assumed
```

注意：这些参数如果没有真实数据，必须标记为 `assumed` 或 `assumed_calibrated`。

---

## 4.7 service_capacity.csv

用途：根据设施参数计算每 15 分钟服务能力。

字段：

```csv
airport_code,pickup_area_type,slot_id,start_time,end_time,num_pickup_points,avg_service_time_sec,service_capacity_vehicles
```

### 计算公式

```text
single_point_capacity_per_slot = 15 × 60 / avg_service_time_sec

service_capacity_vehicles[t] = num_pickup_points × single_point_capacity_per_slot
```

例如：

```text
平均上客服务时间 60 秒；
15 分钟内单个上客点服务能力 = 900 / 60 = 15 辆；
8 个上客点服务能力 = 120 辆/15分钟。
```

---

## 4.8 vehicle_supply_timeseries.csv

用途：生成车辆供给流，包括出租车、网约车、私家车、大巴等。

字段：

```csv
airport_code,slot_id,start_time,end_time,taxi_vehicle_demand,taxi_arrivals,ride_hailing_vehicle_demand,ride_hailing_arrivals,private_car_vehicle_demand,private_car_arrivals,airport_bus_departures,public_bus_departures,supply_scenario
```

### 出租车供给生成

出租车到达量可用需求反推：

```text
taxi_arrivals[t] = taxi_vehicle_demand[t] × supply_factor[t] × noise[t]
```

其中：

```text
supply_factor：
- 供给不足：0.75–0.90
- 基本平衡：0.90–1.10
- 供给充足：1.10–1.25

noise：
- 可用正态扰动或均匀扰动，例如 0.9–1.1
```

浦东可设置：

```text
白天 supply_factor = 0.95–1.10
夜间 supply_factor = 0.75–0.95
```

杭州可设置：

```text
白天 supply_factor = 0.95–1.15
夜间 supply_factor = 0.80–1.00
```

### 网约车供给生成

网约车可设定响应延迟：

```text
ride_hailing_arrivals[t] = ride_hailing_vehicle_demand[t - lag] × response_factor[t] × noise[t]
```

建议：

```text
lag = 1–2 个 15 分钟时段
response_factor = 0.85–1.15
```

### 大巴/公交供给生成

大巴和公交不是连续车辆流，可以用班次生成：

```text
airport_bus_departures[t] = 按时段频率生成
public_bus_departures[t] = 按时段频率生成
```

例如：

```text
高峰：每 10–15 分钟一班；
平峰：每 20–30 分钟一班；
夜间：班次减少或停运。
```

---

## 4.9 queue_baseline_simulation.csv

用途：生成基础排队状态数据，用于后续瓶颈分析和调度前状态对比。

字段：

```csv
airport_code,slot_id,start_time,end_time,pickup_area_type,vehicle_demand,vehicle_arrivals,service_capacity,queue_length_start,queue_length_end,passenger_wait_time_min,driver_wait_time_min,congestion_index,is_synthetic
```

### 基础队列递推

```text
queue_end[t] = max(0, queue_start[t] + vehicle_demand[t] - service_capacity[t])
queue_start[t+1] = queue_end[t]
```

如果考虑车辆供给不足，可以分成两类队列：

```text
旅客队列：需求车辆数 > 可服务车辆数；
司机队列：车辆到达数 > 可进入上客区服务能力。
```

简化版可以先生成一个综合队列：

```text
effective_served[t] = min(vehicle_demand[t], vehicle_arrivals[t], service_capacity[t])

passenger_unserved[t] = max(0, vehicle_demand[t] - effective_served[t])

driver_queued[t] = max(0, vehicle_arrivals[t] - service_capacity[t])
```

### 等待时间估计

```text
passenger_wait_time_min[t] = passenger_queue_length[t] / max(service_capacity_per_minute[t], epsilon)

driver_wait_time_min[t] = driver_queue_length[t] / max(service_capacity_per_minute[t], epsilon)
```

为了避免数值过大，可以做上限截断：

```text
passenger_wait_time_min <= 120
driver_wait_time_min <= 360
```

### 拥堵指数

建议构造 0–1 归一化指标：

```text
congestion_index[t] =
0.4 × normalized_passenger_wait_time
+ 0.3 × normalized_queue_length
+ 0.2 × normalized_driver_wait_time
+ 0.1 × normalized_demand_capacity_ratio
```

其中：

```text
demand_capacity_ratio = vehicle_demand[t] / service_capacity[t]
```

---

## 4.10 scenario_perturbation_config.csv

用途：为后续鲁棒性分析预留不同扰动场景。

字段：

```csv
scenario_id,scenario_name,passenger_multiplier,vehicle_supply_multiplier,service_time_multiplier,capacity_multiplier,flight_delay_minutes,weather_factor,description
```

建议场景：

```csv
scenario_id,scenario_name,passenger_multiplier,vehicle_supply_multiplier,service_time_multiplier,capacity_multiplier,flight_delay_minutes,weather_factor,description
S0,normal,1.00,1.00,1.00,1.00,0,1.00,正常运行
S1,passenger_surge,1.25,1.00,1.00,1.00,0,1.00,旅客突增25%
S2,taxi_shortage,1.00,0.75,1.00,1.00,0,1.00,出租车供给下降25%
S3,bad_weather,1.10,0.85,1.20,0.90,30,0.80,恶劣天气导致航班延误和服务效率下降
S4,lane_blocked,1.00,1.00,1.10,0.70,0,1.00,局部车道封闭
S5,night_peak_delay,1.35,0.80,1.10,0.90,45,0.90,夜间航班集中到达
```

---

# 5. 数据生成流程

Codex 应按以下流程实现。

## Step 1：读取真实机场数据

输入：

```text
2024 全国机场公报；
2024 吞吐量排名；
浦东机场真实数据；
杭州萧山机场真实数据；
浦东机场打车参数。
```

输出：

```text
airport_basic.csv
```

要求：

```text
1. 只提取 PVG 和 HGH；
2. annual_passengers、annual_movements 尽量使用真实值；
3. daily_avg_passengers、daily_avg_movements、estimated_daily_arrival_passengers 由代码计算；
4. 每个字段记录 data_source；
5. 真实字段和生成字段分开标记。
```

---

## Step 2：生成 96 个 15 分钟时段

输出：

```text
time_slots.csv
```

要求：

```text
1. 一天 96 个 slot；
2. 每个 slot 有 start_time、end_time；
3. 标记 morning_peak、daytime、evening_peak、night；
4. 标记 is_peak 和 is_night。
```

---

## Step 3：生成分时段旅客到达数据

输入：

```text
airport_basic.csv
time_slots.csv
```

输出：

```text
passenger_arrival_timeseries.csv
```

要求：

```text
1. 对每个机场生成 96 条数据；
2. arrival_passengers 之和应接近 estimated_daily_arrival_passengers；
3. PVG 夜间权重应高于 HGH；
4. HGH 高峰应相对更集中；
5. 加入轻微随机扰动；
6. 固定 random_seed，保证结果可复现。
```

建议设置：

```text
random_seed = 202406
```

---

## Step 4：生成交通方式选择参数

输入：

```text
浦东机场打车数据；
人工假设参数。
```

输出：

```text
mode_choice_params.csv
```

要求：

```text
1. PVG 的出租车比例使用真实公开参数：
   - daytime/morning_peak：0.15；
   - night：0.45；
2. HGH 使用迁移假设；
3. 每一行所有 share 之和必须等于 1；
4. 每一行标记 source_type：
   - real；
   - real_adjusted；
   - transferred_assumption；
   - assumed。
```

---

## Step 5：生成各交通方式需求

输入：

```text
passenger_arrival_timeseries.csv
mode_choice_params.csv
```

输出：

```text
passenger_mode_demand.csv
```

要求：

```text
1. 按时段匹配 period_type；
2. 计算 taxi_passengers、ride_hailing_passengers 等；
3. 计算 taxi_vehicle_demand、ride_hailing_vehicle_demand、private_car_vehicle_demand；
4. 车辆数向上取整；
5. 检查各方式旅客数之和等于 arrival_passengers。
```

---

## Step 6：生成机场设施与服务能力

输入：

```text
manual_airport_inputs.yaml
```

输出：

```text
airport_facility_params.csv
service_capacity.csv
```

要求：

```text
1. 人工配置 PVG 和 HGH 的上客点数量、车道数、服务时间；
2. 参数必须有 source_type；
3. 计算每 15 分钟服务能力；
4. PVG 的设施规模应大于 HGH；
5. 但 PVG 的需求压力也应更大。
```

---

## Step 7：生成车辆供给数据

输入：

```text
passenger_mode_demand.csv
service_capacity.csv
```

输出：

```text
vehicle_supply_timeseries.csv
```

要求：

```text
1. 根据需求生成出租车、网约车、私家车到达量；
2. 夜间出租车供给相对不足；
3. 高峰期私家车流量更大；
4. 网约车加入 1–2 个 slot 的响应滞后；
5. 加入随机扰动；
6. 固定 random_seed。
```

---

## Step 8：生成基础排队状态

输入：

```text
passenger_mode_demand.csv
vehicle_supply_timeseries.csv
service_capacity.csv
```

输出：

```text
queue_baseline_simulation.csv
```

要求：

```text
1. 对 taxi、ride_hailing、private_car 分别生成排队状态；
2. 每个机场、每个 slot、每种 pickup_area_type 一行；
3. 计算 queue_length_start、queue_length_end；
4. 计算 passenger_wait_time_min；
5. 计算 driver_wait_time_min；
6. 计算 congestion_index；
7. 标记 is_synthetic = 1。
```

---

## Step 9：生成鲁棒性扰动配置

输出：

```text
scenario_perturbation_config.csv
```

要求：

```text
1. 至少 6 个场景；
2. 包括正常、旅客突增、车辆供给不足、恶劣天气、车道封闭、夜间航班延误；
3. 只生成配置，不必在本阶段跑调度模型。
```

---

## Step 10：生成数据说明文档

输出：

```text
metadata/data_dictionary.md
metadata/assumptions.md
metadata/sources.md
```

要求：

```text
data_dictionary.md：
解释每个 CSV 文件和字段含义。

assumptions.md：
解释所有合成数据假设，例如：
- 年吞吐量如何转日均到达量；
- 时间权重如何分配；
- 杭州出租车比例如何迁移；
- 服务时间如何假设；
- 车辆供给如何生成。

sources.md：
记录所有真实数据来源。
```

---

# 6. 数据生成时必须遵守的约束

Codex 实现时必须加入数据检查。

## 6.1 比例约束

```text
每个机场、每个 period_type：
taxi_share + ride_hailing_share + airport_bus_share + public_bus_share + metro_share + private_car_share = 1
```

允许浮点误差：

```text
abs(sum - 1) < 1e-6
```

---

## 6.2 旅客守恒

```text
taxi_passengers
+ ride_hailing_passengers
+ airport_bus_passengers
+ public_bus_passengers
+ metro_passengers
+ private_car_passengers
≈ arrival_passengers
```

---

## 6.3 日到达量守恒

```text
sum(arrival_passengers over 96 slots)
≈ estimated_daily_arrival_passengers
```

允许误差：

```text
小于 1%
```

---

## 6.4 服务能力非负

```text
service_capacity_vehicles > 0
```

---

## 6.5 队列非负

```text
queue_length_start >= 0
queue_length_end >= 0
passenger_wait_time_min >= 0
driver_wait_time_min >= 0
congestion_index between 0 and 1
```

---

## 6.6 数据来源标记

每个关键表必须有以下标记之一：

```text
real
calculated_from_real
real_adjusted
transferred_assumption
assumed
synthetic
```

这个标记非常重要，后面写论文时可以解释数据可信度。

---

# 7. 建议的配置文件 manual_airport_inputs.yaml

Codex 可以先写一个 YAML，让你后续手动改参数。

```yaml
random_seed: 202406
slot_minutes: 15

airports:
  PVG:
    name: "上海浦东国际机场"
    city: "上海"
    city_level: "一线城市"
    night_weight_adjustment: 1.20
    peak_concentration: 1.00
    facility:
      taxi:
        num_pickup_points: 12
        num_lanes: 3
        storage_pool_capacity: 800
        buffer_area_capacity: 120
        avg_boarding_time_sec: 55
      ride_hailing:
        num_pickup_points: 10
        num_lanes: 3
        storage_pool_capacity: 500
        buffer_area_capacity: 100
        avg_boarding_time_sec: 70
      private_car:
        num_pickup_points: 8
        num_lanes: 2
        storage_pool_capacity: 0
        buffer_area_capacity: 80
        avg_boarding_time_sec: 80

  HGH:
    name: "杭州萧山国际机场"
    city: "杭州"
    city_level: "准一线城市"
    night_weight_adjustment: 0.85
    peak_concentration: 1.15
    facility:
      taxi:
        num_pickup_points: 8
        num_lanes: 2
        storage_pool_capacity: 400
        buffer_area_capacity: 80
        avg_boarding_time_sec: 60
      ride_hailing:
        num_pickup_points: 8
        num_lanes: 2
        storage_pool_capacity: 300
        buffer_area_capacity: 70
        avg_boarding_time_sec: 75
      private_car:
        num_pickup_points: 6
        num_lanes: 2
        storage_pool_capacity: 0
        buffer_area_capacity: 60
        avg_boarding_time_sec: 85
```

---

# 8. 给 Codex 的任务描述

你可以直接把下面这段交给 Codex。

```text
请为数学建模赛题“机场航站楼前交通中心调度优化”构建一套基础数据集。研究对象为上海浦东国际机场 PVG 和杭州萧山国际机场 HGH。

当前已有真实数据：
1. 2024 年全国民用运输机场生产统计公报；
2. 2024 年民用运输机场吞吐量排名；
3. 浦东机场、杭州萧山机场的旅客吞吐量、航班起降架次等基础数据；
4. 浦东机场公开打车参数：白天约 15% 到达旅客选择出租车，夜间约 45% 到达旅客选择出租车，平均每辆出租车搭载约 1.5 名旅客。

请不要构建调度模型，只负责生成可供后续建模使用的数据集。

数据集生成目标：
1. 基于真实年吞吐量和起降架次，生成两个机场的一天 96 个 15 分钟时段数据；
2. 生成分时段到达旅客量；
3. 生成各交通方式需求，包括出租车、网约车、机场巴士、公交、地铁、私家车；
4. 生成出租车、网约车、私家车等车辆供给流；
5. 生成上客区服务能力参数；
6. 生成基础排队状态数据，包括队列长度、旅客等待时间、司机等待时间和拥堵指数；
7. 生成鲁棒性扰动场景配置；
8. 输出数据字典、假设说明和来源说明。

请创建如下目录结构：
data/raw/
data/processed/
data/metadata/
scripts/

请输出以下文件：
data/processed/airport_basic.csv
data/processed/time_slots.csv
data/processed/passenger_arrival_timeseries.csv
data/processed/mode_choice_params.csv
data/processed/passenger_mode_demand.csv
data/processed/airport_facility_params.csv
data/processed/service_capacity.csv
data/processed/vehicle_supply_timeseries.csv
data/processed/queue_baseline_simulation.csv
data/processed/scenario_perturbation_config.csv
data/metadata/data_dictionary.md
data/metadata/assumptions.md
data/metadata/sources.md

代码要求：
1. 使用 Python 实现；
2. 固定 random_seed = 202406；
3. 所有合成数据必须可复现；
4. 每个关键字段必须标注 source_type，例如 real、calculated_from_real、real_adjusted、transferred_assumption、assumed、synthetic；
5. 加入数据校验：
   - 各交通方式比例之和必须为 1；
   - 每日 96 个时段 arrival_passengers 之和应接近日均到达旅客量，误差小于 1%；
   - 各方式旅客数之和应等于 arrival_passengers；
   - 队列长度、等待时间、服务能力不能为负；
   - congestion_index 必须在 0 到 1 之间。
6. 生成 README 或 metadata 文档，说明哪些数据是真实数据，哪些是由真实数据计算，哪些是假设生成。
7. 不要硬编码绝对路径，使用 pathlib。
8. 不要把模型优化、MILP、MPC、ST-GNN 等内容写进本阶段代码；这里只做数据构建。
```

---

# 9. 这套数据集的论文表述方式

后面写论文时可以这样描述：

```text
由于机场交通中心的实时排队数据、网约车订单数据和蓄车池调度数据通常不公开，本文采用“公开统计数据 + 案例参数标定 + 规则化仿真”的方式构建实验数据集。首先，基于 2024 年全国民用运输机场生产统计公报和机场吞吐量排名获取浦东机场与杭州萧山机场的年度旅客吞吐量和航班起降架次；其次，将年度数据转化为日均到达旅客量，并依据典型机场到达客流时段分布生成 15 分钟粒度的到达客流序列；再次，利用浦东机场公开出租车案例中的出行方式选择比例和平均载客人数对出租车需求进行标定；最后，对缺失的杭州机场出行比例、车辆供给、上客服务能力和排队状态采用参数迁移与仿真生成，并通过多扰动场景构造鲁棒性分析数据。
```

---

# 10. 最重要的取舍

你现在数据不完整，不能强行说“真实还原机场运行”。正确表述是：

```text
真实数据用于校准总量和关键比例；
合成数据用于补齐时序、车辆流和排队状态；
所有假设显式记录；
后续通过鲁棒性扰动证明方案不依赖单一参数。
```

这就是数学建模比赛里比较稳的数据集构建路线。
