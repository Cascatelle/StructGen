#include "structures/ReleaseBlockMapInternal.h"

#include "internal/MinizWrapper.h"

#include <cstring>
#include <fstream>
#include <mutex>
#include <stdexcept>
#include <unordered_map>
#include <utility>

namespace rupina::structures::detail {
namespace {
namespace fs = std::filesystem;

// 与 tools/blockmap/release_table.py 一致，所有整数均为小端 uint32。
constexpr View kMagic = "SGBMAP01";
constexpr std::size_t kHeader = kMagic.size() + 3 * sizeof(std::uint32_t);
constexpr std::size_t kLimit = 32u << 20; // 单个索引或状态表的压缩/解压预算，单位字节
constexpr std::size_t kMaxRows = 500000; // 限制损坏文件触发的预分配，当前最大档不足四万行

std::uint32_t little32(View bytes, std::size_t offset) {
    std::uint32_t result = 0;
    for (unsigned i = 0; i < sizeof(result); ++i) {
        auto const octet = static_cast<unsigned char>(bytes[offset + i]);
        result |= std::uint32_t(octet) << (i * 8);
    }
    return result;
}

std::uint32_t crc(View bytes) {
    return std::uint32_t(mz_crc32(0, reinterpret_cast<unsigned char const*>(bytes.data()), bytes.size()));
}

std::string unpack(View bytes, std::uint32_t expected, std::size_t count) {
    if (bytes.size() <= kHeader || !bytes.starts_with(kMagic) || crc(bytes) != expected)
        throw std::runtime_error("翻译表头或文件校验失败");
    auto const size = little32(bytes, kMagic.size());
    auto const checksum = little32(bytes, kMagic.size() + sizeof(std::uint32_t));
    if (!size || size > kLimit || !count || count > kMaxRows || little32(bytes, kHeader - sizeof(std::uint32_t)) != count)
        throw std::runtime_error("翻译表大小或条数异常");
    bytes.remove_prefix(kHeader);
    std::string raw(size, '\0');
    mz_ulong src = static_cast<mz_ulong>(bytes.size()), dst = size;
    int const result = mz_uncompress2(reinterpret_cast<unsigned char*>(raw.data()), &dst,
        reinterpret_cast<unsigned char const*>(bytes.data()), &src);
    if (result != MZ_OK || dst != size || src != bytes.size() || crc(raw) != checksum)
        throw std::runtime_error("翻译表解压或正文校验失败");
    return raw;
}

View take(View& line, char separator) {
    auto const pos = line.find(separator);
    if (pos == View::npos) throw std::runtime_error("翻译表字段截断");
    auto const head = line.substr(0, pos);
    line.remove_prefix(pos + 1);
    return head;
}

ReleaseStatus statusOf(View field) {
    if (field == "candidate") return ReleaseStatus::Candidate;
    if (field == "rail") return ReleaseStatus::Rail;
    if (field == "unmapped") return ReleaseStatus::Unmapped;
    if (field == "context_required") return ReleaseStatus::ContextRequired;
    if (field == "filtered") return ReleaseStatus::Filtered;
    if (field == "dropped") return ReleaseStatus::Dropped;
    throw std::runtime_error("未知翻译状态");
}

ReleaseOrigin originOf(View field) {
    if (field.empty()) return ReleaseOrigin::Explicit;
    if (field == "default") return ReleaseOrigin::Default;
    if (field == "legacy") return ReleaseOrigin::Legacy;
    if (field == "context") return ReleaseOrigin::LegacyContext;
    throw std::runtime_error("未知来源类型");
}

ReleaseTranslation translation(View fields) {
    ReleaseTranslation entry;
    entry.primary = take(fields, '\t');
    entry.extra = take(fields, '\t');
    entry.status = statusOf(take(fields, '\t'));
    entry.origin = originOf(take(fields, '\t'));
    if (!fields.empty() && fields != "shared") throw std::runtime_error("非法合并标志");
    entry.shared = !fields.empty();
    bool const mapped = entry.status == ReleaseStatus::Candidate || entry.status == ReleaseStatus::Rail;
    if (mapped != !entry.primary.empty() || (!mapped && !entry.extra.empty()))
        throw std::runtime_error("翻译状态与层数据矛盾");
    return entry;
}

StringSpan appendText(RowStore& table, View text) {
    if (text.empty()) return {};
    auto const offset = table.strings.size();
    table.strings.append(text.data(), text.size());
    return StringSpan{static_cast<std::uint32_t>(offset), static_cast<std::uint32_t>(text.size())};
}

struct ValueSlot {
    std::uint64_t hash = 0;
    StringSpan span;
};

void parseBody(std::string const& body, TableCore& table, std::size_t count) {
    View data = body;
    if (take(data, '\n') != table.target) throw std::runtime_error("正文目标不匹配");
    auto& rows = table.rows;
    rows.entries.reserve(count);
    rows.strings.reserve(body.size() * 2 / 3);
    std::size_t valueCapacity = 16;
    while (valueCapacity < count * 2) valueCapacity <<= 1;
    std::vector<ValueSlot> values(valueCapacity);
    auto intern = [&](View text) -> StringSpan {
        if (text.empty()) return {};
        auto const hash = hashKey(text);
        auto slot = static_cast<std::size_t>(hash) & (valueCapacity - 1);
        while (values[slot].span.length != 0) {
            if (values[slot].hash == hash && rows.view(values[slot].span) == text) return values[slot].span;
            slot = (slot + 1) & (valueCapacity - 1);
        }
        auto const span = appendText(rows, text);
        values[slot] = ValueSlot{hash, span};
        return span;
    };
    while (!data.empty()) {
        auto line = take(data, '\n');
        auto const key = take(line, '\t');
        if (key.empty() || rows.entries.size() >= count
            || (!rows.entries.empty() && key <= rows.keyOf(rows.entries.back())))
            throw std::runtime_error("输入键重复或顺序错误");
        auto const row = translation(line);
        Entry entry;
        entry.key = appendText(rows, key);
        entry.primary = intern(row.primary);
        entry.extra = intern(row.extra);
        entry.status = row.status;
        entry.origin = row.origin;
        entry.shared = row.shared;
        rows.entries.push_back(entry);
    }
    if (rows.entries.size() != count) throw std::runtime_error("正文行数不符");
    if (rows.strings.capacity() > rows.strings.size() + rows.strings.size() / 4) rows.strings.shrink_to_fit();
    buildRowIndex(rows, count);
}

std::mutex gTablesMutex;
std::unordered_map<std::string, std::weak_ptr<TableCore const>> gTables;

} // namespace

std::uint64_t hashKey(View text) noexcept {
    constexpr std::uint64_t kPrime = 1099511628211ull;
    constexpr std::uint64_t kGolden = 0x9e3779b97f4a7c15ull;
    std::uint64_t hash = 1469598103934665603ull ^ (static_cast<std::uint64_t>(text.size()) * kGolden);
    while (text.size() >= sizeof(std::uint64_t)) {
        std::uint64_t word = 0;
        std::memcpy(&word, text.data(), sizeof(word));
        hash ^= word;
        hash *= kPrime;
        hash ^= hash >> 32;
        text.remove_prefix(sizeof(std::uint64_t));
    }
    for (unsigned char byte : text) {
        hash ^= byte;
        hash *= kPrime;
    }
    hash ^= hash >> 33;
    hash *= 0xff51afd7ed558ccdull;
    hash ^= hash >> 33;
    hash *= 0xc4ceb9fe1a85ec53ull;
    hash ^= hash >> 33;
    return hash;
}

void buildRowIndex(RowStore& rows, std::size_t count) {
    std::size_t capacity = 8;
    while (capacity < count + count / 2 + 1) capacity <<= 1;
    rows.slots.assign(capacity, 0);
    auto const mask = capacity - 1;
    for (std::size_t i = 0; i < rows.entries.size(); ++i) {
        auto slot = static_cast<std::size_t>(hashKey(rows.keyOf(rows.entries[i]))) & mask;
        while (rows.slots[slot] != 0) slot = (slot + 1) & mask;
        rows.slots[slot] = static_cast<std::uint32_t>(i + 1);
    }
}

std::string readFile(fs::path const& path) {
    std::ifstream in(path, std::ios::binary | std::ios::ate);
    auto const length = in.tellg();
    if (length <= 0 || length > std::streamoff(kLimit)) throw std::runtime_error("文件不存在、为空或超出预算");
    std::string bytes(static_cast<std::size_t>(length), '\0');
    if (!in.seekg(0).read(bytes.data(), std::streamsize(length))) throw std::runtime_error("读表失败");
    return bytes;
}

std::string fileKey(fs::path const& path) {
    std::error_code error;
    auto const absolute = fs::absolute(path, error);
    auto key = (error ? path : absolute).lexically_normal().generic_string();
    error.clear();
    auto const stamp = fs::last_write_time(path, error);
    if (!error) key += "|" + std::to_string(stamp.time_since_epoch().count());
    error.clear();
    auto const size = fs::file_size(path, error);
    if (!error) key += "|" + std::to_string(size);
    return key;
}

std::shared_ptr<TableCore const> loadTable(fs::path const& path, View target, std::uint32_t checksum,
                                           std::size_t count) {
    auto key = fileKey(path);
    key += "|" + std::string(target) + "|" + std::to_string(checksum) + "|" + std::to_string(count);
    {
        std::lock_guard lock(gTablesMutex);
        auto const found = gTables.find(key);
        if (found != gTables.end()) {
            if (auto cached = found->second.lock()) return cached;
        }
    }
    auto const bytes = readFile(path);
    auto const body = unpack(bytes, checksum, count);
    auto core = std::make_shared<TableCore>();
    core->target = std::string(target);
    parseBody(body, *core, count);
    std::shared_ptr<TableCore const> result = core;
    std::lock_guard lock(gTablesMutex);
    auto const [inserted, added] = gTables.emplace(key, result);
    if (!added) {
        if (auto cached = inserted->second.lock()) return cached;
        inserted->second = result;
    }
    if (gTables.size() > 64) {
        for (auto it = gTables.begin(); it != gTables.end();) {
            if (it->second.expired()) it = gTables.erase(it);
            else ++it;
        }
    }
    return result;
}

} // namespace rupina::structures::detail
