#pragma once

// 结构定义（统一内部表示）：三种来源 —— Java 数据包 / Bedrock 行为包 / 内置 catalog.json ——

#include <cstdint>
#include <string>
#include <string_view>

namespace rupina::structures {

// 稀有度档位（取值与 ABI 的 RupinaStructRarity 一致，共用一条跳过曲线）。
// 位置从 StructureCatalog.h 搬来：两种格式都要产出它，放在数据 POD 旁边更合理；
// StructureCatalog.h 之后 include 本文件，旧调用方（planner/probe）无需改动。
enum class StructRarity : int32_t {
    Common   = 0,
    Uncommon = 1,
    Rare     = 2,
    VeryRare = 3,
};

inline constexpr int kStructRarityCount = 4;

// 模板来源。S1 只把"哪来的"记清楚，取值语义由 S2（模板放置）消费。
enum class TemplateKind : uint8_t {
    None        = 0,   // 没有模板（纯数据订阅，或 jigsaw 池尚未解析）
    PackTemplate = 1,  // packs/structures/*.bin（自有 RUPT 格式，S2 用）
    NbtFile     = 2,   // 数据包里的 .nbt（Java data/*/structure/、Bedrock structures/）
    CodeBuilder = 3,   // C++ 生成器（builtin 的三个原生结构，S2 后逐步淘汰）
};

// 起始高度投影（Java project_start_to_heightmap / Bedrock 同名字段）
enum class HeightmapProjection : uint8_t {
    None         = 0,
    WorldSurface = 1,
    OceanFloor   = 2,
};

// 起始高度区间（Java start_height 的 absolute = {n,n}；uniform = {min,max}）
struct StartHeightRange {
    int32_t min = 0;
    int32_t max = 0;
};

// 跨格式统一的结构定义。
//
// 字段来源：
//   id/name             ← catalog.json 的 id/name；数据包没有显示名时 name = id 的路径部分
//   spacing/separation  ← Java structure_set.placement 或 Bedrock structure_sets.placement
//   rarity              ← Java placement.frequency 折算（见 world/StructureCatalog.h 注释）
//   minY/maxY           ← 数据包不提供，取内置默认（落位高度门，历史行为不动）
//   spanX/spanZ         ← 模板尺寸折算（区块数），失败时 1×1
//   allowOnWater        ← 只有内置目录显式声明；数据包默认 false（保守）
//   kind/templatePath   ← 模板能否在包里找到；找到才写 NbtFile + 相对路径
//   builder             ← 仅 CodeBuilder 使用（catalog.json 的 builder 字段）
//   startHeight/projection ← Java start_height / project_start_to_heightmap
//   sourcePack/sourceFormat ← 来源追踪（"java" / "bedrock" / "builtin"）
//   idSalt              ← 锚点哈希盐。0 = 用 id 的稳定哈希；内置三个写入历史值保证逐字节不变
struct StructureDef {
    std::string id;
    std::string name;
    int32_t     spacing    = 32;   // 候选网格间距（区块）
    int32_t     separation = 8;    // 网格内最小间隔（区块）
    StructRarity rarity   = StructRarity::Uncommon;
    int32_t     minY       = 0;    // 允许落位的地基高度范围
    int32_t     maxY       = 512;
    int32_t     spanX      = 1;    // 覆盖区块数（X）
    int32_t     spanZ      = 1;    // 覆盖区块数（Z）
    bool        allowOnWater = false;

    TemplateKind kind = TemplateKind::None;
    std::string  templatePath;     // .bin 或 .nbt 的相对路径（相对包根）
    std::string  builder;          // CodeBuilder 时的生成器名

    // —— jigsaw 拼图结构（S4-⑤）：村庄/前哨/古城/试炼废墟/堡垒/先行者遗迹 ——
    // 与 templatePath 互斥：非空 = 走递归装配（StructureJigsawPlan.cpp），templatePath 必须为空。
    std::string  jigsawPool;              // 起始池（"minecraft:village/plains/town_centers"）
    int32_t      jigsawDepth = 0;         // 原版 size（递归深度；0 = 用装配上限）
    bool         useExpansionHack = false; // 原版 use_expansion_hack
    int32_t      maxDistanceFromCenter = 0; // 原版 max_distance_from_center（格；0 = 不设距离门）

    bool               hasStartHeight = false;
    StartHeightRange   startHeight;
    HeightmapProjection projection = HeightmapProjection::None;

    std::string sourcePack;        // 哪个包提供的（目录名；builtin 时为 "catalog.json"）
    std::string sourceFormat;      // "java" / "bedrock" / "builtin"

    uint32_t idSalt = 0;           // 锚点哈希盐；0 = 由 id 推导
};

// id → 锚点哈希盐（FNV-1a 32）。
//
// 不用 std::hash：它由实现定义，换工具链就会改结构布局。FNV-1a 32 算法固定、
// 跨平台一致；内置三个结构显式写 idSalt（catalog.json），保证"外迁"前后锚点/台基/体素逐字节相同。
inline uint32_t structIdSalt(std::string_view id) {
    constexpr uint32_t kFnvOffset = 2166136261u;   // FNV-1a 32 位初始值
    constexpr uint32_t kFnvPrime  = 16777619u;     // FNV-1a 32 位乘数
    uint32_t           h          = kFnvOffset;
    for (char const ch : id) {
        h ^= static_cast<uint8_t>(ch);
        h *= kFnvPrime;
    }
    return h;
}

// 枚举 ↔ 文本。解析失败返回 false 且不改 out —— 调用方负责记录"期望什么、实际什么"。
inline bool parseStructRarity(std::string_view text, StructRarity& out) {
    if (text == "common") { out = StructRarity::Common; return true; }
    if (text == "uncommon") { out = StructRarity::Uncommon; return true; }
    if (text == "rare") { out = StructRarity::Rare; return true; }
    if (text == "very_rare") { out = StructRarity::VeryRare; return true; }
    return false;
}

inline char const* structRarityName(StructRarity value) {
    switch (value) {
        case StructRarity::Common: return "common";
        case StructRarity::Uncommon: return "uncommon";
        case StructRarity::Rare: return "rare";
        case StructRarity::VeryRare: return "very_rare";
    }
    return "uncommon";
}

inline bool parseHeightmapProjection(std::string_view text, HeightmapProjection& out) {
    if (text == "WORLD_SURFACE_WG" || text == "WORLD_SURFACE" ||
        text == "world_surface_wg" || text == "world_surface") {
        out = HeightmapProjection::WorldSurface;
        return true;
    }
    if (text == "OCEAN_FLOOR_WG" || text == "OCEAN_FLOOR" ||
        text == "ocean_floor_wg" || text == "ocean_floor") {
        out = HeightmapProjection::OceanFloor;
        return true;
    }
    if (text == "none") { out = HeightmapProjection::None; return true; }
    return false;
}

inline char const* heightmapProjectionName(HeightmapProjection value) {
    switch (value) {
        case HeightmapProjection::None: return "none";
        case HeightmapProjection::WorldSurface: return "world_surface";
        case HeightmapProjection::OceanFloor: return "ocean_floor";
    }
    return "none";
}

inline char const* templateKindName(TemplateKind value) {
    switch (value) {
        case TemplateKind::None: return "none";
        case TemplateKind::PackTemplate: return "pack_template";
        case TemplateKind::NbtFile: return "nbt_file";
        case TemplateKind::CodeBuilder: return "code_builder";
    }
    return "none";
}

// 稀有度折算：Java 的 placement.frequency（0..1）→ 档位。
// 阈值来源（docs/internal/STRUCTURES.md §2.2.1 的 3 个 frequency 实例）：
//   0.2（前哨）/ 0.004（矿井）/ 0.01（宝藏）—— 按"每格出现概率"分四档，
//   保证"越稀有 frequency 越小"单调，且没有 frequency 的 19 个 random_spread 落在 Uncommon（默认）。
inline StructRarity rarityFromFrequency(double frequency) {
    if (frequency >= 0.5) return StructRarity::Common;
    if (frequency >= 0.1) return StructRarity::Uncommon;
    if (frequency >= 0.01) return StructRarity::Rare;
    return StructRarity::VeryRare;
}

// 数值校验（任务门限）：spacing ≥ separation > 0，spanX/spanZ ∈ [1,8]，minY < maxY。
// 返回 nullptr = 合法；否则返回中文原因（调用方跳过该条并记录）。
inline char const* validateStructureDef(StructureDef const& def) {
    // 16 区块 = 256 格：原版 jigsaw 结构的 max_distance_from_center 上限 116 格 → 直径 233 格，
    // 需要 15 个区块（村庄 80 格 → 11 个区块）。单件模板族最大 8 区块，这里放宽只为拼图结构。
    constexpr int32_t kMaxSpan = 16;
    if (def.id.empty()) return "id 为空";
    if (def.separation <= 0) return "separation 必须 > 0";
    if (def.spacing < def.separation) return "spacing 必须 ≥ separation";
    if (def.spanX < 1 || def.spanX > kMaxSpan) return "spanX 越界（允许 1..8）";
    if (def.spanZ < 1 || def.spanZ > kMaxSpan) return "spanZ 越界（允许 1..8）";
    if (def.minY >= def.maxY) return "minY 必须 < maxY";
    return nullptr;
}

} // namespace rupina::structures
