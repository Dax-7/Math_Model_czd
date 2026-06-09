# 机场航站楼前交通中心调度优化数据集仓库

本仓库用于数学建模赛题“机场航站楼前交通中心调度优化”的基础数据构建。当前为第二版数据集：在第一版真实宏观口径和基础单日 CSV 上，新增航站楼交通中心逻辑拓扑、三类道路交通组、90 天面板数据、节点级排队状态、STID 输入张量和 MPC 容量约束表。当前阶段只做数据集生成、数据校验和数据说明，不包含调度优化模型或求解代码。

研究对象：

- PVG：上海浦东国际机场
- HGH：杭州萧山国际机场

## 仓库结构

```text
.
+-- data/
|   +-- data_sources/
|   +-- raw/
|   +-- processed/
|   +-- metadata/
+-- method/
|   +-- dataset_build_v1/
|   +-- data_make_method1.md
|   +-- plan.txt
+-- scripts/
|   +-- build_dataset.py
+-- topic/
+-- topic2.md
+-- README.md
```

## 目录说明

### `topic/` 与 `topic2.md`

赛题原始文件和已提取的题目文本。

- `topic2.md`：当前赛题“机场航站楼前交通中心调度优化”的纯文本版本。
- `topic/topic2.docx`：赛题原始 Word 文件。
- `topic/topic1.docx`、`topic/topic3.docx`：其他题目资料。

### `method/`

方案、方法和数据构建说明。

- `method/plan.txt`：后续建模方法的总体思路，主要服务于论文和模型设计。
- `method/data_make_method1.md`：数据集构建参考方案，说明真实数据、合成数据、字段设计、校验规则和扰动场景。
- `method/data_make_method2.md`、`method/data_make_method3`：第二版 STID/MPC 数据构建参考。
- `method/dataset_build_v1/README.md`：第二版基于 v1 的数据集构建方案，记录当前采用的数据口径和生成流程。

### `scripts/`

可复现数据生成脚本。

- `scripts/build_dataset.py`：从 `data/data_sources/` 读取真实数据，生成 `data/processed/` 和 `data/metadata/` 下的文件。
- 脚本固定 `random_seed = 202406`，所有合成数据可复现。
- 脚本使用 `pathlib` 处理路径，不依赖绝对路径。

运行方式：

```powershell
python scripts\build_dataset.py
```

### `data/data_sources/`

已有真实数据来源，脚本直接从该目录读取。当前包括：

- `民用运输机场吞吐量排名.xlsx`
- `2024_全国民用机场统计公报.pdf`
- `2024年上海浦东机场.xlsx`
- `2024浦东机场.txt`
- `2024杭州萧山.txt`
- `浦东机场打车.txt`

这些文件提供两类真实信息：

- PVG 和 HGH 的 2024 年旅客吞吐量、飞机起降架次等宏观数据。
- PVG 公开出租车参数：白天约 15% 到达旅客选择出租车，夜间约 45%，平均每辆出租车约 1.5 名旅客。

### `data/raw/`

预留的原始数据目录。

当前真实原始数据已经放在 `data/data_sources/`，为避免重复拷贝造成口径混乱，第一版脚本不把数据复制到 `raw/`。后续如果新增手工整理表、接口导出数据或清洗前中间数据，可以放入该目录。

### `data/processed/`

脚本生成的可建模 CSV 数据。当前第一版输出：

- `airport_basic.csv`：机场基础信息、年吞吐量、年起降架次、估算日均到达旅客量。
- `time_slots.csv`：一天 96 个 15 分钟时段及分时权重。
- `passenger_arrival_timeseries.csv`：两机场逐 15 分钟到达旅客量。
- `mode_choice_params.csv`：分机场、分时段交通方式选择比例。
- `passenger_mode_demand.csv`：出租车、网约车、机场巴士、公交、地铁、私家车旅客需求。
- `airport_facility_params.csv`：上客区和缓冲区基础设施参数。
- `service_capacity.csv`：出租车、网约车、私家车分时段服务能力。
- `vehicle_supply_timeseries.csv`：车辆需求和车辆供给流。
- `queue_baseline_simulation.csv`：基础排队状态、等待时间和拥堵指数。
- `scenario_perturbation_config.csv`：鲁棒性扰动场景配置。

当前数据规模：

- `time_slots.csv`：96 行。
- 机场-时段型表：PVG 和 HGH 各 96 行，共 192 行。
- `mode_choice_params.csv`：2 个机场 × 5 类时段，共 10 行。
- `passenger_arrival_90days.csv`：2 个机场 × 90 天 × 96 时段，共 17,280 行。
- `queue_node_level.csv`：2 个机场 × 90 天 × 96 时段 × 8 个服务节点，共 138,240 行。
- `traffic_center_nodes.csv`：PVG_T1、PVG_T2、HGH_T3、HGH_T4 四个逻辑交通中心，共 48 个节点。
- `traffic_center_edges.csv`：四个逻辑交通中心的有向边，共 56 条边。
- `scenario_perturbation_config.csv`：7 个 v2 扰动场景。

第二版新增输出：

- `transport_group_params.csv`：三类道路交通组和轨道分流比例。
- `passenger_transport_group_demand.csv`：三类道路交通组旅客和车辆需求。
- `traffic_center_nodes.csv`、`traffic_center_edges.csv`：航站楼交通中心逻辑拓扑。
- `passenger_arrival_90days.csv`：90 天 15 分钟粒度到达客流面板。
- `rail_diversion_timeseries.csv`：轨道交通分流旅客量。
- `queue_node_level.csv`：节点级队列、等待时间和拥堵指数。
- `mpc_state_capacity.csv`：MPC 调度约束用节点服务能力。
- `stid_mapping_pvg.json`、`stid_mapping_hgh.json`：STID 索引映射。
- `stid_features_pvg.npy`、`stid_features_hgh.npy`：STID 特征张量，形状均为 `[90, 96, 8, 7]`。
- `stid_feature_schema.csv`：STID 张量特征维说明。

### `data/metadata/`

数据说明文档。

- `data_dictionary.md`：字段含义、表用途和 `source_type` 解释。
- `assumptions.md`：数据生成假设。
- `sources.md`：真实来源、计算来源和合成来源说明。

## 数据来源类型

每个关键字段都带有对应的 `*_source_type` 字段，主要取值如下：

- `real`：直接来自真实数据。
- `calculated_from_real`：由真实数据计算得到。
- `real_adjusted`：基于真实参数做时段化调整。
- `transferred_assumption`：从 PVG 公开参数迁移到 HGH 的假设。
- `assumed`：缺少真实观测时设置的第一版参数假设。
- `synthetic`：由脚本按规则生成的可复现合成数据。

## 第二版交通组口径

第二版以三类道路交通组构建拥堵瓶颈和调度数据：

- `taxi_ride_hailing`：出租车和网约车，灵活点对点接送，受供给波动影响明显。
- `bus_public`：机场巴士和公交，车辆数少但受班次/泊位约束。
- `private_car`：私家车，进入停车或上客区，调度可控性较低。

轨道交通使用 `rail_diversion` 表示，只做人流分流，不进入道路排队和拥堵指数计算。

## 当前数据集适用范围

当前版本适合：

- 展示两座机场日均到达客流规模差异。
- 构造 15 分钟粒度的交通方式需求。
- 提供车辆供给、服务能力、等待时间、队列长度和拥堵指数的基础样例。
- 为后续拥堵瓶颈分析、调度方案比较和鲁棒性扰动实验提供输入。

当前版本不适合直接作为大样本训练数据。它只有一个基准日、两个机场、96 个时段。如果后续需要做数据驱动预测或统计稳健性更强的实验，应扩展为多日期、多天气、多航班扰动、多场景重复仿真的面板数据。

## 数据校验

`scripts/build_dataset.py` 内置以下校验：

- 各交通方式比例之和必须为 1。
- 每个机场 96 个时段 `arrival_passengers` 之和等于日均到达旅客量。
- 各交通方式旅客数之和等于 `arrival_passengers`。
- 队列长度、等待时间、服务能力不能为负。
- `congestion_index` 必须在 0 到 1 之间。
- 第二版交通组比例加轨道分流比例必须闭合为 1。
- 拓扑边必须引用已存在节点，轨道分流边不得标记为道路边。
- `queue_node_level.csv` 不允许出现 `rail_diversion` 队列。
- STID 特征不得为负，节点级 `congestion_index` 必须在 0 到 1 之间。

## 后续扩展建议

如果当前 192 行机场-时段数据不足，可以在不改变现有目录结构的前提下扩展：

1. 增加 `date` 或 `day_id` 字段，生成 30 天、90 天或 365 天数据。
2. 增加工作日、周末、节假日、暑运、春运等 `date_type`。
3. 增加天气、航班延误、到港航班数、国际/国内到达比例等外部特征。
4. 将 `queue_baseline_simulation.csv` 从机场-时段宽表扩展为机场-时段-上客区类型长表。
5. 增加多次 Monte Carlo 扰动样本，用 `scenario_id` 和 `replicate_id` 区分。

第一版先保持小而清楚，便于审查口径；后续扩展应继续保留真实、计算、迁移假设、合成数据之间的来源标注。
