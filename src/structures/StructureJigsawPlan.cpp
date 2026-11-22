// 拼图第四步（S4-④）：装配结果 → **一个大计划**（落块的直接输入）。
//
// 一个大计划而不是每片一个计划：台基（server/StructureNativeApron.cpp）按计划的承重列垫土/挖空，
// 36 片各算一遍会把同一列垫/挖多次 —— 谁先谁后决定最终高度（"台基打架"）；一个大计划一次算完、
// 按整体包围盒铺，不存在顺序问题。切片与去重都与片数无关：切片按区块矩形过滤，去重靠开放寻址表
//（同格后写覆盖先写），所以"每方块恰好写一次"不变。
//
// 与单件模板（StructureTemplatePlace.cpp）的区别：那边"一个模板居中摆一次"，这里逐片按各自
// rotation 展开；旋转公式是同一套（r=1 → (x,z) → (z, sizeX-1-x)），直接复用装配器的
// jigsaw::rotateLocalX/Z —— 装配阶段算包围盒用的就是它们，抄成另一套必然漂移。
//
#include "structures/StructureJigsawAssemble.h"

#include "structures/StructureJigsawGeometry.h"
#include "structures/StructureTemplate.h"
#include "structures/StructureTemplateInternal.h"

#include <cstddef>
#include <cstdint>
#include <vector>

namespace rupina::structures {
namespace {

// 模板路径 → 磁盘文件名后的定长缓冲（与 StructureJigsawAssemble.cpp 的 file[96] 同源：
// 原版最长结构路径 48 字符 + "minecraft:" 前缀 + ".bin" 后缀，96 有 2 倍余量）。
constexpr int kFileNameCap = 96;

// 调色板 → stateId（每片一次）。缓冲由调用方复用：`s 片 × 每片几十条` 不是热点，
// 但"每片都新建一个 vector"会给一村庄 36 次堆分配，没必要。
void internPalette(NbtTemplate const& tpl, std::vector<uint16_t>& out) {
    out.resize(tpl.palette.size());
    for (size_t i = 0; i < tpl.palette.size(); ++i) out[i] = internTemplateState(tpl.palette[i]);
}

bool expandPiece(AssemblyPiece const& piece, StructurePlan& out, std::vector<uint16_t>& paletteState) {
    char file[kFileNameCap] = {};
    templatePathToFile(piece.templatePath, file, sizeof(file));
    NbtTemplate const* tpl = detail::templateFor(file);
    if (!tpl) return false;
    internPalette(*tpl, paletteState);

    int const sx  = tpl->size[0];
    int const sz  = tpl->size[2];
    int const rot = piece.rotation;
    for (NbtVoxel const& v : tpl->voxels) {
        int32_t const wx = piece.x + jigsaw::rotateLocalX(rot, v.x, v.z, sx, sz);
        int32_t const wy = piece.y + v.y;
        int32_t const wz = piece.z + jigsaw::rotateLocalZ(rot, v.x, v.z, sx, sz);
        uint16_t const state = v.blockIndex < paletteState.size() ? paletteState[v.blockIndex] : 0;
        if (state == 0) {
            out.put(wx, wy, wz, StructBlock::Air);   // 净空：把结构内部从地形里掏出来
        } else {
            out.putState(wx, wy, wz, state);
        }
    }
    return true;
}

} // namespace

bool buildJigsawPlan(StructureSpec const& spec, StructureAnchor const& anchor, StructurePlan& out) {
    if (!spec.jigsawPool) return false;

    int const rootX = anchor.originX + (spec.spanX * kChunkEdge) / 2;
    int const rootZ = anchor.originZ + (spec.spanZ * kChunkEdge) / 2;
    int const depth = spec.jigsawDepth > 0 ? spec.jigsawDepth : kAssemblyMaxDepth;

    // 装配参数来自原版 structure 定义（S4-⑤）：两个字段都影响片怎么落，不能猜
    AssemblyOptions const options{spec.useExpansionHack, spec.maxDistanceFromCenter};
    AssemblyResult        assembled;
    if (!assembleJigsaw(spec.jigsawPool, rootX, anchor.groundY, rootZ, anchor.seed, depth, packTemplateSource(),
                        assembled, options)) {
        return false;   // 池不存在/装不出任何一片：本候选不建（确定性结论，可缓存为空计划）
    }

    // 容量：一座村庄可达数万体素。调用方（StructureCache::claim）本应已经给足，
    // 这里再兜一层 —— 计划此刻是空的，改容量不丢数据。
    if (out.capacity() < kMaxPlanVoxelsLarge) out.setCapacity(kMaxPlanVoxelsLarge);
    out.setAnchor(anchor.originX, anchor.originZ, anchor.groundY);

    std::vector<uint16_t> paletteState;
    for (int i = 0; i < assembled.count; ++i) {
        if (!expandPiece(assembled.pieces[i], out, paletteState)) return false;
    }
    return true;
}

} // namespace rupina::structures
