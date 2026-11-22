#pragma once

// 阶段 1：候选网格 → 锚点 → 完整结构计划。
//
// 锚点、地基高度、结构体素只依赖 (seed, 结构描述符, 格子坐标)，不依赖任何区块是否已加载、
// 也不依赖加载顺序 —— 区块 B 被单独加载时能自己算出"有个结构从 A 延伸过来，且它长这样"。
//

#include "structures/StructureCatalog.h"

#include <cstdint>

namespace rupina::structures {

// 候选网格的一个格子 → 锚点区块。
// 锚点区块 = 结构覆盖矩形的 -X/-Z 角所在区块，结构从它的世界角向 +X/+Z 铺开 spanX×spanZ 个区块。
struct AnchorSlot {
    int32_t cellX  = 0;
    int32_t cellZ  = 0;
    int32_t chunkX = 0;   // 锚点区块坐标
    int32_t chunkZ = 0;
};

// 有效网格间距（区块）。
// 依据（设计问题 1）：结构横跨的区块数必须被间距容下，否则同一个格子里两座结构会重叠。
//   有效间距 = max(声明间距, 跨度 + 同种结构之间至少要留的空隙)。
// 声明的 spacing 是"同种结构之间的中心距"，跨度是刚性占用，两者取大才是真正的安全间距。
int effectiveSpacingX(StructureSpec const& spec);
int effectiveSpacingZ(StructureSpec const& spec);

// 该格子是否放结构；放的话锚点区块是哪个。纯哈希 + 整数运算，无地形、无随机数。
bool resolveAnchor(StructureSpec const& spec, uint64_t seed, int32_t cellX, int32_t cellZ, AnchorSlot& out);

// 阶段 1：从锚点生成完整计划。
// 返回 false = 生成失败、空计划，或体素越出声明跨度（生成器写错时当场拦住，不写半截结构）。
bool planFromAnchor(StructureSpec const& spec, StructureAnchor const& anchor, StructurePlan& out);

// ── 起始高度（S6，2026-11-22）────────────────────────────────────────────────
int resolveStartY(StructureSpec const& spec, uint64_t seed, int32_t cellX, int32_t cellZ, int terrainY);

// 世界坐标 → 区块坐标（向下取整；C++ 的 / 对负数向零取整，不能直接用）
int chunkOf(int worldCoord);
// 整数向下取整除法（格子编号要能取负）
int floorDiv(int value, int divisor);

} // namespace rupina::structures
