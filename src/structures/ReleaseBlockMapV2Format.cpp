#include "structures/ReleaseBlockMapV2Internal.h"

#include "internal/MinizWrapper.h"

#include <algorithm>
#include <array>
#include <cstring>
#include <stdexcept>
#include <unordered_map>
#include <utility>

namespace rupina::structures::detail {
namespace {
namespace fs = std::filesystem;

constexpr View kMagic = "SGBMAP02";
constexpr std::size_t kHeader = 64;
constexpr std::size_t kSectionSize = 40;
constexpr std::size_t kTableEntrySize = 64;
constexpr std::size_t kGroupEntrySize = 32;
constexpr std::size_t kLimit = 32u << 20;
constexpr std::size_t kMaxRows = 500000;
constexpr std::size_t kManifestSection = 1;
constexpr std::size_t kTableDirSection = 2;
constexpr std::size_t kTableMapsSection = 3;
constexpr std::size_t kGroupDirSection = 4;
constexpr std::size_t kGroupDataSection = 5;
constexpr std::size_t kContainerCacheLimit = 2;

struct SectionInfo {
    std::uint64_t offset = 0;
    std::uint64_t storedSize = 0;
    std::uint64_t rawSize = 0;
    std::uint32_t crc32 = 0;
    bool present = false;
};

using Sections = std::array<SectionInfo, 6>;

std::uint16_t little16(View bytes, std::size_t offset) {
    if (offset + 2 > bytes.size()) throw std::runtime_error("v2 字段截断");
    return static_cast<std::uint16_t>(static_cast<unsigned char>(bytes[offset])
        | static_cast<std::uint16_t>(static_cast<unsigned char>(bytes[offset + 1])) << 8);
}

std::uint32_t little32(View bytes, std::size_t offset) {
    if (offset + 4 > bytes.size()) throw std::runtime_error("v2 字段截断");
    std::uint32_t value = 0;
    for (unsigned i = 0; i < 4; ++i) value |= std::uint32_t(static_cast<unsigned char>(bytes[offset + i])) << (i * 8);
    return value;
}

std::uint64_t little64(View bytes, std::size_t offset) {
    if (offset + 8 > bytes.size()) throw std::runtime_error("v2 字段截断");
    std::uint64_t value = 0;
    for (unsigned i = 0; i < 8; ++i) value |= std::uint64_t(static_cast<unsigned char>(bytes[offset + i])) << (i * 8);
    return value;
}

std::uint32_t crc32(View bytes) {
    return static_cast<std::uint32_t>(mz_crc32(0, reinterpret_cast<unsigned char const*>(bytes.data()), bytes.size()));
}

std::string readRange(std::ifstream& file, std::uint64_t offset, std::uint64_t size) {
    if (size > kLimit) throw std::runtime_error("v2 读取预算越界");
    std::string data(static_cast<std::size_t>(size), '\0');
    file.clear();
    file.seekg(static_cast<std::streamoff>(offset), std::ios::beg);
    if (!file || (size != 0 && !file.read(data.data(), static_cast<std::streamsize>(size))))
        throw std::runtime_error("v2 容器读取失败");
    return data;
}

std::string inflateV2(View stored, std::uint32_t rawSize, std::uint32_t expectedCrc) {
    if (!rawSize || rawSize > kLimit || stored.empty() || stored.size() > kLimit)
        throw std::runtime_error("v2 解压大小异常");
    std::string raw(rawSize, '\0');
    mz_ulong src = static_cast<mz_ulong>(stored.size()), dst = rawSize;
    int const result = mz_uncompress2(reinterpret_cast<unsigned char*>(raw.data()), &dst,
        reinterpret_cast<unsigned char const*>(stored.data()), &src);
    if (result != MZ_OK || dst != rawSize || src != stored.size() || crc32(raw) != expectedCrc)
        throw std::runtime_error("v2 解压或校验失败");
    return raw;
}

std::string hexOf(View bytes) {
    static constexpr char digits[] = "0123456789abcdef";
    std::string out;
    out.resize(bytes.size() * 2);
    for (std::size_t i = 0; i < bytes.size(); ++i) {
        auto const byte = static_cast<unsigned char>(bytes[i]);
        out[i * 2] = digits[byte >> 4];
        out[i * 2 + 1] = digits[byte & 15];
    }
    return out;
}

ReleaseStatus statusFromCode(unsigned code) {
    switch (code) {
    case 1: return ReleaseStatus::Candidate;
    case 2: return ReleaseStatus::Rail;
    case 3: return ReleaseStatus::Unmapped;
    case 4: return ReleaseStatus::ContextRequired;
    case 5: return ReleaseStatus::Filtered;
    case 6: return ReleaseStatus::Dropped;
    default: throw std::runtime_error("v2 状态码未知");
    }
}

ReleaseOrigin originFromCode(unsigned code) {
    switch (code) {
    case 0: return ReleaseOrigin::Explicit;
    case 1: return ReleaseOrigin::Default;
    case 2: return ReleaseOrigin::Legacy;
    case 3: return ReleaseOrigin::LegacyContext;
    default: throw std::runtime_error("v2 来源码未知");
    }
}

View readText(View raw, std::size_t& pos) {
    auto const length = little16(raw, pos);
    pos += 2;
    if (pos + length > raw.size()) throw std::runtime_error("v2 字符串截断");
    auto const value = raw.substr(pos, length);
    pos += length;
    return value;
}

void parseGroup(std::string const& raw, GroupCore& group, GroupRef const& ref) {
    auto const count = little32(raw, 0);
    if (count != ref.rowCount || !count || count > kMaxRows) throw std::runtime_error("v2 组行数异常");
    auto& rows = group.rows;
    rows.entries.reserve(count);
    rows.strings.reserve(raw.size() / 2);
    std::unordered_map<View, StringSpan> values;
    values.reserve(count / 2 + 1);
    auto append = [&](View text) {
        if (text.empty()) return StringSpan{};
        auto const offset = rows.strings.size();
        rows.strings.append(text.data(), text.size());
        return StringSpan{static_cast<std::uint32_t>(offset), static_cast<std::uint32_t>(text.size())};
    };
    auto intern = [&](View text) {
        if (text.empty()) return StringSpan{};
        auto const found = values.find(text);
        if (found != values.end()) return found->second;
        auto const span = append(text);
        values.emplace(text, span);
        return span;
    };
    std::size_t pos = 4;
    for (std::uint32_t i = 0; i < count; ++i) {
        auto const key = readText(raw, pos);
        auto const primary = readText(raw, pos);
        auto const extra = readText(raw, pos);
        if (pos + 3 > raw.size() || key.empty()) throw std::runtime_error("v2 行记录截断");
        auto const status = statusFromCode(static_cast<unsigned char>(raw[pos]));
        auto const origin = originFromCode(static_cast<unsigned char>(raw[pos + 1]));
        auto const shared = static_cast<unsigned char>(raw[pos + 2]);
        pos += 3;
        if (shared > 1) throw std::runtime_error("v2 合并标志非法");
        bool const mapped = status == ReleaseStatus::Candidate || status == ReleaseStatus::Rail;
        if (mapped != !primary.empty() || (!mapped && !extra.empty()))
            throw std::runtime_error("v2 状态与层数据矛盾");
        if (!rows.entries.empty() && key <= rows.keyOf(rows.entries.back()))
            throw std::runtime_error("v2 组键重复或顺序错误");
        Entry entry;
        entry.key = append(key);
        entry.primary = intern(primary);
        entry.extra = intern(extra);
        entry.status = status;
        entry.origin = origin;
        entry.shared = shared != 0;
        rows.entries.push_back(entry);
    }
    if (pos != raw.size()) throw std::runtime_error("v2 组正文末尾有多余字节");
    if (rows.strings.capacity() > rows.strings.size() + rows.strings.size() / 4) rows.strings.shrink_to_fit();
    buildRowIndex(rows, count);
}

Sections parseSections(std::ifstream& file, std::uint64_t fileSize) {
    auto const header = readRange(file, 0, kHeader);
    auto const bytes = View(header);
    if (!bytes.starts_with(kMagic)) throw std::runtime_error("v2 容器头错误");
    auto const major = little16(bytes, 8), minor = little16(bytes, 10);
    auto const headerSize = little32(bytes, 12), flags = little32(bytes, 16), count = little32(bytes, 20);
    auto const declaredSize = little64(bytes, 24), tableOffset = little64(bytes, 32), tableSize = little64(bytes, 40);
    auto const headerCrc = little32(bytes, 48);
    if (major != 2 || minor != 0 || headerSize != kHeader || flags || declaredSize != fileSize
        || tableOffset != kHeader || tableSize != std::uint64_t(count) * kSectionSize || !count || count > 32)
        throw std::runtime_error("v2 容器头字段异常");
    if (crc32(bytes.substr(0, 48)) != headerCrc) throw std::runtime_error("v2 容器头校验失败");
    auto const table = readRange(file, tableOffset, tableSize);
    Sections result{};
    for (std::uint32_t i = 0; i < count; ++i) {
        auto const pos = i * kSectionSize;
        auto const type = little32(table, pos), sectionFlags = little32(table, pos + 4);
        auto const offset = little64(table, pos + 8), stored = little64(table, pos + 16);
        auto const raw = little64(table, pos + 24);
        auto const checksum = little32(table, pos + 32);
        auto const reserved = little32(table, pos + 36);
        if (type == 0 || type >= result.size() || result[type].present || sectionFlags || reserved
            || !stored || stored > kLimit || !raw || raw > kLimit || offset < tableOffset + tableSize
            || offset + stored > fileSize)
            throw std::runtime_error("v2 段表项异常");
        result[type] = SectionInfo{offset, stored, raw, checksum, true};
    }
    for (std::size_t type = 1; type <= 5; ++type)
        if (!result[type].present) throw std::runtime_error("v2 缺少必要段");
    return result;
}

std::string readSection(std::ifstream& file, SectionInfo const& info) {
    auto data = readRange(file, info.offset, info.storedSize);
    if (crc32(data) != info.crc32) throw std::runtime_error("v2 段校验失败");
    return data;
}

struct ManifestCounts {
    std::size_t groups = 0;
    std::size_t tables = 0;
};

ManifestCounts parseManifest(std::string const& data, View target) {
    if (data.size() < 18 || View(data).substr(0, 4) != "MB02")
        throw std::runtime_error("v2 清单格式错误");
    if (little32(data, 4) != 2) throw std::runtime_error("v2 清单版本不支持");
    auto const groups = little32(data, 8), tables = little32(data, 12);
    auto const targetLength = little16(data, 16);
    if (data.size() != 18 + targetLength || View(data).substr(18, targetLength) != target)
        throw std::runtime_error("v2 清单目标或格式不匹配");
    return ManifestCounts{groups, tables};
}

void parseGroupDirectory(ContainerData& container, std::string const& data, std::size_t count) {
    if (data.size() % kGroupEntrySize || data.size() / kGroupEntrySize != count || !count)
        throw std::runtime_error("v2 组目录数量不符");
    container.groups.reserve(count);
    for (std::size_t i = 0; i < count; ++i) {
        auto const pos = i * kGroupEntrySize;
        GroupRef ref;
        ref.offset = little64(data, pos + 8);
        ref.rawSize = little32(data, pos + 16);
        ref.storedSize = little32(data, pos + 20);
        ref.crc32 = little32(data, pos + 24);
        ref.rowCount = little32(data, pos + 28);
        if (!ref.storedSize || ref.storedSize > kLimit || !ref.rawSize || ref.rawSize > kLimit || !ref.rowCount
            || ref.rowCount > kMaxRows || ref.offset + ref.storedSize > container.groupDataSize)
            throw std::runtime_error("v2 组目录项异常");
        container.groups.push_back(ref);
    }
}

void parseTableDirectory(ContainerData& container, std::string const& data, std::size_t count) {
    if (data.size() % kTableEntrySize || data.size() / kTableEntrySize != count || !count)
        throw std::runtime_error("v2 表目录数量不符");
    container.tables.reserve(count);
    for (std::size_t i = 0; i < count; ++i) {
        auto const pos = i * kTableEntrySize;
        TableRef ref;
        ref.hashHex = hexOf(View(data).substr(pos, 32));
        ref.offset = little64(data, pos + 32);
        ref.storedSize = little32(data, pos + 40);
        ref.rawSize = little32(data, pos + 44);
        ref.crc32 = little32(data, pos + 48);
        ref.blockCount = little32(data, pos + 52);
        ref.rowCount = little32(data, pos + 56);
        auto const reserved = little32(data, pos + 60);
        if (reserved || !ref.storedSize || ref.storedSize > kLimit || !ref.rawSize || ref.rawSize > kLimit
            || !ref.blockCount || !ref.rowCount || ref.rowCount > kMaxRows
            || ref.offset + ref.storedSize > container.tableMapsSize)
            throw std::runtime_error("v2 表目录项异常");
        for (auto const& existing : container.tables)
            if (existing.hashHex == ref.hashHex) throw std::runtime_error("v2 表目录重复");
        container.tables.push_back(std::move(ref));
    }
}

void parseContainer(ContainerData& container, View target) {
    auto const sections = parseSections(container.file, container.fileSize);
    auto const counts = parseManifest(readSection(container.file, sections[kManifestSection]), target);
    container.tableMapsOffset = sections[kTableMapsSection].offset;
    container.groupDataOffset = sections[kGroupDataSection].offset;
    container.tableMapsSize = static_cast<std::uint32_t>(sections[kTableMapsSection].storedSize);
    container.groupDataSize = static_cast<std::uint32_t>(sections[kGroupDataSection].storedSize);
    parseGroupDirectory(container, readSection(container.file, sections[kGroupDirSection]), counts.groups);
    parseTableDirectory(container, readSection(container.file, sections[kTableDirSection]), counts.tables);
}

TableRef const* findTableRef(ContainerData const& container, View tableHash) {
    for (auto const& ref : container.tables)
        if (ref.hashHex == tableHash) return &ref;
    return nullptr;
}

std::mutex gContainersMutex;
std::unordered_map<std::string, std::shared_ptr<ContainerData>> gContainers;
std::vector<std::string> gContainerOrder;

} // namespace

std::shared_ptr<ContainerData> loadV2Container(fs::path const& path, View target, std::uint64_t expectedBytes,
                                               std::uint32_t expectedCrc32) {
    auto key = fileKey(path) + "|" + std::string(target) + "|" + std::to_string(expectedBytes)
             + "|" + std::to_string(expectedCrc32);
    {
        std::lock_guard lock(gContainersMutex);
        auto const found = gContainers.find(key);
        if (found != gContainers.end()) return found->second;
    }
    auto container = std::make_shared<ContainerData>();
    container->file.open(path, std::ios::binary);
    if (!container->file) throw std::runtime_error("v2 容器打不开");
    container->file.seekg(0, std::ios::end);
    auto const length = container->file.tellg();
    if (length <= 0 || static_cast<std::uint64_t>(length) != expectedBytes)
        throw std::runtime_error("v2 容器大小不符");
    container->fileSize = expectedBytes;
    parseContainer(*container, target);
    std::lock_guard lock(gContainersMutex);
    auto const [found, inserted] = gContainers.emplace(key, container);
    if (!inserted) return found->second;
    gContainerOrder.push_back(key);
    while (gContainers.size() > kContainerCacheLimit && !gContainerOrder.empty()) {
        auto const victim = gContainerOrder.front();
        gContainerOrder.erase(gContainerOrder.begin());
        if (victim != key) gContainers.erase(victim);
    }
    return container;
}

std::shared_ptr<GroupCore const> loadV2Group(ContainerData& container, std::uint32_t groupId) {
    std::lock_guard lock(container.mutex);
    auto const found = container.groupCache.find(groupId);
    if (found != container.groupCache.end()) return found->second;
    if (groupId >= container.groups.size()) throw std::runtime_error("v2 组 ID 越界");
    auto const& ref = container.groups[groupId];
    auto const stored = readRange(container.file, container.groupDataOffset + ref.offset, ref.storedSize);
    auto const raw = inflateV2(stored, ref.rawSize, ref.crc32);
    auto group = std::make_shared<GroupCore>();
    group->id = groupId;
    parseGroup(raw, *group, ref);
    std::shared_ptr<GroupCore const> result = group;
    container.groupCache.emplace(groupId, result);
    return result;
}

std::shared_ptr<TableIndex const> loadV2TableIndex(ContainerData& container, View tableHash) {
    std::lock_guard lock(container.mutex);
    auto const found = container.tableCache.find(std::string(tableHash));
    if (found != container.tableCache.end()) return found->second;
    auto const* ref = findTableRef(container, tableHash);
    if (!ref) throw std::runtime_error("v2 容器缺少请求的表");
    auto const stored = readRange(container.file, container.tableMapsOffset + ref->offset, ref->storedSize);
    auto const raw = inflateV2(stored, ref->rawSize, ref->crc32);
    auto const count = little32(raw, 0);
    if (count != ref->blockCount || !count) throw std::runtime_error("v2 表清单块数不符");
    auto table = std::make_shared<TableIndex>();
    table->rowCount = ref->rowCount;
    table->blocks.reserve(count);
    std::size_t pos = 4;
    for (std::uint32_t i = 0; i < count; ++i) {
        auto const key = readText(raw, pos);
        auto const groupId = little32(raw, pos);
        pos += 4;
        if (key.empty() || groupId >= container.groups.size()
            || (!table->blocks.empty() && key <= View(table->blocks.back().key)))
            throw std::runtime_error("v2 表清单顺序或组引用异常");
        table->blocks.push_back(BlockRef{std::string(key), groupId});
    }
    if (pos != raw.size()) throw std::runtime_error("v2 表清单末尾有多余字节");
    std::size_t capacity = 8;
    while (capacity < table->blocks.size() + table->blocks.size() / 2 + 1) capacity <<= 1;
    table->blockSlots.assign(capacity, 0);
    auto const mask = capacity - 1;
    for (std::size_t i = 0; i < table->blocks.size(); ++i) {
        auto slot = static_cast<std::size_t>(hashKey(View(table->blocks[i].key))) & mask;
        while (table->blockSlots[slot] != 0) slot = (slot + 1) & mask;
        table->blockSlots[slot] = static_cast<std::uint32_t>(i + 1);
    }
    std::shared_ptr<TableIndex const> result = table;
    container.tableCache.emplace(std::string(tableHash), result);
    return result;
}

} // namespace rupina::structures::detail
