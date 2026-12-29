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
    chunker_states.json    生成：Tessera/Chunker 表确认的键值白名单（离线第二证据；见 §11）
    coverage.json          生成：完整性矩阵（名字/键逐项归属，见 §6）
    profiles.json          版本档清单（Java 源版本 / Bedrock 目标版本；默认档指向数据根）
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
    chunker_adapter.py     Tessera/Chunker 映射表读取器（.inc / TSV）
    chunker_import.py      只新增地接入 Chunker 名字与状态证据（--write / --check）
    tessera_export.py      把 SG 的 Chunker 表导出为 Tessera 的 bedrock/<target>/mapping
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

**版本档（`profiles.json`）**：把 Java 源版本 / Bedrock 目标版本拆成两轴；每档的 `root` 指向
自己的目录（默认档 `26.1.2-1.26.60` 指向数据根本身，旧布局兼容）。`STRUCTGEN_PROFILE`（或
C++ `setBlockmapProfile`）选档；Python 工具对显式档缺失报错，运行期 C++ 记日志后回退默认档。
新增档放 `profiles/<java>-<bedrock>/`，不改旧档数据。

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
| **chunker** | `chunker_adapter.py`（Tessera 里的 Chunker 表，MIT，目标 1.26.20） | 1.26.20 词表下 Java 状态 → Bedrock 名字/状态的**值** | 1.26.60 新方块与旧词表（只能逐项核对后当证据，见 §11） |
| **java** | `java_space.py`（Java jar `assets/minecraft/blockstates/*.json`） | Java 侧**完整状态键与值域**（转换器输入长什么样） | Bedrock 侧任何东西 |

关键反证（沿用 D44）：BDS 的 `tryGetFromRegistry(name, states)` 对不认识的键**宽容** ——
给错值不会在服务端失败，只会在客户端进服时炸。所以「运行期没报错」永远不能当证据，
唯一出口是 `bedrock_states.json` 的 `observed`（+ `j2b_states.json` 白名单）。

## 5. 规则优先级（固定，与 D44 一致）

1. `blockmap.json` 的 `nameMap`：Java 名 → Bedrock 名（`[name, source]`，source ∈ `world|brarchive|exe|j2b|chunker|known|schema|doc`）；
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
python chunker_adapter.py --audit
python chunker_import.py --write
python chunker_import.py --check
python tessera_export.py --out <Tessera>/versions/bedrock/1.26.20/mapping.tsv.z --profile .../profile.json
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

## 11. Tessera / Chunker 表接入（2026-12-23）

本库 `third_party/chunker/GeneratedChunkerMappings.inc` 取自 Tessera 1.2.0：Chunker（MIT）的
Java→Bedrock 表，共 34,459 行 / 1,199 个 Java 名 / 1,169 个 Bedrock 目标名，目标版本
**1.26.20**。它可以作为证据源，但不能整体替换本表：

- **名字**：124 个 Java 名的 1.26.20 目标名与 1.26.60 不同（例如 `note_block→noteblock`、
  `cobblestone_stairs→stone_stairs`、`repeater→powered_repeater`），整表导入会回退旧词表；
- **状态**：34,450 个 Java 状态里 18,834 个与当前族/全局规则（实测门之前）产出不同，且 1.26.20 的旧状态键
  不能直接写到 1.26.60；
- **许可**：Chunker 表是 MIT，可作数据来源；Tessera 自身代码是 LGPL-3.0，不复制进 MIT 的 StructGen。

实际接入只做两件事，均由 `tools/blockmap/chunker_import.py` 生成、可 `--check` 幂等核对：

1. **只新增名字**：`nameMap` 追加 33 条（27 条 cinnabar/sulfur 族、1 条
   `potted_poplar_sapling→flower_pot`、5 条旧 Java 别名 `chain/grass/grass_path/sign/wall_sign`），
   目标名必须在 1.26.60 的 world / brarchive / exe 至少一处出现；
2. **只确认已有键值**：`chunker_states.json` 记 19 个方块 / 135 个 `(键, 值)`，要求 Chunker 的目标
   值与当前族规则**产出的同一个键值**一致才放行；`blockmap_rules.py` 把它和 j2b 一样当作
   第二证据（报告里仍计入 `result['j2b']`，转换器写进 `j2b_states.json`，运行期不需要新代码）。

### 仍保留的缺口（不由 Chunker 解决）

- cinnabar/sulfur 楼梯的 `minecraft:corner` 不在 Chunker 表里（它按形状折叠了楼梯），所以
  目前只写 `weirdo_direction` + `upside_down_bit`，形状盖默认值；
- `potent_sulfur_state` 在 Chunker 1.26.20 的目标状态里没有，仍按「无状态」输出；
- `java_space.json` 仍基于 26.1.2 的 jar（1,170 个 Java 方块）；这次新增的 33 个名字在
  `java_space` 之外，不计入 I1 的 1,170 口径。更新到 26.3 jar 会新增 118 个名字和
  `part` / `rotation` 两个全局键，需另做一轮（`debug26-*` 表已有部分目标，状态证据分级
  按 §1 的展台规则处理）。

### 证据与验收

| 检查 | 结果 |
|---|---|
| `chunker_adapter.py --audit` | 1,199 Java 名 / 34,450 状态 / 1,169 目标名，`bedrock=1.26.20` |
| `chunker_import.py --check` | 已接入名字 33 条、白名单 19 方块 / 135 键值，幂等 |
| `coverage.py` / `complete_names.py --check` | 1,170 口径不变，缺口 0 |
| `state_validate.py` | 1,202 个 `.bin` 的 14,811 个状态值：实测 2,197 + j2b 12,614，未验证 0 |
| `check_layering.py` / `test_java_rail_lamp_rules.py` | 通过 |

## 12. Tessera 版本映射的归属（2026-12-23 修正）

Tessera 不再持有 Chunker 表的源头；它的 `versions/bedrock/<target>/mapping.tsv.z` 是
StructGen 的导出产物，由 `tools/blockmap/tessera_export.py` 从本库
`third_party/chunker/GeneratedChunkerMappings.inc` 生成：

```text
python tessera_export.py --out <Tessera>/versions/bedrock/1.26.20/mapping.tsv.z \
    --profile <Tessera>/versions/bedrock/1.26.20/profile.json
```

- 导出器核对表头 `Target Bedrock version`，拒绝把 1.26.20 表标成 1.26.60；
- Tessera 只消费生成的 profile（运行时按 Bedrock 目标选表）；
- Java 包格式/`pack_format` 仍是 Tessera 的 Java 轴，不在这个导出器里；
- 1.26.60 候选表已锁定在 `data/blockmap/candidates/1.26.60.tsv.z`，由 Tessera 1.3.1 的
  Chunker 1.26.60 表（MIT，提交 `2014cb74f8bcf8376df0141b9d88a2552d21ad3a`）派生；
  Tessera 仍可显式复用旧 1.26.20 profile，不能把旧表标成 1.26.60。

## 13. 全正式版翻译索引与维护流程（2026-12-27）

### 来源和实际边界

- 使用 PCL2 CE 2.10.5 x64（`D:\m3\PCL2_CE_x64.exe`，SHA-256
  `493ead8f8b0135a7f8abb31be385c075167c0e0aa93effdf7cd0f37a9824ff49`）的公开单文件下载入口，
  从 Mojang 官方清单 `version_manifest_v2.json`（SHA-256
  `c0109981c28bc3dca2790ebd751521c88d773b998c581f1288fe9ecb1cc093c5`）收集
  **105 个 `type=release`**，范围 Java 1.0 到 26.4.1。原版 JAR 和版本 JSON 放在仓库外
  `artifacts/SG-Java-Vanilla/`，每份校验 Mojang 清单 SHA-1 与大小：105/105，共 1,653,980,281 字节
  （约 1.54 GiB）。另有 160 份锁定参考 JSON（每个现代版本一份 `version.json`、状态域 `blocks.json`、
  方块注册名 `names.json`，以及 1.7–1.13.2 旧数字表），参考文件不进入运行时目录。
- 输入域分三段：
  - **1.14–26.4.1（50 个版本）**：现代官方/社区镜像注册表摘要（`misode/mcmeta` `*-summary` 与
    `*-registries/block`）给出名称及完整属性域，逐版与本版 JAR 的 `version.json` / 方块状态资源
    交叉核对；没有状态域的方块仍保留，不因摘要省略而丢弃。
  - **1.13、1.13.1、1.13.2（3 个版本）**：`PrismarineJS/minecraft-data`（固定修订
    `0472b895985a7be903a86dfd8ce814c1edb8d8d2`）的 1.13 / 1.13.2 状态表，按布尔/整数/枚举展开；
    1.13.1 与 1.13.2 的死珊瑚单独核对，不能沿用 1.13 列表。
  - **1.0–1.12.2（52 个版本）**：没有逐补丁完整注册表。输入是 `pc/common/legacy.json` 的
    `id:meta` → 1.12 扁平名称，再用对应 1.7/1.8/1.9/1.10/1.11/1.12 的 `blocks.json` 和原版 JAR
    语言键限制；1.0–1.6.4 另外按已知新增/重用编号、门位语义和 1.7 属性阈值保守筛选。
    这些是 **family/early-derived 候选**，不是逐补丁精确注册表；没有把握的旧编号/位不产出。
    旧楼梯的邻居角位、1.2 起的门、告示牌、床等依赖邻块的组合标为 `context`，楼梯固定为直形候选。
    1.0/1.1 木门和铁门的两半各自存放方向和开关，按完整的 16 种元数据单独解码。
    拉杆按地面和顶挂（1.3 起）的实际轴向转换；比较器 149 的通电位取自 `meta & 8`。
- **目标侧**：`release_targets.json` 指向锁定的 `candidates/1.26.60.tsv.z`（SHA-256
  `4b44c3a158040ac62fec3c7817b59cda44c90912c96bf401895565d85c10b4e5`），是 Chunker 1.26.60
  的 Java 源名/属性 → Bedrock 名/状态候选。目标表头、源态唯一性、压缩数据 SHA-256 都在读取时核对。
  其中 `"default": "1.26.60"` 是消费者未显式指定目标时的默认档（当前唯一随库目标）；其他目标
  必须安装自己的 `releases/<bedrock>/`，不可回退到 1.26.60。这仍是候选，不是 BDS 回读。

### 当前输出

`release_table.py` 生成的 `data/blockmap/releases/1.26.60/`：

- `index.json`：schema 2，105 个 Java 正式版档，每个有源态域类型、原版客户端哈希、输入条数、统计、
  逻辑表名和 CRC32；顶层记录容器文件名、大小、CRC32 和 SHA-256；
- `mapping.sgmap`：SGBMAP02 单容器（816,580 字节），内含 35 张唯一表、2,036 个跨版本共享方块组；
  每个组独立压缩，只有整组六字段完全一致才复用组 ID；
- `missing.json`：有未映射输入的 14 个版本及方块名/输入条数。

105 个档共 **1,275,147 行**：1,244,058 个实际源态加 31,089 个显式默认态别名。按状态标签：

| 标签 | 条数 | 含义 |
|---|---:|---|
| `candidate` | 1,231,191 | 目标候选命中；可能合并或丢失属性，不能当作精确回读 |
| `rail` | 6,318 | SG 正式铁轨族，主层 92 组已由双份 BDS 1.26.60.6 历史回读核对；按 Java 版本展开后的条数 |
| `unmapped` | 4,196 | 没有对应目标候选，拒绝猜默认态；其中 26.4/26.4.1 的 23 个新方块贡献 4,126 条，其余 70 条是测试方块/实例方块 |
| `context_required` | 1,260 | 依赖邻居或动态状态，静态单格不能决定 |
| `filtered` | 882 | jigsaw/结构方块等不落方块 |
| `dropped` | 211 | air/cave_air 等显式丢弃 |

- `shared`：292,847 个输入与其他输入共用同一对主层/水层；这是“多对一”的输入计数，不等于共享的输入数量减去目标数量，也不自动说明视觉差异。
- `legacyContext`：15,054 个旧版派生输入含 `context` 标记。
- 上述 `candidate` 范围很大，说明可查询覆盖；**不能声称 1,231,191 个候选都已经在 BDS 1.26.60 实测**。当前实测门仍只放行 SG 已有 observed/j2b 证据，铁轨按其 92 组回读放行。

数据生成、校验和查询命令（在仓库根运行；`<archive>` 为仓库外的原版归档）：

```text
python mods/StructGen/tools/blockmap/vanilla_archive.py --pcl "D:/m3/PCL2_CE_x64.exe" \
    --archive artifacts/SG-Java-Vanilla --local-versions "E:/SC/versions" --jobs 4
python mods/StructGen/tools/blockmap/release_sources.py --archive artifacts/SG-Java-Vanilla
# 新增参考条目须先核对来源与许可，再显式 --update-lock（不会静默覆盖已锁定的 SHA-256）
python mods/StructGen/tools/blockmap/release_table.py --archive artifacts/SG-Java-Vanilla --bedrock 1.26.60
python mods/StructGen/tools/blockmap/release_table.py --archive artifacts/SG-Java-Vanilla --bedrock 1.26.60 --check
python mods/StructGen/tools/blockmap/release_query.py --java 1.14 --bedrock 1.26.60 \
    "minecraft:rail[shape=north_east]"
```

`vanilla_archive.py` 只接受已校验的 PCL CE 2.10.5 x64（其他版本须先确认公开下载入口）及 Mojang 官方
文件域名；中断后重复运行会复用已校验文件。`--refresh` 只追加新清单，旧清单保留。归档放在 StructGen
仓库外，不进入运行时部署，也不提交进仓库。全量下载前先检查磁盘余量；工具保留至少 8 GiB。

### 更新步骤

1. 刷新并核验正式版：`vanilla_archive.py ... --refresh`。新版本若只有快照不进入正式档；未来 PCL 或
  下载域名变化要先人工核对，不能静默替换来源。
2. 补齐锁定参考数据：先检查 `release_sources.py` 打印的新 URL/内容，再 `--update-lock`；已锁定的
   文件只要内容变化就拒绝更新，必须显式审查。
3. 更新对应目标规则/候选：新目标在 `release_targets.json` 中保留旧档并添加新档，目标规则不得回写
   旧目标目录；候选的版本表头、SHA-256、布尔/含水归一化都要核对。
4. 生成容器与索引并运行 `--check`；容器先写、`index.json` 最后发布，生成中断不会破坏旧索引。
   默认会清理旧 v1 物理表；需要保留旧表做差分时传 `--keep-v1-tables`。
5. 跑回归：
   - `python mods/StructGen/tools/blockmap/test_releases.py -v`；
   - 构建后运行 `mods/StructGen/build/windows/x64/release/sg_release_test.exe mods/StructGen/data/blockmap`；
     冷启动/首次方块组基准可追加 `--bench`；
   - `coverage.py`、`state_validate.py --check-families`、`rail_evidence.py`、`check_layering.py`；
   - 对比 `missing.json` 以及 `shared` 变化，出现新增未映射或合并变动要逐项检查，不能只看行数。

### 性能与安全验证（2026-12-27，Windows x64 Release，clang-cl）

- C++ 回归遍历 105 个档、1,275,147 行：输出 FNV-1a 摘要与 Python 每档逐行解码的摘要一致；
  检查了旧版误译（1.0 的 `95:0` 不当作染色玻璃、旧 `2:0` 草方块）、1.13/1.14 石头半砖差异、
  含水铁轨边界、重复/非法属性、错误目标/源版不回落、损坏表和两线程分别查询 1.13/1.14 不串档。
- C++ 在同一 92 组铁轨输入上对比旧 `BlockMap::mapStateString` + `renderStateString`（解析并渲染）
  与新索引只查 `lookup`（返回视图）；7 轮交替计时，92,000 次查询的中位耗时分别约 **172.6 ms** 与
  **6.0 ms**（只代表该机器与这些操作，不包含 BDS 落块、网络或其他版本）。
- 用未修补的原始 Tessera 1.3.1 离线 `bake_test`（Release x64，指向 SG 正式表）复验：
  原 3D Default 1.14 包为 352 条规则、46 条铁轨世界规则（原 4 条坡道规则）；不含铁轨的 306 条
  规则输出不变；只含铁轨栈与去掉原包的栈仍为 46 条，输出与仅修 SG 数据时的隔离结果一致。
  这只证明映射数据被 Tessera 正常消费，不能替代客户端落块/渲染验收。

### v2 方块组容器验证（2026-12-28，Windows x64 Release，clang-cl）

- 105 档映射数据由 35 张唯一表进一步拆为 2,036 个跨版本共享方块组；旧 35 张表合计
  4,140,291 字节，新 `mapping.sgmap` 为 816,580 字节（约 5.07 倍更小，包含表/组目录）。
- `sg_release_test data/blockmap --bench`：容器改成二进制 manifest 并按文件偏移读取组后，
  26.3 冷打开约 1.03~1.35 ms；首次小方块组 `minecraft:stone` 约 0.009~0.017 ms，
  `redstone_wire`（1,297 行）约 1.24~1.35 ms；首次两个组后工作集约 7.7 MB。
  `forEachRow` 顺序遍历约 2.2~3.8 ns/行，不再逐行做哈希查询。缓存后的单键查询和全键遍历
  约 60~64 ns / 92~96 ns，较 v1 直接查询
  略慢，换取冷打开、压缩存储和按需内存。
- `resolveBlock` 方块句柄在热运行中约 177~188 ns，对映射直接调用约 217~225 ns；句柄主要供
  palette/批量调用方跳过重复的方块级索引。
- A/B/C 优化后全量测试最终工作集约 21.6~21.8 MB（原 30.7 MB）；排序枚举数组改为映射实例
  私有，关闭实例后释放。
- C++ 105 档逐行摘要、旧 `BlockMap` 全量摘要、Python 11 项回归、原版归档 `--check`
  重建、证据审计、schema1 备份数据的完整兼容回归均通过。`lookup()`/`keyAt()` 在 v2
  首次访问时可能解压失败并抛异常，已不再标记 `noexcept`。

### 许可与再分发

本仓库只保存生成的索引和候选表，不保存原版 JAR、官方参考 JSON。Chunker 候选来自 Tessera 1.3.1
的 `third_party/chunker/GeneratedChunkerMappings.inc`（MIT，Hive Games, 2024，目标 1.26.60，
源提交 `2014cb74f8bcf8376df0141b9d88a2552d21ad3a`）；旧 1.26.20 证据仍来自 SG 的
`third_party/chunker`（MIT，源提交 `f642f8f849bef6adfba67012f49cd8e36abf125d`）。
现代注册表参考来自 `misode/mcmeta`；旧数字表来自 `PrismarineJS/minecraft-data`（固定修订
`0472b895985a7be903a86dfd8ce814c1edb8d8d2`，其 README 标 MIT，同时提示个别第三方数据可能另有条款）。
索引包含由原版数据派生的名称/属性与目标候选，再分发前仍应按 [NOTICE](../NOTICE) 评估 Mojang/上游条款；
本库不声称这些派生数据在 MIT 授权范围内。
