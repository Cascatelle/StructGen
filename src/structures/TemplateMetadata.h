#pragma once

// 将源实体的表名绑定到已旋转的计划体素。空表容器仍由最终方块识别；不解释掉落规则。
#include "structures/NbtScan.h"
#include "structures/NbtTemplate.h"
#include "structures/StructureJigsawGeometry.h"
#include "structures/StructurePlan.h"

namespace rupina::structures::detail {

inline void tagTemplateContainers(StructurePlan& plan, NbtTemplate const& tpl, int rotation,
                                  int x, int y, int z) {
    auto const& size = tpl.size;
    for (auto const& e : tpl.blockEntities) {
        if (e.x < 0 || e.x >= size[0] || e.y < 0 || e.y >= size[1] || e.z < 0 || e.z >= size[2]) continue;
        PlanContainerTag tag;
        if (!readRootString(e.nbt, "LootTable", tag.table) || tag.table.empty()) {
            if (!readRootString(e.nbt, "loot_table", tag.table) || tag.table.empty()) continue;
            tag.vault = true;
        }
        int const wx = x + jigsaw::rotateLocalX(rotation, e.x, e.z, size[0], size[2]);
        int const wz = z + jigsaw::rotateLocalZ(rotation, e.x, e.z, size[0], size[2]);
        plan.tagContainer(wx, y + e.y, wz, std::move(tag));
    }
}

} // namespace rupina::structures::detail
