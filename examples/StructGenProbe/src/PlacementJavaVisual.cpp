#include "Placement.h"
#include "PistonReplay.h"
#include "ReplayVisual.h"
#include "BlockStates.h"
#include "mc/world/level/BlockSource.h"

#include <array>

namespace sgprobe {
namespace {
std::string readNeighbors(BlockSource& source, BlockPos const& pos, std::string const& state) {
    auto const name = state.substr(0, state.find('['));
    if (name != "minecraft:bed" && name != "minecraft:straw_bed" &&
        name != "minecraft:piston" && name != "minecraft:sticky_piston") return {};
    std::array<BlockPos, 6> const neighbors{{{pos.x, pos.y - 1, pos.z}, {pos.x, pos.y + 1, pos.z},
        {pos.x, pos.y, pos.z - 1}, {pos.x, pos.y, pos.z + 1},
        {pos.x - 1, pos.y, pos.z}, {pos.x + 1, pos.y, pos.z}}};
    std::array<std::string_view, 6> const names{"down", "up", "north", "south", "west", "east"};
    std::string result;
    for (size_t i = 0; i < neighbors.size(); ++i) {
        if (i) result += ';';
        result += names[i];
        result += '=';
        result += source.getChunkAt(neighbors[i]) ? serializedState(source.getBlock(neighbors[i])) : "unloaded";
    }
    return result;
}
}


bool Placement::applyJavaVisual(BlockSource& source, BlockPos const& pos, Entry& entry, bool blocksMatch) {
    if (blocksMatch) {
        if (entry.shulkerFacing) entry.immediateFacing = applyShulkerFacing(source, pos, *entry.shulkerFacing);
        if (auto const& actor = entry.javaBlockActor) {
            if (actor->kind == JavaBlockActor::Kind::Piston) {
                entry.immediateActor = applyPistonExtended(source, pos, entry.name, actor->value != 0);
            } else {
                entry.immediateActor = applyJavaBlockActor(source, pos, *actor);
            }
        }
    }
    entry.immediateNeighbors = readNeighbors(source, pos, entry.name);
    return (!entry.shulkerFacing || entry.immediateFacing == entry.shulkerFacing) &&
           (!entry.javaBlockActor || entry.immediateActor == static_cast<double>(entry.javaBlockActor->value));
}

bool Placement::verifyJavaVisual(BlockSource& source, BlockPos const& pos, Entry& entry) {
    if (entry.shulkerFacing) entry.delayedFacing = readShulkerFacing(source, pos);
    if (auto const& actor = entry.javaBlockActor) {
        if (actor->kind == JavaBlockActor::Kind::Piston) {
            entry.delayedActor = readPistonExtended(source, pos, entry.name);
        } else {
            entry.delayedActor = readJavaBlockActor(source, pos, actor->kind);
        }
    }
    entry.delayedNeighbors = readNeighbors(source, pos, entry.name);
    return (!entry.shulkerFacing || entry.delayedFacing == entry.shulkerFacing) &&
           (!entry.javaBlockActor || entry.delayedActor == static_cast<double>(entry.javaBlockActor->value));
}

} // namespace sgprobe
