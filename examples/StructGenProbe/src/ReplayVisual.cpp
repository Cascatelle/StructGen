#include "ReplayVisual.h"

#include "ShelfReplay.h"
#include "ShulkerFacing.h"

#include "mc/deps/shared_types/legacy/Facing.h"

#include "mc/world/level/BlockSource.h"
#include "mc/world/level/block/actor/BedBlockActor.h"
#include "mc/world/level/block/actor/BannerBlockActor.h"
#include "mc/world/level/block/actor/NoteBlockActor.h"
#include "mc/world/level/block/actor/ShulkerBoxBlockActor.h"
#include "mc/world/level/block/actor/SkullBlockActor.h"

#include <cmath>

namespace sgprobe {
namespace {

template <class Actor>
bool syncField(BlockSource& source, BlockPos const& from, BlockPos const& to,
               BlockActorType type, auto Actor::* field, bool write) {
    auto const* original = static_cast<BlockSource const&>(source).getBlockEntity(from);
    auto* destination = source.getBlockEntity(to);
    if (!original || !destination || original == destination) return false;
    if (original->getType() != type || destination->getType() != type) return false;
    auto const& expected = static_cast<Actor const*>(original)->*field;
    auto& actual = static_cast<Actor*>(destination)->*field;
    if (write && actual != expected) {
        actual = expected;
        source.fireBlockEntityChanged(*destination);
    }
    return actual == expected;
}

bool syncVisual(BlockSource& source, BlockPos const& from, BlockPos const& to,
                std::string_view family, bool write) {
    if (family == "床") {
        return syncField(source, from, to, BlockActorType::Bed, &BedBlockActor::mDyeColor, write);
    }
    if (family == "头颅") {
        return syncField(source, from, to, BlockActorType::Skull, &SkullBlockActor::mRotation, write);
    }
    if (family == "音符盒") {
        // 只复制音高；供电边沿由目标环境决定，不复制 mOn，也不主动触发播放。
        return syncField(source, from, to, BlockActorType::Music, &NoteBlockActor::mNote, write);
    }
    return true;
}

// Chunker 的 BedrockSkullBlockEntityHandler：Java 旋转格 × 22.5°，不加偏移。
constexpr float kDegreesPerSkullStep = 22.5f;
constexpr double kFullTurnDegrees = 360.0;

template <class Actor, class Value>
void writeJavaActorField(BlockSource& source, BlockPos const& pos, BlockActorType type,
                         Value Actor::* field, Value value) {
    auto* actor = source.getBlockEntity(pos);
    if (!actor || actor->getType() != type) return;
    auto& actual = static_cast<Actor&>(*actor).*field;
    if (actual != value) {
        actual = value;
        source.fireBlockEntityChanged(*actor);
    }
}

} // namespace

bool copyVisual(BlockSource& source, BlockPos const& from, BlockPos const& to, std::string_view family) {
    return syncVisual(source, from, to, family, true);
}

bool verifyVisual(BlockSource& source, BlockPos const& from, BlockPos const& to, std::string_view family) {
    return syncVisual(source, from, to, family, false);
}

bool sameNoteInstrument(BlockSource& source, BlockPos const& from, BlockPos const& to) {
    return NoteBlockActor::getInstrument(source, from) == NoteBlockActor::getInstrument(source, to);
}

static_assert(kShulkerFaceMin == static_cast<uint8_t>(SharedTypes::Facing::Down));
static_assert(kShulkerFaceMax == static_cast<uint8_t>(SharedTypes::Facing::East));

std::optional<uint8_t> readShulkerFacing(BlockSource const& source, BlockPos const& pos) {
    auto const* actor = source.getBlockEntity(pos);
    if (!actor || actor->getType() != BlockActorType::ShulkerBox) return std::nullopt;
    auto const& shulker = static_cast<ShulkerBoxBlockActor const&>(*actor);
    return static_cast<uint8_t>(shulker.mFacing);
}

std::optional<uint8_t> applyShulkerFacing(BlockSource& source, BlockPos const& pos, uint8_t facing) {
    auto* actor = source.getBlockEntity(pos);
    if (facing > kShulkerFaceMax || !actor || actor->getType() != BlockActorType::ShulkerBox) return std::nullopt;
    auto& shulker = static_cast<ShulkerBoxBlockActor&>(*actor);
    if (shulker.mFacing != facing) {
        shulker.mFacing = facing;
        shulker.mFacingChanged = true;
        source.fireBlockEntityChanged(shulker);
    }
    return readShulkerFacing(source, pos);
}

std::optional<double> readJavaBlockActor(BlockSource& source, BlockPos const& pos, JavaBlockActor::Kind kind) {
    using Kind = JavaBlockActor::Kind;
    if (kind == Kind::Bookshelf) return readShelfMask(source, pos);
    auto const* actor = static_cast<BlockSource const&>(source).getBlockEntity(pos);
    if (!actor) return std::nullopt;
    switch (kind) {
    case Kind::Bookshelf: // 已由书架专用回读处理。
    case Kind::Piston: break; // 需要完整的主层排列，由放置阶段直接处理。
    case Kind::Banner:
        if (actor->getType() == BlockActorType::Banner) return static_cast<BannerBlockActor const&>(*actor).mBaseColor;
        break;
    case Kind::Bed:
        if (actor->getType() == BlockActorType::Bed) return static_cast<BedBlockActor const&>(*actor).mDyeColor;
        break;
    case Kind::Skull:
        if (actor->getType() == BlockActorType::Skull) {
            auto const degrees = static_cast<SkullBlockActor const&>(*actor).mRotation;
            if (!std::isfinite(degrees)) return std::nullopt;
            auto const wrapped = std::fmod(static_cast<double>(degrees), kFullTurnDegrees);
            return (wrapped < 0 ? wrapped + kFullTurnDegrees : wrapped) / kDegreesPerSkullStep;
        }
        break;
    case Kind::Note:
        if (actor->getType() == BlockActorType::Music) return static_cast<NoteBlockActor const&>(*actor).mNote;
        break;
    }
    return std::nullopt;
}

std::optional<double> applyJavaBlockActor(BlockSource& source, BlockPos const& pos, JavaBlockActor expected) {
    using Kind = JavaBlockActor::Kind;
    switch (expected.kind) {
    case Kind::Piston:
        return std::nullopt; // 完整排列由 PlacementJavaVisual 核对。
    case Kind::Bookshelf:
        return applyShelfMask(source, pos, expected.value);
    case Kind::Banner:
        writeJavaActorField(source, pos, BlockActorType::Banner, &BannerBlockActor::mBaseColor, expected.value);
        break;
    case Kind::Bed:
        writeJavaActorField(source, pos, BlockActorType::Bed, &BedBlockActor::mDyeColor,
                            static_cast<int>(expected.value));
        break;
    case Kind::Skull:
        writeJavaActorField(source, pos, BlockActorType::Skull, &SkullBlockActor::mRotation,
                            expected.value * kDegreesPerSkullStep);
        break;
    case Kind::Note:
        writeJavaActorField(source, pos, BlockActorType::Music, &NoteBlockActor::mNote, expected.value);
        break;
    }
    return readJavaBlockActor(source, pos, expected.kind);
}

} // namespace sgprobe
