#include "ShelfReplay.h"

#include "mc/deps/nbt/CompoundTag.h"
#include "mc/world/item/ItemStack.h"
#include "mc/world/level/BlockSource.h"
#include "mc/world/level/block/actor/ChiseledBookshelfBlockActor.h"

namespace sgprobe {
namespace {
constexpr int kShelfSlots = 6;
constexpr uint8_t kShelfMask = (1 << kShelfSlots) - 1;

ChiseledBookshelfBlockActor* shelfAt(BlockSource& source, BlockPos const& pos) {
    auto* actor = source.getBlockEntity(pos);
    if (!actor || actor->getType() != BlockActorType::ChiseledBookshelf) return nullptr;
    return static_cast<ChiseledBookshelfBlockActor*>(actor);
}
}

std::optional<double> readShelfMask(BlockSource& source, BlockPos const& pos) {
    auto* shelf = shelfAt(source, pos);
    if (!shelf || shelf->getContainerSize() != kShelfSlots) return std::nullopt;
    uint8_t mask = 0;
    for (int slot = 0; slot < kShelfSlots; ++slot) {
        if (!shelf->getItem(slot).isNull()) mask |= static_cast<uint8_t>(1 << slot);
    }
    return mask;
}

std::optional<double> applyShelfMask(BlockSource& source, BlockPos const& pos, uint8_t mask) {
    auto* shelf = shelfAt(source, pos);
    if (!shelf || mask > kShelfMask || shelf->getContainerSize() != kShelfSlots) return std::nullopt;
    // 展台只保存占槽状态；用普通书表示占用，不恢复原物品。
    CompoundTag tag;
    tag.putString("Name", "minecraft:book");
    tag.putByte("Count", 1);
    tag.putShort("Damage", 0);
    auto const book = ItemStack::fromTag(tag);
    if (book.isNull() && mask != 0) return std::nullopt;
    for (int slot = 0; slot < kShelfSlots; ++slot) {
        auto const wantBook = (mask & (1 << slot)) != 0;
        if (wantBook != !shelf->getItem(slot).isNull()) {
            shelf->setItem(slot, wantBook ? book : ItemStack::EMPTY_ITEM());
        }
    }
    source.fireBlockEntityChanged(*shelf);
    return readShelfMask(source, pos);
}
}
