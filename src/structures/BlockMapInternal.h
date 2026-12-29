#pragma once

#include "structures/BlockMap.h"

#include <algorithm>
#include <array>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace rupina::structures::detail {

using View = std::string_view;
inline constexpr std::uint32_t kNoFamily = 0xffffffffu;

std::uint64_t hashText(View text) noexcept;

// 小型不可变字符串映射：键由自己持有，查询使用 string_view，不在热路径分配。
template <class Value>
class FlatMap {
    struct Entry {
        std::string key;
        Value value;
    };

    std::vector<Entry> mEntries;
    std::vector<std::uint32_t> mSlots;

public:
    void reserve(std::size_t count) { mEntries.reserve(count); }

    Value& add(std::string key, Value value) {
        mEntries.push_back(Entry{std::move(key), std::move(value)});
        return mEntries.back().value;
    }

    // 仅用于构建阶段（索引尚未生成）。
    Value* findMutable(View key) {
        for (auto& entry : mEntries) {
            if (View(entry.key) == key) return &entry.value;
        }
        return nullptr;
    }

    void build() {
        std::size_t capacity = 8;
        while (capacity < mEntries.size() + mEntries.size() / 2 + 1) capacity <<= 1;
        mSlots.assign(capacity, 0);
        auto const mask = capacity - 1;
        for (std::size_t i = 0; i < mEntries.size(); ++i) {
            auto slot = static_cast<std::size_t>(hashText(View(mEntries[i].key))) & mask;
            while (mSlots[slot] != 0) slot = (slot + 1) & mask;
            mSlots[slot] = static_cast<std::uint32_t>(i + 1);
        }
    }

    Value const* find(View key) const noexcept {
        if (mSlots.empty()) return nullptr;
        auto const mask = mSlots.size() - 1;
        auto slot = static_cast<std::size_t>(hashText(key)) & mask;
        for (;;) {
            auto const index = mSlots[slot];
            if (index == 0) return nullptr;
            auto const& entry = mEntries[index - 1];
            if (View(entry.key) == key) return &entry.value;
            slot = (slot + 1) & mask;
        }
    }

    std::size_t size() const noexcept { return mEntries.size(); }
    bool empty() const noexcept { return mEntries.empty(); }

    auto const& entries() const noexcept { return mEntries; }
};

enum class ValueKind : std::uint8_t { String, Bool, Int };

struct CompiledStateRule {
    std::string to;
    ValueKind type = ValueKind::String;
    bool drop = false;
    FlatMap<std::string> map;
};

struct CompiledRename {
    std::string to;
    FlatMap<std::string> map;
};

struct CompiledWhen {
    std::string key;
    std::string is;
    FlatMap<std::string> set;
};

struct CompiledRule {
    FlatMap<std::string> add;
    FlatMap<CompiledRename> rename;
    std::vector<CompiledWhen> when;
    std::vector<std::string> drop;
};

struct CompiledFamily {
    std::string name;
    FlatMap<CompiledStateRule> java;
    FlatMap<std::string> add;
};

enum class NameKind : std::uint8_t { Unmapped, Mapped, Filtered, Dropped };

struct NameInfo {
    std::string target;
    NameKind kind = NameKind::Unmapped;
};

struct MatchPattern {
    std::string text;
    std::uint32_t family = 0;
};

struct FamilyMatcher {
    FlatMap<std::uint32_t> exact;
    std::array<std::vector<MatchPattern>, 256> suffix;
    std::array<std::vector<MatchPattern>, 256> prefix;
    std::vector<MatchPattern> anySuffix;

    std::uint32_t find(View shortName) const noexcept {
        auto best = kNoFamily;
        if (auto const* found = exact.find(shortName)) best = *found;
        if (!anySuffix.empty()) best = std::min(best, anySuffix.front().family);
        if (!shortName.empty()) {
            auto const& prefixes = prefix[static_cast<unsigned char>(shortName.front())];
            for (auto const& pattern : prefixes) {
                if (shortName.starts_with(pattern.text)) {
                    best = std::min(best, pattern.family);
                    break;
                }
            }
            auto const& suffixes = suffix[static_cast<unsigned char>(shortName.back())];
            for (auto const& pattern : suffixes) {
                if (shortName.ends_with(pattern.text)) {
                    best = std::min(best, pattern.family);
                    break;
                }
            }
        }
        return best;
    }
};

struct CompiledMap {
    FlatMap<NameInfo> names;
    FlatMap<CompiledRule> rules;
    std::vector<CompiledFamily> families;
    FamilyMatcher matcher;
    FlatMap<CompiledStateRule> global;
    FlatMap<std::string> doubleNames;
    std::string fallback = "minecraft:stone";
    std::size_t nameMapCount = 0;
};

std::shared_ptr<CompiledMap> loadCompiled(std::filesystem::path const& path, std::string& message);

} // namespace rupina::structures::detail
