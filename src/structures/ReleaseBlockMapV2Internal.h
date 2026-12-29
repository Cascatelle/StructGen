#pragma once

#include "structures/ReleaseBlockMapInternal.h"

#include <array>
#include <atomic>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

namespace rupina::structures::detail {

inline constexpr std::uint32_t kInvalidGroup = 0xffffffffu;

struct GroupRef {
    std::uint64_t offset = 0;
    std::uint32_t rawSize = 0;
    std::uint32_t storedSize = 0;
    std::uint32_t crc32 = 0;
    std::uint32_t rowCount = 0;
};

struct TableRef {
    std::string hashHex;
    std::uint64_t offset = 0;
    std::uint32_t storedSize = 0;
    std::uint32_t rawSize = 0;
    std::uint32_t crc32 = 0;
    std::uint32_t blockCount = 0;
    std::uint64_t rowCount = 0;
};

struct GroupCore {
    std::uint32_t id = 0;
    RowStore rows;
};

struct BlockRef {
    std::string key;
    std::uint32_t group = 0;
};

struct TableIndex {
    std::uint64_t rowCount = 0;
    std::vector<BlockRef> blocks;
    std::vector<std::uint32_t> blockSlots; // 0 = 空槽，否则 blocks 下标 + 1
};

struct RowRef {
    View key;
    RowStore const* rows = nullptr;
    Entry const* entry = nullptr;
};

struct ContainerData {
    std::ifstream file;
    std::uint64_t fileSize = 0;
    std::uint64_t tableMapsOffset = 0;
    std::uint64_t groupDataOffset = 0;
    std::uint32_t tableMapsSize = 0;
    std::uint32_t groupDataSize = 0;
    std::vector<TableRef> tables;
    std::vector<GroupRef> groups;
    mutable std::mutex mutex;
    mutable std::unordered_map<std::uint32_t, std::shared_ptr<GroupCore const>> groupCache;
    mutable std::unordered_map<std::string, std::shared_ptr<TableIndex const>> tableCache;
};

struct V2Table {
    static constexpr std::size_t kHotSlots = 16;
    std::shared_ptr<ContainerData> container;
    std::shared_ptr<TableIndex const> index;
    mutable std::array<std::atomic<GroupCore const*>, kHotSlots> hot{};
    mutable std::mutex rowsMutex;
    mutable bool rowsReady = false;
    mutable std::vector<RowRef> rows;
};

std::shared_ptr<ContainerData> loadV2Container(std::filesystem::path const& path, View target,
    std::uint64_t expectedBytes, std::uint32_t expectedCrc32);
std::shared_ptr<TableIndex const> loadV2TableIndex(ContainerData& container, View tableHash);
std::shared_ptr<GroupCore const> loadV2Group(ContainerData& container, std::uint32_t groupId);
View v2GroupKey(View key, std::string& scratch);
std::uint32_t findV2Group(V2Table const& table, View javaName, std::string& scratch);
std::vector<RowRef> const& v2Rows(V2Table const& table);

} // namespace rupina::structures::detail
