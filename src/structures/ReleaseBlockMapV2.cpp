#include "structures/ReleaseBlockMapV2Internal.h"

#include <algorithm>
#include <stdexcept>
#include <string>

namespace rupina::structures::detail {
namespace {

bool allDigits(View text) {
    if (text.empty()) return false;
    for (unsigned char byte : text)
        if (byte < '0' || byte > '9') return false;
    return true;
}

} // namespace

View v2GroupKey(View key, std::string& scratch) {
    auto const colon = key.find(':');
    if (colon != View::npos && allDigits(key.substr(0, colon)) && allDigits(key.substr(colon + 1))) {
        scratch.assign("legacy:id:");
        scratch.append(key.data(), colon);
        return scratch;
    }
    auto const open = key.find('[');
    return open == View::npos ? key : key.substr(0, open);
}

std::uint32_t findV2Group(V2Table const& table, View javaName, std::string& scratch) {
    auto const groupKey = v2GroupKey(javaName, scratch);
    auto const& blocks = table.index->blocks;
    auto const& slots = table.index->blockSlots;
    if (slots.empty()) return kInvalidGroup;
    auto const mask = slots.size() - 1;
    auto pos = static_cast<std::size_t>(hashKey(groupKey)) & mask;
    for (;;) {
        auto const index = slots[pos];
        if (index == 0) return kInvalidGroup;
        auto const& block = blocks[index - 1];
        if (View(block.key) == groupKey) return block.group;
        pos = (pos + 1) & mask;
    }
}

std::vector<RowRef> const& v2Rows(V2Table const& table) {
    std::lock_guard lock(table.rowsMutex);
    if (table.rowsReady) return table.rows;
    std::vector<RowRef> rows;
    rows.reserve(table.index->rowCount);
    for (auto const& block : table.index->blocks) {
        auto const group = loadV2Group(*table.container, block.group);
        for (auto const& entry : group->rows.entries)
            rows.push_back(RowRef{group->rows.keyOf(entry), &group->rows, &entry});
    }
    if (rows.size() != table.index->rowCount) throw std::runtime_error("v2 枚举行数与表清单不符");
    std::sort(rows.begin(), rows.end(), [](RowRef const& a, RowRef const& b) { return a.key < b.key; });
    for (std::size_t i = 1; i < rows.size(); ++i)
        if (rows[i - 1].key == rows[i].key) throw std::runtime_error("v2 枚举键重复");
    table.rows = std::move(rows);
    table.rowsReady = true;
    return table.rows;
}

std::shared_ptr<V2Table const> openV2Table(std::filesystem::path const& containerPath, View target, View tableHash,
                                           std::size_t expectedRows, std::uint64_t expectedBytes,
                                           std::uint32_t expectedCrc32) {
    auto container = loadV2Container(containerPath, target, expectedBytes, expectedCrc32);
    auto index = loadV2TableIndex(*container, tableHash);
    if (index->rowCount != expectedRows) throw std::runtime_error("v2 表行数与索引不符");
    auto table = std::make_shared<V2Table>();
    table->container = std::move(container);
    table->index = std::move(index);
    return table;
}

ReleaseTranslation lookupV2(V2Table const& table, View key) {
    std::string scratch;
    auto const groupId = findV2Group(table, key, scratch);
    if (groupId == kInvalidGroup) return {};
    auto const slot = groupId & (V2Table::kHotSlots - 1);
    auto const* hot = table.hot[slot].load(std::memory_order_acquire);
    if (hot && hot->id == groupId) return hot->rows.lookup(key);
    auto const group = loadV2Group(*table.container, groupId);
    table.hot[slot].store(group.get(), std::memory_order_release);
    return group->rows.lookup(key);
}

View keyAtV2(V2Table const& table, std::size_t index) {
    if (index >= table.index->rowCount) return {};
    auto const& rows = v2Rows(table);
    return index < rows.size() ? rows[index].key : View{};
}

std::size_t sizeV2(V2Table const& table) noexcept { return static_cast<std::size_t>(table.index->rowCount); }

} // namespace rupina::structures::detail
