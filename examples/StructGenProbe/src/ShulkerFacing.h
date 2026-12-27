#pragma once

#include <array>
#include <cstdint>
#include <string_view>

namespace sgprobe {

// Sidecar 与 LL SharedTypes::Facing 共用 Down=0、Up=1、North=2、South=3、West=4、East=5。
inline constexpr uint8_t kShulkerFaceMin = 0;
inline constexpr uint8_t kShulkerFaceMax = 5;

inline bool isShulkerBox(std::string_view state) {
    constexpr std::string_view prefix = "minecraft:";
    constexpr std::string_view suffix = "_shulker_box";
    auto name = state.substr(0, state.find('['));
    if (!name.starts_with(prefix)) return false;
    name.remove_prefix(prefix.size());
    if (name == "shulker_box") return true;
    if (!name.ends_with(suffix)) return false;
    name.remove_suffix(suffix.size());
    constexpr std::array<std::string_view, 17> colors{
        "undyed", "white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray",
        "light_gray", "cyan", "purple", "blue", "brown", "green", "red", "black",
    };
    for (auto const color : colors) {
        if (name == color) return true;
    }
    return false;
}

} // namespace sgprobe
