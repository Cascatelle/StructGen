#pragma once

#include "structures/ReleaseBlockMap.h"

#include <cstdint>
#include <filesystem>
#include <memory>
#include <string>
#include <string_view>
#include <vector>

namespace rupina::structures::detail {

using View = std::string_view;
std::uint64_t hashKey(View key) noexcept;

// 字符串池以偏移保存，正文释放后视图仍由 TableCore 持有。
struct StringSpan {
    std::uint32_t offset = 0;
    std::uint32_t length = 0;
};

struct Entry {
    StringSpan key;
    StringSpan primary;
    StringSpan extra;
    ReleaseStatus status = ReleaseStatus::UnknownInput;
    ReleaseOrigin origin = ReleaseOrigin::Explicit;
    bool shared = false;
};

// 紧凑行存储：字符串池 + 平坦条目 + 开放寻址槽表。
struct RowStore {
    std::string strings;
    std::vector<Entry> entries;
    std::vector<std::uint32_t> slots; // 0 = 空槽，否则 entries 下标 + 1

    View view(StringSpan span) const noexcept {
        return span.length ? View(strings.data() + span.offset, span.length) : View{};
    }
    View keyOf(Entry const& entry) const noexcept { return view(entry.key); }
    ReleaseTranslation translationOf(Entry const& entry) const noexcept {
        return ReleaseTranslation{view(entry.primary), view(entry.extra), entry.status, entry.origin, entry.shared};
    }
    ReleaseTranslation lookup(View key) const noexcept {
        if (slots.empty()) return {};
        auto const mask = slots.size() - 1;
        auto slot = static_cast<std::size_t>(hashKey(key)) & mask;
        for (;;) {
            auto const index = slots[slot];
            if (index == 0) return {};
            auto const& entry = entries[index - 1];
            if (view(entry.key) == key) return translationOf(entry);
            slot = (slot + 1) & mask;
        }
    }
};

void buildRowIndex(RowStore& rows, std::size_t count);

// 一张 v1 唯一翻译表的不可变核心；多个 profile 和 ReleaseBlockMap 实例共享它。
struct TableCore {
    std::string target;
    RowStore rows;
};

std::string readFile(std::filesystem::path const& path);
std::string fileKey(std::filesystem::path const& path);

// 读取、校验、解析并缓存一张表；失败抛异常，由 open 转成错误文本。
std::shared_ptr<TableCore const> loadTable(std::filesystem::path const& path, View target, std::uint32_t checksum,
    std::size_t count);

struct V2Table;

// v2 容器按组惰性解压；返回持有当前表清单和容器缓存的表对象。
std::shared_ptr<V2Table const> openV2Table(std::filesystem::path const& containerPath, View target, View tableHash,
    std::size_t expectedRows, std::uint64_t expectedBytes, std::uint32_t expectedCrc32);
ReleaseTranslation lookupV2(V2Table const& table, View key);
View keyAtV2(V2Table const& table, std::size_t index);
std::size_t sizeV2(V2Table const& table) noexcept;

} // namespace rupina::structures::detail
