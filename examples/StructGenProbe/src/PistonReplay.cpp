#include "PistonReplay.h"

#include "BlockStates.h"

#include "mc/deps/shared_types/legacy/Facing.h"
#include "mc/world/level/BlockSource.h"
#include "mc/world/level/block/actor/PistonBlockActor.h"

#include <type_traits>

namespace sgprobe {
namespace {

// PistonState.h 与 Bedrock 方块实体格式：两个终态的进度是 0 和 1 格。
constexpr float kRetractedProgress = 0.0f;
constexpr float kExpandedProgress = 1.0f;
constexpr auto kFacingMax = static_cast<uint8_t>(SharedTypes::Facing::East);

std::optional<bool> baseSticky(std::string_view state) {
    auto const name = state.substr(0, state.find('['));
    if (name == "minecraft:piston") return false;
    if (name == "minecraft:sticky_piston") return true;
    return std::nullopt;
}

auto pistonActor(auto& source, BlockPos const& pos, std::string_view expectedBase) {
    using Source = decltype(source);
    using Actor = std::conditional_t<std::is_const_v<std::remove_reference_t<Source>>,
                                     PistonBlockActor const, PistonBlockActor>;
    auto const sticky = baseSticky(expectedBase);
    if (!sticky || !source.getChunkAt(pos) || serializedState(source.getBlock(pos)) != expectedBase) {
        return static_cast<Actor*>(nullptr);
    }
    auto* entity = source.getBlockEntity(pos);
    if (!entity || entity->getType() != BlockActorType::PistonArm) return static_cast<Actor*>(nullptr);
    auto* piston = static_cast<Actor*>(entity);
    return piston->mSticky == *sticky ? piston : nullptr;
}

std::optional<bool> terminalExtension(PistonBlockActor const& piston) {
    PistonState const state = piston.mState;
    if (state != PistonState::Expanded && state != PistonState::Retracted) return std::nullopt;
    if (piston.mNewState != state || !piston.mAttachedBlocks->empty() || !piston.mBreakBlocks->empty()) {
        return std::nullopt;
    }
    bool const expanded = state == PistonState::Expanded;
    float const progress = expanded ? kExpandedProgress : kRetractedProgress;
    if (piston.mProgress != progress || piston.mLastProgress != progress) return std::nullopt;
    return expanded;
}

} // namespace

std::string pistonArmPermutation(bool sticky, uint8_t facingDirection) {
    if (facingDirection > kFacingMax) return {};
    // 与柱体一样直接使用 Bedrock facing_direction，不是 Java 朝向序号。
    std::string state = sticky ? "minecraft:sticky_piston_arm_collision" : "minecraft:piston_arm_collision";
    return state + "[facing_direction=" + std::to_string(facingDirection) + "]";
}

std::optional<bool> readPistonExtended(BlockSource const& source, BlockPos const& pos,
                                       std::string_view expectedBase) {
    auto const* piston = pistonActor(source, pos, expectedBase);
    return piston ? terminalExtension(*piston) : std::nullopt;
}

std::optional<bool> applyPistonExtended(BlockSource& source, BlockPos const& pos,
                                        std::string_view expectedBase, bool extended) {
    auto* piston = pistonActor(source, pos, expectedBase);
    if (!piston) return std::nullopt;
    auto const previous = terminalExtension(*piston);
    if (!previous || *previous == extended) return previous;

    PistonState const state = extended ? PistonState::Expanded : PistonState::Retracted;
    float const progress = extended ? kExpandedProgress : kRetractedProgress;
    // 建立静止快照，不伪造推进、碰撞、附着块或活塞头验证标记。
    piston->mOldState = state;
    piston->mState = state;
    piston->mNewState = state;
    piston->mProgress = progress;
    piston->mLastProgress = progress;
    piston->setChanged();
    source.fireBlockEntityChanged(*piston);
    return readPistonExtended(source, pos, expectedBase);
}

} // namespace sgprobe
