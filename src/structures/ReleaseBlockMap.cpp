#include "structures/ReleaseBlockMap.h"

#include "structures/ReleaseBlockMapInternal.h"
#include "structures/ReleaseBlockMapV2Internal.h"

#include <nlohmann/json.hpp>

#include <algorithm>
#include <array>
#include <cstring>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace rupina::structures {
namespace {
namespace fs = std::filesystem;
using View = std::string_view;
using Json = nlohmann::json;

constexpr std::size_t kInlineProperties = 16;
constexpr std::size_t kInlineKeyBytes = 512;
constexpr std::size_t kSha256Hex = 64;

bool versionId(View text, bool target) {
    if (text.empty() || text.front() == '.' || text.back() == '.' || text.find("..") != View::npos) return false;
    if (text.find_first_not_of("0123456789.") != View::npos) return false;
    auto const dots = std::count(text.begin(), text.end(), '.');
    return dots == 2 || (!target && dots == 1);
}

std::mutex gManifestsMutex;
std::unordered_map<std::string, std::shared_ptr<Json const>> gManifests;

std::shared_ptr<Json const> loadManifest(fs::path const& path) {
    auto const key = detail::fileKey(path);
    {
        std::lock_guard lock(gManifestsMutex);
        auto const found = gManifests.find(key);
        if (found != gManifests.end()) return found->second;
    }
    auto parsed = std::make_shared<Json const>(Json::parse(detail::readFile(path)));
    std::lock_guard lock(gManifestsMutex);
    auto const [found, inserted] = gManifests.emplace(key, parsed);
    if (!inserted) return found->second;
    while (gManifests.size() > 8) {
        auto victim = gManifests.begin();
        if (victim->first == key) ++victim;
        if (victim == gManifests.end()) break;
        gManifests.erase(victim);
    }
    return parsed;
}

struct Property {
    View key;
    View value;
};

class PropertyList {
    std::array<Property, kInlineProperties> mInline{};
    std::vector<Property> mHeap;
    std::size_t mSize = 0;

public:
    void push(View key, View value) {
        Property const property{key, value};
        if (mHeap.empty() && mSize < kInlineProperties) {
            mInline[mSize++] = property;
            return;
        }
        if (mHeap.empty()) {
            mHeap.reserve(kInlineProperties * 2);
            mHeap.insert(mHeap.end(), mInline.begin(), mInline.begin() + mSize);
        }
        mHeap.push_back(property);
        ++mSize;
    }

    bool sortUnique() {
        auto const less = [](Property const& a, Property const& b) { return a.key < b.key; };
        if (mHeap.empty()) std::sort(mInline.begin(), mInline.begin() + mSize, less);
        else std::sort(mHeap.begin(), mHeap.end(), less);
        for (std::size_t i = 1; i < mSize; ++i) {
            if (at(i - 1).key == at(i).key) return false;
        }
        return true;
    }

    Property const& at(std::size_t index) const { return mHeap.empty() ? mInline[index] : mHeap[index]; }
    std::size_t size() const noexcept { return mSize; }
};

class KeyBuffer {
    std::array<char, kInlineKeyBytes> mSmall{};
    std::string mLarge;
    std::size_t mSize = 0;

public:
    void append(View text) {
        if (mLarge.empty() && mSize + text.size() <= mSmall.size()) {
            if (!text.empty()) std::memcpy(mSmall.data() + mSize, text.data(), text.size());
        } else {
            if (mLarge.empty()) {
                mLarge.reserve(mSize + text.size());
                mLarge.append(mSmall.data(), mSize);
            }
            if (!text.empty()) mLarge.append(text.data(), text.size());
        }
        mSize += text.size();
    }

    View view() const noexcept { return mLarge.empty() ? View(mSmall.data(), mSize) : View(mLarge); }
};

bool parseProperties(View props, PropertyList& out) {
    if (props.empty()) return true;
    if (props.size() < 3 || props.back() != ']' || props[props.size() - 2] == ',') return false;
    props.remove_suffix(1);
    while (!props.empty()) {
        auto const comma = props.find(',');
        auto const pair = props.substr(0, comma);
        auto const equal = pair.find('=');
        if (equal == View::npos || equal == 0 || equal + 1 == pair.size()) return false;
        out.push(pair.substr(0, equal), pair.substr(equal + 1));
        props = comma == View::npos ? View{} : props.substr(comma + 1);
    }
    return true;
}

bool buildKey(View name, PropertyList& props, KeyBuffer& out) {
    if (!props.sortUnique()) return false;
    if (name.find(':') == View::npos) out.append("minecraft:");
    out.append(name);
    if (props.size() == 0) return true;
    out.append("[");
    for (std::size_t i = 0; i < props.size(); ++i) {
        if (i != 0) out.append(",");
        out.append(props.at(i).key);
        out.append("=");
        out.append(props.at(i).value);
    }
    out.append("]");
    return true;
}

bool canonicalKey(View name, View props, KeyBuffer& out) {
    PropertyList properties;
    return parseProperties(props, properties) && buildKey(name, properties, out);
}

bool canonicalKey(View name, std::span<BlockState const> states, KeyBuffer& out) {
    PropertyList properties;
    for (auto const& state : states) {
        if (state.key.empty() || state.value.empty()) return false;
        properties.push(state.key, state.value);
    }
    return buildKey(name, properties, out);
}

std::string normalizedBlockName(View name) {
    if (name.find(':') == View::npos) return "minecraft:" + std::string(name);
    return std::string(name);
}

bool hasV1Block(detail::TableCore const& core, View name) {
    std::string scratch;
    auto const groupKey = detail::v2GroupKey(name, scratch);
    auto const& rows = core.rows;
    if (groupKey.starts_with("legacy:id:")) {
        auto const id = groupKey.substr(10);
        for (auto const& entry : rows.entries) {
            auto const key = rows.keyOf(entry);
            auto const colon = key.find(':');
            if (colon != View::npos && key.substr(0, colon) == id) return true;
        }
        return false;
    }
    for (auto const& entry : rows.entries) {
        auto const key = rows.keyOf(entry);
        if (key == groupKey || (key.size() > groupKey.size() && key.starts_with(groupKey)
                                && key[groupKey.size()] == '['))
            return true;
    }
    return false;
}
} // namespace

struct ReleaseBlockMap::Data {
    std::string java, target, evidence;
    std::shared_ptr<detail::TableCore const> v1;
    std::shared_ptr<detail::V2Table const> v2;
};

ReleaseBlockMap::ReleaseBlockMap(std::shared_ptr<Data const> data) : mData(std::move(data)) {}

ReleaseBlockMap::BlockHandle::BlockHandle(std::shared_ptr<Data const> data, void const* group, std::string name)
    : mData(std::move(data)), mGroup(group), mName(std::move(name)) {}

ReleaseTranslation ReleaseBlockMap::BlockHandle::translate(std::span<BlockState const> states) const {
    if (!mData) return {};
    KeyBuffer key;
    if (!canonicalKey(mName, states, key)) return {};
    if (mGroup) return static_cast<detail::GroupCore const*>(mGroup)->rows.lookup(key.view());
    return mData->v1 ? mData->v1->rows.lookup(key.view()) : ReleaseTranslation{};
}

ReleaseTranslation ReleaseBlockMap::BlockHandle::translate(View javaState) const {
    if (!mData) return {};
    detail::RowStore const* rows = nullptr;
    if (mGroup) rows = &static_cast<detail::GroupCore const*>(mGroup)->rows;
    else if (mData->v1) rows = &mData->v1->rows;
    if (!rows) return {};
    auto const direct = rows->lookup(javaState);
    if (direct.status != ReleaseStatus::UnknownInput) return direct;
    auto const at = javaState.find('[');
    if (at == 0 || (at != View::npos && at + 1 == javaState.size())) return {};
    auto const name = at == View::npos ? javaState : javaState.substr(0, at);
    auto const props = at == View::npos ? View{} : javaState.substr(at + 1);
    KeyBuffer key;
    if (!canonicalKey(name, props, key)) return {};
    return rows->lookup(key.view());
}

std::shared_ptr<ReleaseBlockMap const> ReleaseBlockMap::open(fs::path const& root, View java, View bedrock,
                                                             std::string& error) {
    error.clear();
    try {
        if (!versionId(java, false) || !versionId(bedrock, true)) throw std::runtime_error("版本号格式错误");
        auto const base = root / "releases" / std::string(bedrock);
        auto const doc = loadManifest(base / "index.json");
        auto const schema = doc->at("schema").get<int>();
        if ((schema != 1 && schema != 2) || doc->at("bedrock").get<std::string>() != bedrock)
            throw std::runtime_error("目标版本或表格式不匹配");
        auto const& profile = doc->at("profiles").at(std::string(java));
        auto const hash = profile.at("table").get<std::string>();
        if (profile.at("java").get<std::string>() != java || hash.size() != kSha256Hex
            || hash.find_first_not_of("0123456789abcdef") != View::npos)
            throw std::runtime_error("源版或表名错误");
        auto const count = profile.at("count").get<std::size_t>();
        auto data = std::make_shared<Data>();
        data->java = java;
        data->target = bedrock;
        data->evidence = profile.at("evidence").get<std::string>();
        if (schema == 1) {
            data->v1 = detail::loadTable(base / "tables" / (hash + ".sgmap"), bedrock,
                profile.at("crc32").get<std::uint32_t>(), count);
        } else {
            auto const container = doc->at("container").get<std::string>();
            if (container.empty() || container == "." || container == ".."
                || container.find_first_of("/\\") != std::string::npos)
                throw std::runtime_error("容器文件名错误");
            data->v2 = detail::openV2Table(base / container, bedrock, hash, count,
                doc->at("containerBytes").get<std::uint64_t>(), doc->at("containerCrc32").get<std::uint32_t>());
        }
        return std::shared_ptr<ReleaseBlockMap const>(new ReleaseBlockMap(std::move(data)));
    } catch (std::exception const& ex) {
        error = std::string(java) + " -> " + std::string(bedrock) + ": " + ex.what();
        return {};
    }
}

View ReleaseBlockMap::javaVersion() const noexcept { return mData->java; }
View ReleaseBlockMap::bedrockVersion() const noexcept { return mData->target; }
View ReleaseBlockMap::evidence() const noexcept { return mData->evidence; }
std::size_t ReleaseBlockMap::size() const noexcept {
    return mData->v1 ? mData->v1->rows.entries.size() : detail::sizeV2(*mData->v2);
}

View ReleaseBlockMap::keyAt(std::size_t index) const {
    if (mData->v1) return index < size() ? mData->v1->rows.view(mData->v1->rows.entries[index].key) : View{};
    return detail::keyAtV2(*mData->v2, index);
}

ReleaseTranslation ReleaseBlockMap::lookup(View key) const {
    if (mData->v1) return mData->v1->rows.lookup(key);
    return detail::lookupV2(*mData->v2, key);
}

ReleaseTranslation ReleaseBlockMap::translate(View state) const {
    auto const direct = lookup(state);
    if (direct.status != ReleaseStatus::UnknownInput) return direct;
    auto const at = state.find('[');
    if (at == 0 || (at != View::npos && at + 1 == state.size())) return {};
    auto const name = at == View::npos ? state : state.substr(0, at);
    auto const props = at == View::npos ? View{} : state.substr(at + 1);
    KeyBuffer key;
    if (!canonicalKey(name, props, key)) return {};
    return lookup(key.view());
}

ReleaseTranslation ReleaseBlockMap::translate(View javaName, std::span<BlockState const> states) const {
    KeyBuffer key;
    if (!canonicalKey(javaName, states, key)) return {};
    return lookup(key.view());
}

ReleaseBlockMap::BlockHandle ReleaseBlockMap::resolveBlock(View javaName) const {
    if (!mData || javaName.empty()) return {};
    auto name = normalizedBlockName(javaName);
    if (mData->v1) {
        if (!hasV1Block(*mData->v1, name)) return {};
        return BlockHandle(mData, nullptr, std::move(name));
    }
    std::string scratch;
    auto const groupId = detail::findV2Group(*mData->v2, name, scratch);
    if (groupId == detail::kInvalidGroup) return {};
    auto const blockName = std::string(detail::v2GroupKey(name, scratch));
    auto const group = detail::loadV2Group(*mData->v2->container, groupId);
    return BlockHandle(mData, group.get(), blockName);
}

bool ReleaseBlockMap::prefetchBlock(View javaName) const {
    if (!mData || javaName.empty()) return false;
    auto name = normalizedBlockName(javaName);
    if (mData->v1) return hasV1Block(*mData->v1, name);
    std::string scratch;
    auto const groupId = detail::findV2Group(*mData->v2, name, scratch);
    if (groupId == detail::kInvalidGroup) return false;
    (void)detail::loadV2Group(*mData->v2->container, groupId);
    return true;
}

void ReleaseBlockMap::forEachRow(ReleaseRowVisitor visitor, void* context) const {
    if (!visitor) throw std::invalid_argument("forEachRow 需要 visitor");
    if (!mData) return;
    if (mData->v1) {
        for (auto const& entry : mData->v1->rows.entries) {
            ReleaseRowView const row{mData->v1->rows.keyOf(entry), mData->v1->rows.translationOf(entry)};
            visitor(context, row);
        }
        return;
    }
    for (auto const& entry : detail::v2Rows(*mData->v2)) {
        ReleaseRowView const row{entry.key, entry.rows->translationOf(*entry.entry)};
        visitor(context, row);
    }
}

void ReleaseBlockMap::translateBatch(std::span<View const> javaStates, std::span<ReleaseTranslation> out) const {
    if (javaStates.size() != out.size()) throw std::invalid_argument("translateBatch 输出长度不匹配");
    for (std::size_t i = 0; i < javaStates.size(); ++i) out[i] = translate(javaStates[i]);
}

} // namespace rupina::structures
