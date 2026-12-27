// 旧的有界读取 API：从装配后最终体素导出；不再二次遍历一套有 24 条上限的独立缓存。
// 需要完整表名或反复切片的调用方应直接保留 StructurePlan 并读取 containers()。
#include "structures/StructureJigsawAssemble.h"

#include "structures/StructureTemplate.h"

#include <algorithm>
#include <cstring>

namespace rupina::structures {

int collectJigsawLoot(StructureSpec const& spec, StructureAnchor const& anchor, TemplateLootEntry* out, int cap) {
    if (!out || cap <= 0 || !spec.jigsawPool) return 0;
    StructurePlan plan(kMaxPlanVoxelsLarge);
    if (!buildJigsawPlan(spec, anchor, plan) || plan.overflowed()) return 0;
    int n = 0;
    for (auto const& [index, tag] : plan.containers()) {
        if (n >= cap) break;
        auto const& v = plan.data()[index];
        auto& entry = out[n++];
        entry.x = v.x;
        entry.y = v.y;
        entry.z = v.z;
        entry.kind = tag.vault ? LootKind::Vault : LootKind::Container;
        // 老结构体的字符串容量不可变，保留原有行为；N4 不经过这个接口。
        size_t const len = std::min(tag.table.size(), sizeof(entry.table) - 1);
        std::memcpy(entry.table, tag.table.data(), len);
        entry.table[len] = '\0';
    }
    return n;
}

} // namespace rupina::structures
