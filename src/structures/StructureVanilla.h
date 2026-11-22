#pragma once

// 原版结构定义（S3，2026-11-22）：把 `packs/structures/worldgen.json` 里的

#include "structures/StructureDef.h"

#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace rupina::structures {

// 一条 structure_set（放置规则）与它引用的结构。
struct VanillaSet {
    std::string                              id;          // "minecraft:villages"
    int32_t                                  spacing    = 0;
    int32_t                                  separation = 0;
    int32_t                                  salt       = 0;
    std::vector<std::pair<std::string, int>> items;       // (structure id, weight)
};

// 一条 structure 定义（只留本插件消费的字段）。
struct VanillaStructure {
    std::string         id;          // "minecraft:igloo"
    std::string         type;        // "minecraft:igloo"（决定走单件模板还是拼图）
    std::string         startPool;   // jigsaw 的起始池（S4 用）
    int32_t             size         = 0;   // jigsaw 的递归深度（S4 用）
    // —— jigsaw 装配的另外两条原版字段（S4-⑤）——
    // use_expansion_hack：候选片的装配盒向上扩到"最高可能子片"（村庄靠它让房屋嵌进街道）
    bool                useExpansionHack     = false;
    // max_distance_from_center（格）：任何片离根片的切比雪夫距离上限（村庄 80 / 古城 116）
    int32_t             maxDistanceFromCenter = 80;
    StartHeightRange    startHeight;
    bool                hasStartHeight = false;   // start_height 是否真的出现在数据里（{0,0} 也合法）
    HeightmapProjection projection = HeightmapProjection::None;
};

struct VanillaWorldgen {
    std::vector<VanillaSet>       sets;
    std::vector<VanillaStructure> structures;
    int         setsSeen      = 0;   // worldgen.json 里的结构集总数（含无法铺网格的，如 concentric_rings）
    int         templatePools = 0;   // 只统计（S4 用）
    int         processors    = 0;   // 只统计（S5 用）
    int         skippedSets   = 0;   // 缺 spacing/separation（concentric_rings）→ 本轮的候选网格放不了
    int         issues        = 0;
    std::string source;              // 实际读到的路径（空 = 没读到）
    std::string message;             // 一句话总结（进日志 / 探针）
    bool        loaded = false;
};

// 解析 worldgen.json。文件缺失 / JSON 坏 / 根结构不对 → loaded=false 且 message 说明原因；不抛异常。
VanillaWorldgen loadVanillaWorldgen(std::filesystem::path const& path);

std::string findVanillaWorldgenPath();

char const* vanillaTemplateFamily(std::string_view type);

std::vector<StructureDef> buildVanillaStructureDefs(VanillaWorldgen const& worldgen);

} // namespace rupina::structures
