# 数据字典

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
