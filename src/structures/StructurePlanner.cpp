// 阶段 1 实现：候选网格落位 + 从锚点生成完整结构计划。
#include "structures/StructurePlanner.h"

#include "kernel/Noise.h"
#include "structures/StructureJigsawAssemble.h"
#include "structures/StructureTemplate.h"

#include <algorithm>

namespace rupina::structures {
namespace {

// —— 具名哈希盐 ——
constexpr uint32_t kAnchorIdSalt     = 2654435761u;   // 结构 id → 哈希盐（黄金比例常量，Knuth 乘法散列）
constexpr uint32_t kAnchorRaritySalt = 0x510e5377u;   // rarity 判定的独立盐
constexpr uint32_t kAnchorOffsetSaltX = 0x9e3779b9u;  // 格内 x 偏移的独立盐
constexpr uint32_t kAnchorOffsetSaltZ = 0x3c6ef372u;  // 格内 z 偏移的独立盐

// rarity → 跳过比例。与 FillPlace 里 ABI 结构用的曲线同源（COMMON 全放，VERY_RARE 只留 4%）。
constexpr double kRaritySkip[kStructRarityCount] = {0.00, 0.55, 0.85, 0.96};

// 同种结构之间至少留的空隙（区块）。2 = 中间至少隔一个干净区块，
// 免得两座跨区块结构的台基（填土/挖空）在相邻区块里贴在一起。
constexpr int kMinChunkGap = 2;

// start_height.uniform 的取样盐（S6）。与锚点/格内偏移的盐互相独立：改这一条只改高度。
// 取值是 murmur3 的 fmix32 常数（混得开即可），盐本身没有业务含义，只要**固定且唯一**。
constexpr uint32_t kStartHeightSalt = 0x85ebca6bu;

} // namespace

int chunkOf(int worldCoord) {
    return worldCoord >= 0 ? worldCoord / kChunkEdge : -((-worldCoord + kChunkEdge - 1) / kChunkEdge);
}

int floorDiv(int value, int divisor) {
    int const d = std::max(1, divisor);
    return value >= 0 ? value / d : -((-value + d - 1) / d);
}

int effectiveSpacingX(StructureSpec const& spec) {
    return std::max({spec.spacing, spec.spanX + kMinChunkGap, 1});
}

int effectiveSpacingZ(StructureSpec const& spec) {
    return std::max({spec.spacing, spec.spanZ + kMinChunkGap, 1});
}

bool resolveAnchor(StructureSpec const& spec, uint64_t seed, int32_t cellX, int32_t cellZ, AnchorSlot& out) {
    int const S   = effectiveSpacingX(spec);
    int const Sz  = effectiveSpacingZ(spec);
    int const P   = std::clamp(int(spec.separation), 0, S - 1);
    int const Pz  = std::clamp(int(spec.separation), 0, Sz - 1);
    uint32_t const salt = uint32_t(spec.id) * kAnchorIdSalt ^ uint32_t(seed);

    int const rarityIdx = std::clamp(int(spec.rarity), 0, kStructRarityCount - 1);
    if (kernel::hashUnit(cellX, cellZ, salt ^ kAnchorRaritySalt) < kRaritySkip[rarityIdx]) return false;

    // 格内偏移：把锚点均匀撒在 [格子起点, 格子起点 + 安全余量) 里
    int const gap  = S - P;
    int const gapZ = Sz - Pz;
    int const scx  = cellX * S + int(kernel::hashUnit(cellX, cellZ, salt ^ kAnchorOffsetSaltX) * double(gap));
    int const scz  = cellZ * Sz + int(kernel::hashUnit(cellX, cellZ, salt ^ kAnchorOffsetSaltZ) * double(gapZ));

    out = AnchorSlot{cellX, cellZ, scx, scz};
    return true;
}

namespace {

// 体素是否落在声明跨度内。生成器写错（越界）时整座结构作废 —— 宁可不放，也不写半截。
bool withinSpan(StructurePlan const& plan, StructureSpec const& spec, StructureAnchor const& anchor) {
    int const maxX = anchor.originX + spec.spanX * kChunkEdge;
    int const maxZ = anchor.originZ + spec.spanZ * kChunkEdge;
    for (int i = 0; i < plan.count(); ++i) {
        PlanVoxel const& v = plan.data()[i];
        if (v.x < anchor.originX || v.x >= maxX) return false;
        if (v.z < anchor.originZ || v.z >= maxZ) return false;
    }
    return true;
}

} // namespace

int resolveStartY(StructureSpec const& spec, uint64_t seed, int32_t cellX, int32_t cellZ, int terrainY) {
    if (!spec.hasStartHeight) return terrainY;   // 没有 start_height：沿用历史行为（锚点列地表）
    int const lo = std::min(spec.startHeightMin, spec.startHeightMax);
    int const hi = std::max(spec.startHeightMin, spec.startHeightMax);
    int       h  = lo;
    if (hi > lo) {
        // uniform：闭区间 [lo,hi] 上取一个整数。hashUnit 返回 [0,1)，乘 (hi-lo+1) 再下取整
        // 正好与 Java 的 randomBetweenInclusive 同分布；越界兜一层只防浮点误差，不改变分布。
        uint32_t const salt = uint32_t(spec.id) ^ kStartHeightSalt ^ uint32_t(seed);
        h = lo + int(kernel::hashUnit(cellX, cellZ, salt) * double(hi - lo + 1));
        h = std::clamp(h, lo, hi);
    }
    // 无投影 = 绝对值（古城 y=-27 就在这一条）；有投影 = 地表 + 偏移（村庄 0 / 小径遗迹 -15）
    if (spec.projection == HeightmapProjection::None) return h;
    return terrainY + h;
}

bool planFromAnchor(StructureSpec const& spec, StructureAnchor const& anchor, StructurePlan& out) {
    out.clear();
    out.setAnchor(anchor.originX, anchor.originZ, anchor.groundY);
    if (spec.spanX <= 0 || spec.spanZ <= 0) return false;
    bool built = false;
    if (spec.templatePrefix) built = buildTemplatePlan(spec, anchor, out);
    else if (spec.jigsawPool) built = buildJigsawPlan(spec, anchor, out);
    else if (spec.build) built = spec.build(anchor, out) == 0;
    if (!built) return false;
    if (out.empty() || out.overflowed()) return false;
    return withinSpan(out, spec, anchor);
}

} // namespace rupina::structures
