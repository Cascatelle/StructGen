# 映射表：Java → Bedrock 方块状态

## 适用范围

StructGen 维护 Java 到 Bedrock 的方块名称和状态转换规则。正式结构生成读取 `BlockMap` 及其数据文件；调试展台使用单独的逐坐标表。两者用途不同，不能互换。

映射表须说明每种源方块和属性如何处理。无法保留的属性应记录原因，不能把替代状态记为精确匹配。离线校验检查状态和模板，不代替 BDS 放置后的回读。

### Java 26.3 调试展台专用表

离线生成的 [`debug26-3-to-bedrock26-60.json`](../build/offline/debug26-3-to-bedrock26-60.json) 不随正式映射部署。该文件 按 Java 原存档坐标记录 24,066 个展品，包含原始状态、官方注册表展开后的属性、目标和证据分类。其状态规则由 StructGen 的 `debug26_mapping.py`、`debug26_direct.py` 及补充模块维护。此表仅用于核对展台样本，不供正式结构生成读取。目标排列出现在 Bedrock 展台，只证明该目标被采样过，不证明跨版视觉一致。跳过、有损投影、待运行时验证必须分别统计，不得用默认态充作精确匹配。

普通床的正式映射保留四个朝向、床头／床尾和占用位。BDS 1.26.60.6 的 134 个普通床样本覆盖这 16 种排列，延后回读一致，六个相邻格均没有另一半床。这能确认方块状态，不能确认客户端会把孤立床块画成半张床。

悬挂告示牌使用目标版展台中 12 种木材一致的排列：顶挂旋转 0–15 原样放入 `ground_sign_direction`，辅助朝向按每四格一组的南、西、北、东编码；侧挂使用同一编号填写两个朝向字段。白杨沿用同族公式，但仍待注册表确认。

Java 普通石头半砖映射到 `normal_stone_slab` / `normal_stone_double_slab`，与平滑石头分开；海带、海草及其变体即使没有 `waterlogged` 字段，也携带隐含水层。上述两组均有基岩回读证据。气泡柱另用 `drag → drag_down`，同样保留隐含水层；两种方向均在展台中，但历史写入后读回空气，静态落块仍未验证成功。

双半砖显式写入 `minecraft:vertical_half=bottom`，依据 108 条 BDS 26.60.6 历史延后回读；橙、黄白杨树叶按同族完整排列写 `persistent_bit` 和 `update_bit=0`，Java `distance` 不映射到 `update_bit`。白杨的同族排列证据不等于该 ID 的实际注册表排列。

当前数据生成 23,651 格，415 格明确不放：380 格火或灵魂火、18 格技术块、12 格动态移动活塞、5 格缺目标证据的 Java 测试块。空盆的展示投影不等于原状态。蘑菇方块按[基岩版纹理预设](https://zh.minecraft.wiki/w/%E8%98%91%E8%8F%87%E6%96%B9%E5%9D%97?variant=zh-cn#1)与本地回读交集选目标：六面完全一致优先，否则选差异面数最少的同名排列，逐面记录差异。同分取较小编号。`targetLayersObserved` 只核对主层和水层；`targetActorEvidence` 单列。`distinctJavaStatesSharingTarget` 和 `unrepresentedJavaProperties` / `unrepresentedJavaPayload` 分别记录多对一与未表达输入，不因注册表待验证而隐藏损失。

## 1. 为什么归 StructGen

| 理由 | 说明 |
|---|---|
| 表是结构数据层的一部分 | StructGen 的职责就是「Java 结构/数据包 → 纯数据的结构计划」，计划的每条方块记录都需要 Java→Bedrock 名字与状态的翻译 |
| 跨子系统资产 | 结构落块（Rupina `StructureNativeApron` / `StructureJigsawPlan`）、数据包/世界导入都读它；放在某个消费者里，第二个使用者就得复制 |
| 表是**证据驱动的数据** | 正确性靠三源取证（世界库/exe/brarchive）+ j2b + 离线验证，不靠引擎 API；与 Rupina 的地形/生成逻辑无关 |
| 单一真相源 | 以前 Rupina `packs/structures/*.json` 既是数据又是发布物，改一处要同步 Python/C++/文档三处 |

不放进 `packs/` 的原因：`packs/structures` 是**模板产物目录**（1,202 个 `.bin` + worldgen），每次转换都会重写。
把人工维护的表混在产物里，`rm -rf packs/structures` 就会连知识一起删掉。

## 2. 目录与解析顺序

```
mods/StructGen/
  data/blockmap/
    blockmap.json          人工：Java 名 → Bedrock 名 + filter/drop/connectors + 老式单方块规则
    state_families.json    人工：30+ 状态族 + global 键规则 + nameOverrides（半砖双砖换名）
    bedrock_states.json    生成：Bedrock 1.26.60 状态空间（world 实测 + exe 串表 + 族并集）
    java_space.json        生成：Java 状态空间（jar 的 blockstates/*.json 提取）
    bedrock_brarchive.json 生成：1.26.50 官方 blocks.brarchive 摘要（名字/block_id/双半砖配对）
    j2b_states.json        生成：转换期写出的 j2b 白名单（运行期第二证据源）
    coverage.json          生成：完整性矩阵（名字/键逐项归属，见 §6）
  tools/blockmap/
    blockmap_rules.py      规则引擎（Python 侧唯一实现，与 C++ BlockMap 逐条同源）
    j2b_adapter.py         McSTools j2b 表适配（名字我们自己的，只用值）
    bedrock_state_space.py 合成 bedrock_states.json（world/exe/family 三源）
    world_palette.py       读世界库 subchunk 调色板（只读）
    brarchive.py           解 `behavior_packs/**/__brarchive/blocks.brarchive`（官方方块定义归档）
    java_space.py          从 Java jar 提取方块状态空间
    complete_names.py      补 nameMap（证据分层，只追加；`--check` 幂等）
    complete_keys.py       补 global 键归属（映射/丢弃 + evidence；`--check` 幂等）
    coverage.py            完整性矩阵（I1/I2/I5）+ 缺口清单
    state_validate.py      离线验证 `.bin` 里的每个状态值
    state_audit.py         对抗审计：每条规则的证据等级
    gen_family_observed.py 把逐方块实测并集写回族规则（生成，不许手填）
    paths.py               路径解析（数据根 / 模板 packs 根 / 证据源）
```

**解析顺序（工具与运行期必须一致）**：

1. 环境变量 `STRUCTGEN_BLOCKMAP_DIR`（测试/CI 用，给了就必须可读，读不到直接报错，不静默回落）；
2. `mods/StructGen/data/blockmap`（工作区形态）；
3. `mods/Rupina/packs/structures`（迁移前的旧布局，**只读**兜底；2026-11-25 起已无映射 JSON）；
4. `packs/structures`（部署形态兜底）。

找不到任何一份 = 映射表不可用 → 消费者按「只写方块名、不写状态」降级（D45 的保守出口），并打一条日志。

C++ 侧多给两个相对候选（`../StructGen/data/blockmap`、`../../mods/StructGen/data/blockmap`），
因为 Rupina 的离线探针习惯在 `mods/Rupina` 下跑。

## 3. 消费者契约

| 消费者 | 读什么 | 怎么读 | 失败时 |
|---|---|---|---|
| `StructGen::BlockMap`（C++） | `blockmap.json` + `state_families.json` | `structures::blockmapDir()` | 结构落块降级（H4：禁用结构、保留地形） |
| `StructGen::ObservedStates`（C++） | `bedrock_states.json` + `j2b_states.json` | 同上 | 只写方块名，不写状态 |
| `tools/nbt2pack.py`（Rupina 的转换器） | 同 C++ | `paths.blockmap_root()` / `paths.pack_root()` | 拒绝转换并报错 |
| `tools/state_validate.py` | 表 + `.bin` | `--root` / `--pack` | 退出码 1 |

C++ 与 Python 的规则**逐条同源**：改 `blockmap_rules.py` 必须同改 `BlockMap.cpp`
（`state_validate.py --families` 与 `nbt_probe` 是两侧的对拍工具）。

## 4. 三源取证（不许单源冒充真相）

| 源 | 工具 | 能证明 | 不能证明 |
|---|---|---|---|
| **world** | `world_palette.py` → `bedrock_state_space.py` | BDS 1.26.60 自己写库的**规范状态键 + 实测值** | 只覆盖世界里出现过的方块 |
| **exe** | `bedrock_state_space.py --exe`（NUL 串表） | 名字/枚举 token **存在性** | 名字↔状态的关联；**串表不全**（连 `stone` / `torch` 都不在），不在表里不构成反证 |
| **brarchive** | `brarchive.py`（1.26.50 官方 `blocks.brarchive`） | 方块 identifier、block_id、archetype（双半砖配对、楼梯 base_block） | 状态键的完整值域 |
| **j2b** | `j2b_adapter.py`（McSTools 表，仓库外） | 1.20 词表下 Java 状态 → Bedrock 状态的**值** | 名字（1.20 已拆分的词表）与 1.21+ 新方块 |
| **java** | `java_space.py`（Java jar `assets/minecraft/blockstates/*.json`） | Java 侧**完整状态键与值域**（转换器输入长什么样） | Bedrock 侧任何东西 |

关键反证（沿用 D44）：BDS 的 `tryGetFromRegistry(name, states)` 对不认识的键**宽容** ——
给错值不会在服务端失败，只会在客户端进服时炸。所以「运行期没报错」永远不能当证据，
唯一出口是 `bedrock_states.json` 的 `observed`（+ `j2b_states.json` 白名单）。

## 5. 规则优先级（固定，与 D44 一致）

1. `blockmap.json` 的 `nameMap`：Java 名 → Bedrock 名（`[name, source]`，source ∈ `world|brarchive|exe|j2b|known|schema|doc`）；
2. `state_families.json` 的 `nameOverrides`：名字随状态变（`*_slab[type=double]` → `*_double_slab`）；
3. `state_families.json` 的 `families[].match`：按名字后缀匹配族，`java` 一条规则表达 `to`/`type`/`map`/`drop`；
4. `blockmap.json` 的 `states`：老式单方块规则（族规则优先）；
5. `state_families.json` 的 `global`：全局键映射/丢弃（`axis→pillar_axis`、`waterlogged→drop` …），
   `waterlogged` / 隐含水层方块的附加层目标由 C++ `BlockMapResult::extra` 返回
   （`minecraft:water[liquid_depth=0]`，供 SGPK 等调用方写第二层）；
   支持 `to`/`type`/`map`/`drop` 与 `evidence`；
6. **观测门 / j2b 门**：写出的每个状态值必须 `observed` 命中，或由 j2b 翻译并在 1.26.60 模型内。

Rupina 读取旧 `.bin` 时，只有 Java 状态特征才会触发状态转换；共享键 `attachment` 仅在值是 Java bell 的 `floor/ceiling/single_wall/double_wall` 时触发。Bedrock bell/grindstone 的 `attachment=standing` 等规范值仍直接交给状态门。

`wall_torch` 和 `repeater` 是旧包里可能残留的两个 Java 名：BDS 日志 `2026-11-24.4.log:395,402` 显示二者均按裸名查询失败，Debug World 26.60 调色板则使用 `torch` 以及 `unpowered_repeater` / `powered_repeater`。转换表分别改用 `torch` 和保守的无电态 `unpowered_repeater`，Rupina 也用同一张表补救既有 `.bin`；不从无状态旧条目猜墙火把朝向或中继器的通电、方向和延迟。墙火把的 j2b 朝向例外按 Java 源名保留。

## 6. 「补全」的判据（验收）

> 补全不是「再补几个方块」，而是**没有静默缺口**：任何一颗 Java 方块、任何一个 Java 状态键，
> 要么有映射，要么有一条带理由的显式丢弃/未映射记录。

| # | 不变量 | 判据 | 工具 |
|---|---|---|---|
| I1 | **名字完备** | `java_space.json` 的 1,170 个方块名，100% 落在 `nameMap` 或 `coverage.json` 的 `unmapped[]`（每条带理由） | `coverage.py` |
| I2 | **键完备** | `java_space.json` 的 74 个状态键，100% 有归属：`family` / `global` / `legacy` / `drop`（带证据串） | `coverage.py` |
| I3 | **目标合法** | 映射结果：名字有证据；状态键 ∈ 模型；值 ∈ domain/observed/j2b；否则被门丢弃并记账 | `state_validate.py` |
| I4 | **产物无回归** | 1,202 个 `.bin`：非法状态 0、未验证状态 0、坐标+方块名 0 变化；`nbt_probe` ALL PASS | `nbt2pack.py` + `nbt_probe` |
| I5 | **单源** | `mods/Rupina/packs/structures/` 不再有映射 JSON；C++ 与工具都从 §2 的顺序加载 | `coverage.py`（`strayPackFiles`） |
| I6 | **可复现** | 提取/合成/补全/覆盖率工具幂等；`--check` 模式零 diff | 各工具 `--check` |

**I3 的口径**：Java 状态空间是「键 × 值域」，组合数是笛卡尔积（很大）；验证器按
**族 × 键 × 值域** 抽样 + 全量 `.bin` 实测两条路，不假装穷举了 10^N 种组合。

## 7. 工具命令

> 所有工具都用 `paths.py` 解析绝对路径，**在哪个 cwd 跑都行**；下面默认 `cd mods/StructGen/tools/blockmap`。

```bash
python java_space.py --jar "E:/SC/versions/26.1.2-Fabric 0.19.2/26.1.2-Fabric 0.19.2.jar"
python world_palette.py --db <工作区>/worlds/RupinaTec/db --out %TEMP%/world-states.json
python bedrock_state_space.py --world %TEMP%/world-states.json
python brarchive.py
STRUCTGEN_J2B=%TEMP%/mcstools_eval/bedrock_blocks_j2b.json python complete_names.py --write
python complete_keys.py --write
python coverage.py                       # 写 data/blockmap/coverage.json，打印缺口
python state_validate.py                 # 默认校验 mods/Rupina/packs/structures 的 .bin
python gen_family_observed.py            # 生成字段，幂等
```

各工具的 `--check`（幂等检查）：`java_space.py --check`、`brarchive.py --check`、`complete_names.py --check`、
`complete_keys.py --check`、`coverage.py --check`。

## 8. 迁移记录（2026-11-25）

从 `mods/Rupina` 迁出到 `mods/StructGen`：

| 原位置 | 新位置 | 处理 |
|---|---|---|
| `mods/Rupina/packs/structures/blockmap.json` | `mods/StructGen/data/blockmap/blockmap.json` | 移动（删除 Rupina 副本） |
| `mods/Rupina/packs/structures/state_families.json` | `mods/StructGen/data/blockmap/state_families.json` | 移动 |
| `mods/Rupina/packs/structures/bedrock_states.json` | `mods/StructGen/data/blockmap/bedrock_states.json` | 移动（生成物） |
| `mods/Rupina/packs/structures/j2b_states.json` | `mods/StructGen/data/blockmap/j2b_states.json` | 移动（生成物） |
| `mods/Rupina/tools/{blockmap_rules,j2b_adapter,bedrock_state_space,world_palette,state_validate,state_audit,gen_family_observed}.py` | `mods/StructGen/tools/blockmap/` | 移动 |
| `mods/Rupina/tools/nbt2pack.py` | 留原处（它是**产物转换器**，不是表） | 改 import/路径 |

Rupina 侧改动（只动加载入口）：`StructGen` 新增 `structures::blockmapDir()`（`BlockmapPaths.{h,cpp}`），
`BlockMap` / `ObservedStates` / `StructureJigsawPlan` / `StructureNativeApron` / `nbt_probe` 改走它；
`nbt2pack.py` 的 sys.path 指向 `mods/StructGen/tools/blockmap`；文档里的路径同步。**不**改结构算法本身。

> 过程备注：本轮曾先把表放到 `mods/Parova`（项目搞错，Parova 是分区并行运行时，不处理方块状态），
> 用户 2026-11-25 当场纠正 → 已整体删除 Parova 侧文件、在 StructGen 落地。Parova 文档（AGENTS/README/DESIGN）
> 逐字还原，不留改痕。

## 9. 未决 / 风险

1. **1.26.60 的完整状态模型拿不到**：本地只有 1.26.50 `blocks.brarchive`（98 个方块定义，且不列状态值域）
   和 166 个世界实测方块（2026-11-23 快照；11-25 同一世界只剩 130）。没有模型的方块，其状态一律不写（D45 的保守出口）——
   这是「宁可没状态」而不是「已补全」。
2. **方块实体状态**（告示牌文本、箱子内容、刷怪笼、旗帜图案）：映射表只覆盖方块状态，NBT 是独立课题。
3. **连接位**（fence/pane/bars/wall 的 `minecraft:connection_*`）：落块路径没有邻居更新，写了也不会自动连；
   当前策略是「默认不连」，与表无关，见 D46 未解决项。
4. **跨版本漂移**：表目标锁 1.26.60.6；换版本必须重跑 §7 全套并用 `coverage.py` 的缺口清单做差异审。
5. **`bedrock_states.json` 依赖世界库快照**：`world_palette.py` 读的是 `worlds/RupinaTec/db` 当前内容；
   重跑 `bedrock_state_space.py` 会**缩小** `observed` 覆盖 —— 重生成前先备份，并在证据里写明世界库状态。

## 10. 验收结果（2026-11-25）

| 判据 | 结果 |
|---|---|
| I1 名字完备 | 1,170 颗 Java 方块：映射 1,162（已有 408 + 新增 759）+ 显式未映射 2 + 丢弃 1 + 结构性 6；**缺口 0**；新增来源 `world 103 / exe 621 / known 31 / j2b 4`，`assumed` = 0 |
| I2 键完备 | 74 个 Java 状态键：`family 24 / global-map 24 / global-drop 25 / legacy 1`；**缺口 0**，每条映射/丢弃带 evidence |
| I3 目标合法 | `state_validate.py`：14,811 个状态值，实测 2,197 + j2b 白名单 12,614，**未验证 0 / 非法 0** |
| I4 产物无回归 | 1,202 个 `.bin`：**1,200 逐字节不变**；`trial_chambers__reward__vault.bin` / `..._ominous_vault.bin` 新增 `ominous`（+3 状态值）；`nbt_probe` ALL PASS |
| I5 单源 | Rupina `packs/structures` 下 4 个 JSON 已删；`coverage.py` 的 `strayPackFiles` 为空 |
| I6 可复现 | `java_space --check` / `brarchive --check` / `complete_names --check` / `complete_keys --check` / `coverage --check` 全幂等 |

**风险单列**（不算失败）：`coverage.json.namesWithout126Evidence` = 5（`bush` / `cocoa` / `sculk` / `tuff` / `cave_air`）。

完整证据：`mods/Rupina/docs/evidence/2026-11-25-mapping-to-structgen.md`。
