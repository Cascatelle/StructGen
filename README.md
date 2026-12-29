# StructGen

StructGen 是 Minecraft 基岩版的 C++ 结构静态库，从 Rupina 的结构模块拆分而来，可以独立接入其他插件。它读取结构定义和模板，提供 Java 到 Bedrock 的方块映射、拼图装配和结构规划。接入方决定如何显示结构投影或写入世界；本库不负责渲染和世界接管。

## 输入和输出

```
输入                                      输出
─────────────────────────────────────    ─────────────────────────
Java 数据包（worldgen/structure_set …）     StructurePlan
Bedrock 行为包（worldgen/structures …）      · 一条条方块记录（坐标 + 方块种类 + 状态）
原版 worldgen.json + .bin 模板              · 覆盖的区块范围
                                            · 待挂的战利品表（坐标 + 表名 + 种子）
```


## 数据格式

模板是一个自定义的二进制格式，不是 NBT。

原因：原版 `.nbt` 是 Java 的大端 NBT，服务端每次读都要解一遍，而且结构模板里大量是 `structure_void`（体积占位）和 `jigsaw`（装配标记）——这两类在放置时都不需要。

所以转换器（不在本仓库）会把 `.nbt` 转成 `.bin`：只留真正要摆的方块、压掉占位方块，并把 jigsaw 连接器单独存一段（装配要用，但不摆进世界）。

格式细节见 `src/structures/NbtPack.cpp` 的注释。

## 作为静态库接入（任何插件）

StructGen 不依赖 Rupina。未设置 `setLogSink` 时，库不输出日志。链接、初始化和线程要求见[接入指南](docs/INTEGRATION.md)。

```lua
includes("<工作区>/mods/StructGen")
target("MyPlugin")
    add_deps("StructGen")
```

```cpp
#include "structgen.h"                      // 伞头；structgen = rupina::structures 别名
structgen::setLogSink(&mySink);             // ① 不装 sink = 本库静默
structgen::setBlockmapDir("<部署>/data/blockmap");   // ② 映射表数据根
```

## 目录

```
src/structgen.h            公共伞头（+ `namespace structgen = rupina::structures`）
src/structures/
  StructureCatalog.h       结构目录的类型声明
  StructureDef.h           统一的结构定义（Java / Bedrock / 内置 三路都折成它）
  StructureVanilla.*       原版 worldgen.json → 结构集 / 模板池 / 处理器
  StructurePackLoader*     Java 数据包 / Bedrock 行为包扫描与解析
  StructureTemplate*       模板索引、读取、摆放、缺失降级
  Nbt*  BlockMap.*         NBT 解析 + 方块名映射
  StructurePlanner.*       候选网格 → 计划
  StructureJigsaw*         拼图：池、连接器、递归装配、碰撞、战利品收集
  StructureSlicer.h        计划 → 按区块切片
  StructureCache.*         计划缓存
  StructureBuilders.*      内置 C++ 生成器（少数几个手写结构用）
  BlockmapPaths.*          映射表数据根的路径解析（mods/StructGen/data/blockmap）
  ReleaseBlockMap.*        按 Java 正式版和 Bedrock 目标版本独立查询的索引
  Log.*                    日志门面（setLogSink；默认静默）
  Hash.h                   确定性哈希（与 Rupina kernel/Noise.h 逐位同源）
  BiomeIds.h               群系 id 表（与 Rupina features/Climate.h 同源，nbt_probe 对拍）
third_party/miniz/         vendored miniz（MIT，库内编译，只留 tinfl）
third_party/chunker/       vendored Chunker Java→Bedrock 表（MIT，仅离线证据；见 docs/MAPPING.md §11）
tools/check_layering.py    分层检查
tools/blockmap/            映射表的规则引擎 / 取证 / 补全 / 离线验证工具（Python）
tests/release_map.cpp      全正式版索引、版本隔离、并发读取与铁轨实测门回归
tools/mcworld_to_structures.py  Bedrock 世界（.mcworld）→ `.bin` 模板 + manifest（测试数据生成器）

data/blockmap/             Java 到 Bedrock 的方块名称和状态映射
docs/MAPPING.md            映射文件、转换规则和校验方法
docs/INTEGRATION.md        静态库接入指南（xmake / 手动链接 / 运行期初始化）
```

## 导出基岩世界模板

`tools/mcworld_to_structures.py` 按 16×16×16 的区段导出 `.bin` 模板。`manifest.json` 记录每个模板对应的区段原点和方块数量。

## 映射表（Java → Bedrock 方块名/状态）

结构计划里的每一条方块记录都要把 Java 名/状态翻译成 BDS 1.26.60 认得的名字与状态。这张表归本库维护
（2026-11-25 从 Rupina `packs/structures` 迁入，见 `docs/MAPPING.md`）：

- 数据：`data/blockmap/`（`blockmap.json` 名字、`state_families.json` 状态族、`bedrock_states.json` 实测空间、
  `java_space.json` Java 状态空间、`j2b_states.json` / `chunker_states.json` 白名单、`coverage.json` 完整性矩阵）；
- 读取顺序：`STRUCTGEN_BLOCKMAP_DIR` → `mods/StructGen/data/blockmap` → 旧 `packs/structures` → `packs/structures`；
  C++ 侧统一走 `structures::blockmapDir()`，Python 侧走 `tools/blockmap/paths.py`（两边同序）；
  数据根带 `profiles.json` 时可用 `STRUCTGEN_PROFILE` / `setBlockmapProfile` 选择 Java/Bedrock 版本档；
- `python tools/blockmap/coverage.py` 检查规则覆盖范围；`python tools/blockmap/state_validate.py` 检查模板状态。离线检查通过不代表所有状态都能无损转换。

### 按源版与目标版查询

`data/blockmap/releases/1.26.60/` 提供 105 个 Java 正式版（1.0–26.4.1）的独立索引，
共 1,275,147 个输入条目（其中 31,089 个是显式默认态别名）。v2 单容器把 35 张唯一表进一步
拆成 2,036 个跨版本共享的方块组，当前容器约 816,580 字节；按块首次查询时解压并缓存该组。
同版注册表独立构建输入域，按目标版本查候选；不借用 1.26.20 表冒充 1.26.60。

```cpp
#include "structgen.h"   // 提供 structgen 别名，并包含全部公共接口
#include "structures/ReleaseBlockMap.h"
std::string error;
auto map = structgen::ReleaseBlockMap::open(
    "mods/StructGen/data/blockmap", "1.14", "1.26.60", error);
if (map) {
    auto row = map->translate("minecraft:rail[shape=north_east]");
    // row.status / row.primary / row.extra / row.shared
}
```

每个实例固定一对版本，不使用进程全局 `setBlockmapProfile`；v2 的首次方块组解压由容器缓存
串行保护，组加载后查询可并发无锁调用。旧 schema1 的 `tables/*.sgmap` 读取路径继续保留。
批量/热路径可使用 `resolveBlock()` 返回的方块句柄、`prefetchBlock()` 预热，以及
`forEachRow()` 顺序访问全部行；`forEachRow()` 不逐行做哈希查询。
未安装的版本和未知输入不会回落到其他档。`candidate` 是目标候选，落块前仍须经过
现有 `ObservedStates` 实测门；当前仅 92 组铁轨状态有 SG 双份 BDS 1.26.60.6 回读证据。
来源、覆盖边界和更新步骤见 [docs/MAPPING.md](docs/MAPPING.md) §13。

## 许可

StructGen 自有代码以 **MIT** 发布（SPDX：`MIT`），正文见 [LICENSE](LICENSE)。

- 第三方代码保留原许可，见 [miniz 许可](third_party/miniz/LICENSE)；
- `data/` 下的映射数据是证据驱动的派生数据，**不纳入 MIT 授权**，
  来源条款需自行评估，详见 [NOTICE](NOTICE)。

SGPK 仓库（`mods/StructGenPack`）继续保持 MIT，且不包含这里的数据。
