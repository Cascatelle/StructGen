#include "structures/ReleaseBlockMap.h"

#include "miniz.h"
#include <nlohmann/json.hpp>

#include <algorithm>
#include <array>
#include <fstream>
#include <stdexcept>
#include <unordered_map>
#include <utility>
#include <vector>

namespace rupina::structures {
namespace {
namespace fs = std::filesystem;
using View = std::string_view;
using Json = nlohmann::json;

// 与 tools/blockmap/release_table.py 一致，所有整数均为小端 uint32。
constexpr View kMagic = "SGBMAP01";
constexpr std::size_t kHeader = kMagic.size() + 3 * sizeof(std::uint32_t);
constexpr std::size_t kLimit = 32u << 20; // 单个索引或状态表的压缩/解压预算，单位字节
constexpr std::size_t kMaxRows = 500000; // 限制损坏文件触发的预分配，当前最大档不足四万行
constexpr std::size_t kSha256Hex = 64;

std::string readFile(fs::path const& path) {
    std::ifstream in(path, std::ios::binary | std::ios::ate);
    auto const length = in.tellg();
    if (length <= 0 || length > std::streamoff(kLimit)) throw std::runtime_error("文件不存在、为空或超出预算");
    std::string bytes(static_cast<std::size_t>(length), '\0');
    if (!in.seekg(0).read(bytes.data(), std::streamsize(length))) throw std::runtime_error("读表失败");
    return bytes;
}

bool versionId(View text, bool target) {
    if (text.empty() || text.front() == '.' || text.back() == '.' || text.find("..") != View::npos) return false;
    if (text.find_first_not_of("0123456789.") != View::npos) return false;
    auto const dots = std::count(text.begin(), text.end(), '.');
    return dots == 2 || (!target && dots == 1);
}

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

std::string canonical(View name, View props) {
    std::string key;
    if (name.find(':') == View::npos) key = "minecraft:";
    key.append(name);
    if (props.empty()) return key;
    if (props.size() < 3 || props.back() != ']' || props[props.size() - 2] == ',') return {};
    props.remove_suffix(1);
    std::vector<std::pair<View, View>> pairs;
    while (!props.empty()) {
        auto const comma = props.find(',');
        auto const pair = props.substr(0, comma);
        auto const equal = pair.find('=');
        if (equal == View::npos || !equal || equal + 1 == pair.size()) return {};
        pairs.emplace_back(pair.substr(0, equal), pair.substr(equal + 1));
        props = comma == View::npos ? View{} : props.substr(comma + 1);
    }
    std::sort(pairs.begin(), pairs.end());
    View last;
    for (auto const& [field, value] : pairs) {
        if (last == field) return {};
        key += last.empty() ? '[' : ',';
        key.append(field).append("=").append(value);
        last = field;
    }
    key += ']';
    return key;
}
} // namespace

struct ReleaseBlockMap::Data {
    std::string java, target, evidence;
    std::string body; // 解析完成后不移动；所有键和值均引用此缓冲区
    std::vector<View> keys;
    std::unordered_map<View, ReleaseTranslation> index;

    void parse(std::size_t count) {
        View data = body;
        if (take(data, '\n') != target) throw std::runtime_error("正文目标不匹配");
        index.reserve(count);
        keys.reserve(count);
        while (!data.empty()) {
            auto line = take(data, '\n');
            auto const key = take(line, '\t');
            if (key.empty() || keys.size() >= count || (!keys.empty() && key <= keys.back()))
                throw std::runtime_error("输入键重复或顺序错误");
            index.emplace(key, translation(line));
            keys.push_back(key);
        }
        if (index.size() != count) throw std::runtime_error("正文行数不符");
    }
};

ReleaseBlockMap::ReleaseBlockMap(std::shared_ptr<Data const> data) : mData(std::move(data)) {}

std::shared_ptr<ReleaseBlockMap const> ReleaseBlockMap::open(fs::path const& root, View java, View bedrock,
                                                            std::string& error) {
    error.clear();
    try {
        if (!versionId(java, false) || !versionId(bedrock, true)) throw std::runtime_error("版本号格式错误");
        auto const base = root / "releases" / std::string(bedrock);
        auto const doc = Json::parse(readFile(base / "index.json"));
        if (doc.at("schema") != 1 || doc.at("bedrock").get<std::string>() != bedrock)
            throw std::runtime_error("目标版本或表格式不匹配");
        auto const& profile = doc.at("profiles").at(std::string(java));
        auto const hash = profile.at("table").get<std::string>();
        if (profile.at("java").get<std::string>() != java || hash.size() != kSha256Hex ||
            hash.find_first_not_of("0123456789abcdef") != View::npos) throw std::runtime_error("源版或表名错误");
        auto const count = profile.at("count").get<std::size_t>();
        auto data = std::make_shared<Data>();
        data->java = java;
        data->target = bedrock;
        data->evidence = profile.at("evidence").get<std::string>();
        data->body = unpack(readFile(base / "tables" / (hash + ".sgmap")), profile.at("crc32").get<std::uint32_t>(), count);
        data->parse(count);
        return std::shared_ptr<ReleaseBlockMap const>(new ReleaseBlockMap(std::move(data)));
    } catch (std::exception const& ex) {
        error = std::string(java) + " -> " + std::string(bedrock) + ": " + ex.what();
        return {};
    }
}

View ReleaseBlockMap::javaVersion() const noexcept { return mData->java; }
View ReleaseBlockMap::bedrockVersion() const noexcept { return mData->target; }
View ReleaseBlockMap::evidence() const noexcept { return mData->evidence; }
std::size_t ReleaseBlockMap::size() const noexcept { return mData->keys.size(); }

View ReleaseBlockMap::keyAt(std::size_t index) const noexcept {
    return index < size() ? mData->keys[index] : View{};
}

ReleaseTranslation ReleaseBlockMap::lookup(View key) const noexcept {
    auto const it = mData->index.find(key);
    return it == mData->index.end() ? ReleaseTranslation{} : it->second;
}

ReleaseTranslation ReleaseBlockMap::translate(View state) const {
    auto const direct = lookup(state);
    if (direct.status != ReleaseStatus::UnknownInput) return direct;
    auto const at = state.find('[');
    if (at == 0 || (at != View::npos && at + 1 == state.size())) return {};
    return lookup(canonical(state.substr(0, at), at == View::npos ? View{} : state.substr(at + 1)));
}

} // namespace rupina::structures
