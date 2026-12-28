#include "BlockStates.h"

#include "structgen.h"

#include "mc/deps/nbt/ByteTag.h"
#include "mc/deps/nbt/IntTag.h"
#include "mc/deps/nbt/StringTag.h"

#include <algorithm>
#include <charconv>

namespace sgprobe {
namespace {

std::string stateText(CompoundTagVariant const& value) {
    if (value.hold<ByteTag>()) return std::to_string(static_cast<int>(value.get<ByteTag>()));
    if (value.hold<IntTag>()) return std::to_string(static_cast<int>(value.get<IntTag>()));
    if (value.hold<StringTag>()) return value.get<StringTag>();
    return value.toSnbt();
}

} // namespace

std::string serializedState(Block const& block) {
    if (block.isAir()) return "minecraft:air";
    auto const& tag = *block.mSerializationId;
    if (!tag.contains("name", Tag::Type::String) || !tag.contains("states", Tag::Type::Compound)) return {};
    auto const& name = static_cast<std::string const&>(tag.at("name").get<StringTag>());
    std::vector<structgen::BlockState> states;
    for (auto const& [key, value] : tag.at("states").get<CompoundTag>()) {
        states.push_back({key, stateText(value)});
    }
    std::sort(states.begin(), states.end(), [](auto const& a, auto const& b) { return a.key < b.key; });
    return structgen::renderStateString(name, states);
}

Block const* resolveExact(std::string const& expected) {
    auto const name = expected.substr(0, expected.find('['));
    auto const prototype = Block::tryGetFromRegistry(HashedString(name));
    if (!prototype) return nullptr;
    if (serializedState(*prototype) == expected) return &*prototype;
    Block const* result = nullptr;
    // 从注册表的实际排列中取，绝不以默认态冒充成功；不依赖原位仍有同名方块。
    auto visit = [&](Block const& candidate) {
        if (serializedState(candidate) != expected) return true;
        result = &candidate;
        return false;
    };
    prototype->getBlockType().forEachBlockPermutation(visit);
    return result;
}

Block const* airBlock() {
    auto const found = Block::tryGetFromRegistry(HashedString("minecraft:air"));
    return found ? &*found : nullptr;
}

} // namespace sgprobe
