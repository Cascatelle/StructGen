#pragma once

// 原生（dll 内置）结构目录：结构描述符 + 生成器查表 + 结构生成器看到的锚点。

#include "structures/StructureDef.h"
#include "structures/StructurePlan.h"

#include <cstdint>
#include <span>

namespace rupina::structures {

// 结构生成器看到的锚点。
//
// groundY 的取法：
//   **只用锚点区块中心列的地形高度，整座结构刚性使用**。
//   不能各切片用各自那列 —— 那会撕裂；也不能用"锚点区块自己的精确列高" ——
//   邻块复算时拿不到，两个区块会得出不同的地基高度。
//   这里的高度由 server 层用纯函数 terrainHeightAt(originX+8, originZ+8) 注入。
struct StructureAnchor {
    int32_t  originX = 0;   // 结构原点：锚点区块的世界坐标角 = chunkX*16
    int32_t  originZ = 0;
    int32_t  groundY = 0;   // 锚点区块中心列的地形高度（刚性，全结构共用）
    uint64_t seed    = 0;   // 世界种子（结构内部细节的哈希来源）
};

// 生成器：把整座结构写进 plan；返回 0 = 成功，非 0 = 放弃本候选
using StructureBuildFn = int (*)(StructureAnchor const&, StructurePlan&);

// 结构描述符。spanX/spanZ = 结构覆盖的区块数（从锚点区块起向 +X/+Z 铺开）。
//
// 与 StructureDef 的关系：StructureDef 是"数据"（可来自 JSON / 数据包），
// StructureSpec 是"规划期视图"（多了一个已解析好的生成器函数指针）。
// 转换只在 world/StructureCatalog.cpp 的发布点做一次。
struct StructureSpec {
    uint32_t        id         = 0;    // 锚点哈希盐（来自 catalog.json 的 idSalt，或 id 的稳定哈希）
    char const*     name       = nullptr;   // 稳定 id 串（"native_tower_cluster"），日志按它检索
    char const*     label      = nullptr;   // 显示名（catalog.json 的 name，如"石塔群"）
    int32_t         spacing    = 32;   // 候选网格间距（区块），会被有效间距抬高（见 planner）
    int32_t         separation = 8;    // 网格内最小间隔（区块）
    StructRarity    rarity     = StructRarity::Uncommon;
    int32_t         minY       = 0;    // 允许落位的地基高度范围
    int32_t         maxY       = 512;
    int32_t         spanX      = 1;    // 覆盖区块数（X）
    int32_t         spanZ      = 1;    // 覆盖区块数（Z）
    StructureBuildFn build     = nullptr;
    bool            allowOnWater = false;

    // 模板族前缀（见上）。nullptr = 走 build 生成器或 jigsaw 池。
    char const*     templatePrefix = nullptr;

    char const*     jigsawPool  = nullptr;
    // 递归深度上限（原版的 size：村庄 6 / 前哨 7 / 试炼废墟 7）。0 = 用装配上限 kAssemblyMaxDepth。
    int32_t         jigsawDepth = 0;
    // 装配参数（S4-⑤，原版 structure 定义的两条字段）：
    //   useExpansionHack     —— 候选片装配盒向上扩到"最高可能子片"（村庄房屋嵌进街道靠它）
    //   maxDistanceFromCenter —— 任何片离根片的切比雪夫距离上限（格；0 = 不设距离门）
    bool            useExpansionHack     = false;
    int32_t         maxDistanceFromCenter = 0;

    bool                hasStartHeight = false;
    int32_t             startHeightMin = 0;   // absolute 时 min == max
    int32_t             startHeightMax = 0;
    HeightmapProjection projection     = HeightmapProjection::None;
};

std::span<StructureSpec const> nativeStructures();

// builder 名 → 生成器。未知名返回 nullptr（调用方跳过该条并记录）。
StructureBuildFn resolveBuilder(char const* name);

int         builderCount();
char const* builderNameAt(int index);

inline constexpr int kTowerClusterTowerCount     = 4;
inline constexpr int kTowerClusterTowerSize      = 7;    // 每座塔 7×7（外缘）
inline constexpr int kTowerClusterTowerAt[4][2]  = {{5, 5}, {21, 5}, {5, 21}, {21, 21}};

// —— 三个内置结构的 id（具名常量，避免魔法数散落）——
inline constexpr uint32_t kSmallRuinId     = 0x53303031u;   // 'S001'
inline constexpr uint32_t kTowerClusterId  = 0x53303032u;   // 'S002'
inline constexpr uint32_t kLongHouseId     = 0x53303033u;   // 'S003'

} // namespace rupina::structures
