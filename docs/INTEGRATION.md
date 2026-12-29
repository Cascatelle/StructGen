# 接入指南：把 StructGen 当静态库用

面向需要读取模板、显示结构投影或规划结构放置的插件。本库从 Rupina 拆出，接入方不需要安装或链接 Rupina。
> 本库是 **C++ 静态库**（不是 C ABI）：链接方必须与本库用同一工具链/运行库（clang-cl、`/MD`、C++20）。

## 1. 构建

```bash
cd mods/StructGen
XMAKE_STATS=false xmake f -y          # 首次
XMAKE_STATS=false xmake build         # → build/windows/x64/release/StructGen.lib
```

依赖（xmake 自动装）：`fmt 11.2.0`、`nlohmann_json v3.12.0`。miniz（MIT）已 vendored 进本库并在库内编译，
**宿主不需要再编译 miniz.c**。

产物：

| 文件 | 用途 |
|---|---|
| `build/windows/x64/release/StructGen.lib` | 要链接的静态库 |
| `src/` | 公共 include 根（`#include "structures/..."` 或伞头 `structgen.h`） |
| `data/blockmap/` | Java→Bedrock 名字/状态表（**运行期必须部署**，见 §3） |

## 2. 在 xmake 里接入

```lua
-- 宿主项目（例如 mods/MyPlugin/xmake.lua）
includes("<工作区>/mods/StructGen")        -- 路径按你的目录布局改

target("MyPlugin")
    set_kind("shared")
    add_deps("StructGen")                  -- 带出 public includedirs（src/）
    add_packages("levilamina", "nlohmann_json")   -- fmt 由 levilamina 提供
    add_files("src/**.cpp")
```

> 依赖前提：宿主必须能提供 **fmt**（直接 `add_requires("fmt")` + `add_packages("fmt")`，或像 Rupina 一样
> `add_packages("levilamina")`——levilamina 的包定义会带出 fmt 头）与 **nlohmann_json**。本库不重复
> `add_requires`（被 `includes()` 时重复声明会和宿主的包配置打架）。

```cpp
#include "structgen.h"   // 或精确到 "structures/StructurePlan.h"

namespace sg = structgen;    // structgen 是 rupina::structures 的别名
```

> `StructGenTest` 是 **Rupina 测试专用**变体（日志接 Rupina 的测试替身），第三方插件不要链接它。

## 3. 运行期初始化（两件事，缺一不可）

```cpp
#include "structgen.h"

// ① 日志：不装 sink 时本库完全静默（不会写宿主控制台）。
void myLog(structgen::LogLevel level, std::string_view message) noexcept {
    if (level == structgen::LogLevel::Debug) logger.debug("{}", message);
    else                                    logger.info("{}", message);
}
structgen::setLogSink(&myLog);
structgen::setLogSampleEvery(32);          // 日志节流：前 5 条必打，之后每 32 条打一条

// ② 映射表：数据根必须指向部署出去的 data/blockmap（或设环境变量 STRUCTGEN_BLOCKMAP_DIR）。
structgen::setBlockmapDir("mods/MyPlugin/structgen-data/blockmap");
```

不设数据根的兜底顺序：`STRUCTGEN_BLOCKMAP_DIR` → `mods/StructGen/data/blockmap` → `mods/Rupina/packs/structures`
→ `packs/structures`。**一个都找不到时的行为**：结构与模板只写方块名、不写状态（H4 降级，不会崩）。

## 4. 典型调用

```cpp
// 1) 读一份数据包 / 模板目录
std::string message;
auto catalog = structgen::StructureCatalog::loadFromPack("path/to/pack", message);

// 2) 规划某范围内的结构
structgen::StructurePlan plan;
if (!structgen::buildStructurePlan(catalog, chunkPos, plan)) { /* H4：本块不出结构，其余照常 */ }

// 3) 逐条取方块（坐标 + 名字 + 状态），宿主自己决定怎么落块
for (auto const& voxel : plan.voxels) { /* voxel.x/y/z/name/states */ }
```

具体函数签名见 `src/structures/*.h`（每个头文件顶部都有"它解决什么问题"的中文注释）。
宿主只该用 `structures/` 下的公开头；`*Internal.h` 是实现细节，随版本变动。

## 5. 手动接入（不用 xmake 时）

| 项 | 值 |
|---|---|
| include 目录 | `mods/StructGen/src`、`mods/StructGen/third_party/miniz` |
| 链接 | `StructGen.lib` + `fmt.lib` + `nlohmann_json` 头（header-only） |
| 宏 | `NOMINMAX`、`UNICODE`、`_CRT_SECURE_NO_WARNINGS`；miniz 四组宏已在库内编好，宿主不用再定义 |
| 运行库 | `/MD`（与宿主一致，否则链接/堆冲突） |
| 异常 | `/EHa`（与本库构建口径一致） |

## 6. 线程与生命周期

- 本库**不碰世界**（无 `mc/`、无 `ll/` 依赖）：输入是文件/内存数据，输出是纯数据的 `StructurePlan`。
- 内部对映射表/模板索引做懒加载；首次加载是进程内一次（并发调用安全），之后只读。
- `setLogSink` / `setBlockmapDir` 建议在 `Mod::load()` 最前面调用；运行期改 sink 是原子的，但改数据根后旧表不会重载。
- 宿主可以在 worker 线程上跑规划（纯计算），但**落块**必须回主线程（那是宿主的责任，与本库无关）。

## 7. 版本与兼容

- 本库跟随工作区目标版本：BDS 1.26.60.6 / LL 26.60.5；不承诺跨版本 ABI。
- 升级结构层（改 `StructurePlan` 布局、改枚举顺序）必须同步宿主；`BiomeId` 的顺序就是 `biome_tags.json` 的位序号。

## 8. Java 结构元数据

`StructurePlan::containers()` 是最终体素序号到 `PlanContainerTag` 的稀疏映射；按 `plan.data()[index]` 取得旋转后的绝对坐标。该表只记录有表名的方块实体，空表容器需另按实际方块辨认。覆盖或清空体素会清除旧标记；不会在整座拼图的第 24 条处截断。旧 `collectTemplateLoot` 保留调用方容量和固定长度字符串限制。不要拿旧接口替代新计划。

`spawnOverrides` 保存 Java `spawn_overrides` 对象的紧凑 JSON，不指定 Bedrock 登记策略；`spawnOverrideCount` 是键数，不是已登记数。宿主由 `StructureDef` 组装 `StructureSpec` 时必须确保字符串生命周期。SG 不操作世界、创建实体、分发物品或写入刷怪表。使用新增字段时必须同时重新编译静态库和宿主。

## 9. 按源版与目标版翻译（独立接口）

旧 `BlockMap` 与 `setBlockmapProfile` 保持原样。新增的 `structures/ReleaseBlockMap.h` 不依赖全局选档：

```cpp
#include "structgen.h"
#include "structures/ReleaseBlockMap.h"

std::string error;
auto map = structgen::ReleaseBlockMap::open(
    "mods/MyPlugin/structgen-data/blockmap", "1.14", "1.26.60", error);
if (!map) { /* 记录 error，本表不可用；不要回退到其他目标版本 */ }
auto row = map->translate("rail[waterlogged=true,shape=north_east]");
// row.primary = "minecraft:rail[rail_direction=9]"
// row.extra   = "minecraft:water[liquid_depth=0]"
// row.status = ReleaseStatus::Rail；row.origin = Explicit；row.shared = false
```

- `open` 的 `root` 指向 `data/blockmap`，v2 需要部署 `releases/<bedrock>/index.json` 和索引引用的
  `mapping.sgmap`；旧 schema1 数据仍按 `index.json` 引用的 `tables/*.sgmap` 读取。运行期不需要
  Java JAR 或注册表归档。缺少版本、写错索引或文件损坏都返回空。
- `java` 是完整正式版 ID（如 `1.14`、`26.1.2`），`bedrock` 必须是完整三段目标版本（当前 `1.26.60`）。
  不提供范围匹配、最近版本或旧目标回退。
- `translate` 接受省略 `minecraft:`、属性乱序的命名状态，或早期版本的 `id:meta`；`lookup` 只查规范键。
  v1 查询无分配、无锁；v2 首次访问一个方块组时会解压并缓存该组，失败可能抛异常，之后同组查询无锁。
  `keyAt(index)` 按索引内字典序枚举，越界返回空串；v2 首次枚举会加载当前版本全部方块组。
- 热路径和批量转换可使用以下新增入口：
  - `resolveBlock("minecraft:oak_stairs")` 返回 `BlockHandle`；对同一方块的多个状态直接调用
    `handle.translate(states)`，不再重复查找方块组。句柄持有映射数据，销毁 map 后仍有效到句柄销毁。
  - `prefetchBlock(name)` 在并发读取前预热一个方块组。
  - `forEachRow(visitor, context)` 按规范键字典序访问全部行，v2 不逐行做哈希查询。
  - `translateBatch(states, out)` 批量翻译；`out` 必须与输入等长。
  v2 的 `resolveBlock`/`prefetchBlock`/`forEachRow` 可能因首次读取或校验失败抛异常；
  `forEachRow` 和非空 visitor 必须成对传入。
- 返回值中的 `string_view` 指向实例拥有的缓冲区，只有持有该实例时有效。复制后仍需保存至少持有或复制字符串。
  查询是只读的，可以并发调用；不同调用方的实例互不影响。
- `ReleaseStatus::Candidate` 表示有目标候选，不等于已由 BDS 回读。`Unmapped` / `ContextRequired` /
  `UnknownInput` 必须由调用方保守处理；写世界之前仍需使用 `ObservedStates` 实测门。目前只有
  `Rail` 的 92 组铁轨主层/水层组合由 SG 的两份 BDS 1.26.60.6 回读证据覆盖。
- `shared` 表示同版本另一个输入得到同一对主层/水层（水层也算），计数范围是输入条目；它不表示视觉无损。

部署示例（仅复制运行期需要的目录）：

```text
data/blockmap/
  blockmap.json
  state_families.json
  bedrock_states.json
  j2b_states.json
  releases/1.26.60/index.json
  releases/1.26.60/mapping.sgmap
```

映射生成、证据来源与更新流程见 [MAPPING.md](MAPPING.md) §13。
