#include "ReplayFreeze.h"

#include "ll/api/memory/Hook.h"
#include "mc/world/level/BlockChangedEventTarget.h"
#include "mc/world/level/BlockSource.h"
#include "mc/world/level/ChunkBlockPos.h"
#include "mc/world/level/Level.h"
#include "mc/world/level/block/Block.h"
#include "mc/world/level/block/BlockChangeContext.h"
#include "mc/world/level/block/LiquidBlock.h"
#include "mc/world/level/chunk/LevelChunk.h"

#include <mutex>
#include <set>
#include <tuple>

namespace sgprobe {
namespace {

std::mutex gMutex;
std::set<std::tuple<int, int, int>> gCells;
bool gInstalled = false;

bool frozen(BlockSource& source, BlockPos const& pos) {
    if (static_cast<int>(source.getDimensionId()) != 0) return false;
    std::lock_guard lock(gMutex);
    return gCells.contains({pos.x, pos.y, pos.z});
}

bool isWater(BlockType const& type) {
    auto const& name = type.getTypeName();
    return name == "minecraft:water" || name == "minecraft:flowing_water";
}

// 拦截跨越冻结格边界的扩散；冻结格自身的方块和水层由写入钩子保护。
LL_TYPE_INSTANCE_HOOK(FrozenWaterSpread, ll::memory::HookPriority::Normal, LiquidBlock, &LiquidBlock::_trySpreadTo,
                      void, BlockSource& source, BlockPos const& pos, int neighbor,
                      BlockPos const& from, uchar direction) {
    if (isWater(*this) && (frozen(source, from) || frozen(source, pos))) return;
    origin(source, pos, neighbor, from, direction);
}

template <class Hook, class... Rest>
bool installHooks() {
    if (Hook::hook() != 0) return false;
    if constexpr (sizeof...(Rest) != 0) {
        if (!installHooks<Rest...>()) {
            Hook::unhook();
            return false;
        }
    }
    return true;
}

// 冻结只保护本插件在主世界登记的格子。
LL_TYPE_INSTANCE_HOOK(FrozenSet, ll::memory::HookPriority::Normal, BlockSource, &BlockSource::$setBlock,
                      bool, BlockPos const& pos, Block const& block, int flags,
                      ActorBlockSyncMessage const* sync, BlockChangeContext const& context) {
    if (frozen(*this, pos)) return false;
    return origin(pos, block, flags, sync, context);
}

LL_TYPE_INSTANCE_HOOK(FrozenExtra, ll::memory::HookPriority::Normal, BlockSource, &BlockSource::$setExtraBlock,
                      bool, BlockPos const& pos, Block const& block, int flags) {
    if (frozen(*this, pos)) return false;
    return origin(pos, block, flags);
}

LL_TYPE_INSTANCE_HOOK(FrozenRemove, ll::memory::HookPriority::Normal, BlockSource, &BlockSource::$removeBlock,
                      bool, BlockPos const& pos, BlockChangeContext const& context) {
    if (frozen(*this, pos)) return false;
    return origin(pos, context);
}

LL_TYPE_INSTANCE_HOOK(FrozenDestroy, ll::memory::HookPriority::Normal, Level, &Level::$destroyBlock,
                      bool, BlockSource& source, BlockPos const& pos, bool drops,
                      BlockChangeContext const& context, BlockDestroySound sound) {
    if (frozen(source, pos)) return false;
    return origin(source, pos, drops, context, sound);
}

} // namespace

bool startFreeze() {
    if (gInstalled) return true;
    if (!installHooks<FrozenSet, FrozenRemove, FrozenDestroy, FrozenExtra, FrozenWaterSpread>()) return false;
    gInstalled = true;
    return true;
}

void stopFreeze() {
    if (!gInstalled) return;
    FrozenWaterSpread::unhook();
    FrozenExtra::unhook();
    FrozenDestroy::unhook();
    FrozenRemove::unhook();
    FrozenSet::unhook();
    std::lock_guard lock(gMutex);
    gCells.clear();
    gInstalled = false;
}

void freezeCell(BlockSource&, BlockPos const& pos) {
    std::lock_guard lock(gMutex);
    gCells.emplace(pos.x, pos.y, pos.z);
}

void thawCell(BlockSource&, BlockPos const& pos) {
    std::lock_guard lock(gMutex);
    gCells.erase({pos.x, pos.y, pos.z});
}

void writeReplayLayers(BlockSource& source, BlockPos const& pos, Block const& desired, Block const* extra,
                       Block const* air, int flags) {
    auto const name = desired.getTypeName();
    // 气泡柱依赖水；尝试先在同一目标格写水，不补邻格或底座。
    if (extra && name == "minecraft:bubble_column") source.setExtraBlock(pos, *extra, flags);
    source.setBlock(pos, desired, flags, nullptr, BlockChangeContext{});
    auto const& landed = source.getBlock(pos);
    if (extra && !landed.isAir()) source.setExtraBlock(pos, *extra, flags);
    auto const& landedExtra = source.getExtraBlock(pos);
    // 活珊瑚扇可能在常规放置时自动带水；只清除本次写入格的自动补水。
    if (!extra && air && landed.getTypeName() == name &&
        (name.ends_with("_coral_fan") || name.ends_with("_coral_wall_fan")) &&
        landedExtra.getTypeName() == "minecraft:water") {
        source.setExtraBlock(pos, *air, flags);
    }
    if (name == "minecraft:bubble_column" && source.getBlock(pos).isAir() &&
        extra && air && source.getExtraBlock(pos) == *extra) {
        source.setExtraBlock(pos, *air, flags);
    }
}

void restorePermutation(BlockSource& source, BlockPos const& pos, Block const& desired) {
    auto* chunk = source.getChunkAt(pos);
    if (!chunk) return;
    auto const& old = source.getBlock(pos);
    if (old == desired || old.getTypeName() != desired.getTypeName()) return;
    constexpr int kNotifyClients = 2;
    chunk->setBlockSimple(ChunkBlockPos(pos, source.getMinHeight()), desired);
    source.fireBlockChanged(pos, 0, desired, old, kNotifyClients, BlockChangedEventTarget::SelfBlock, nullptr, nullptr);
}

} // namespace sgprobe
