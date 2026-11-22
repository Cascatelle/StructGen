// BlockMap 实现：读 packs/structures/blockmap.json（自建映射表），做 Java 名+状态 → Bedrock 名+状态。
// 规则顺序固定（与 tools/nbt2pack.py 逐条一致）：when（按 Java 原键）→ rename → add → drop → 排序输出。
#include "structures/BlockMap.h"

#include <nlohmann/json.hpp>

#include <algorithm>
#include <fstream>
#include <utility>

namespace rupina::structures {
namespace {

using Json = nlohmann::json;

bool containsString(std::vector<std::string> const& list, std::string const& value) {
    return std::find(list.begin(), list.end(), value) != list.end();
}

std::vector<std::string> toStringArray(Json const& node) {
    std::vector<std::string> out;
    if (!node.is_array()) return out;
    for (auto const& item : node) {
        if (item.is_string()) out.push_back(item.get<std::string>());
    }
    return out;
}

std::map<std::string, std::string> toStringMap(Json const& node) {
    std::map<std::string, std::string> out;
    if (!node.is_object()) return out;
    for (auto const& item : node.items()) {
        if (item.value().is_string()) out.emplace(item.key(), item.value().get<std::string>());
        else if (item.value().is_boolean()) out.emplace(item.key(), item.value().get<bool>() ? "true" : "false");
        else if (item.value().is_number()) out.emplace(item.key(), std::to_string(item.value().get<long long>()));
    }
    return out;
}

void parseRule(Json const& node, BlockMap::Rule& rule) {
    rule.drop = toStringArray(node.value("drop", Json::array()));
    rule.add = toStringMap(node.value("add", Json::object()));
    if (node.contains("rename") && node["rename"].is_object()) {
        for (auto const& item : node["rename"].items()) {
            if (!item.value().is_array() || item.value().size() < 2) continue;
            std::pair<std::string, std::map<std::string, std::string>> entry;
            entry.first = item.value().at(0).get<std::string>();
            entry.second = toStringMap(item.value().at(1));
            rule.rename.emplace(item.key(), std::move(entry));
        }
    }
    if (node.contains("when") && node["when"].is_array()) {
        for (auto const& cond : node["when"]) {
            BlockMap::Rule::When when;
            when.key = cond.value("key", std::string{});
            when.is = cond.value("is", std::string{});
            when.set = toStringMap(cond.value("set", Json::object()));
            if (!when.key.empty() && !when.set.empty()) rule.when.push_back(std::move(when));
        }
    }
}

} // namespace

bool parseStateString(std::string_view text, std::string& name, std::vector<BlockState>& states) {
    states.clear();
    size_t const open = text.find('[');
    if (open == std::string_view::npos) {
        name.assign(text);
        return !name.empty();
    }
    if (text.back() != ']' || open == 0) return false;
    name.assign(text.substr(0, open));
    std::string_view const body = text.substr(open + 1, text.size() - open - 2);
    size_t start = 0;
    while (start < body.size()) {
        size_t const comma = body.find(',', start);
        std::string_view const pair = body.substr(start, comma == std::string_view::npos ? std::string_view::npos
                                                                                        : comma - start);
        size_t const equal = pair.find('=');
        if (equal == std::string_view::npos) return false;
        states.push_back(BlockState{std::string(pair.substr(0, equal)), std::string(pair.substr(equal + 1))});
        if (comma == std::string_view::npos) break;
        start = comma + 1;
    }
    return true;
}

std::string renderStateString(std::string_view name, std::span<BlockState const> states) {
    std::string out(name);
    if (states.empty()) return out;
    out += '[';
    for (size_t i = 0; i < states.size(); ++i) {
        if (i != 0) out += ',';
        out += states[i].key;
        out += '=';
        out += states[i].value;
    }
    out += ']';
    return out;
}

bool BlockMap::load(std::filesystem::path const& path, std::string& message) {
    std::ifstream stream(path, std::ios::binary);
    if (!stream) {
        message = "打不开映射表：" + path.generic_string();
        return false;
    }
    try {
        Json const doc = Json::parse(stream);
        if (!doc.contains("version") || doc["version"].get<int>() != 1) {
            message = "映射表版本不支持（期望 1）：" + path.generic_string();
            return false;
        }
        mNames.clear();
        mRules.clear();
        Json const& names = doc.at("nameMap");
        for (auto const& item : names.items()) {
            Json const& value = item.value();
            if (value.is_array() && !value.empty() && value.at(0).is_string()) {
                mNames.emplace(item.key(), value.at(0).get<std::string>());
            } else if (value.is_string()) {
                mNames.emplace(item.key(), value.get<std::string>());
            }
        }
        if (doc.contains("states") && doc["states"].is_object()) {
            for (auto const& item : doc["states"].items()) {
                Rule rule;
                parseRule(item.value(), rule);
                mRules.emplace(item.key(), std::move(rule));
            }
        }
        mFilter = toStringArray(doc.value("filter", Json::array()));
        mDrop = toStringArray(doc.value("drop", Json::array()));
        mFallback = doc.value("fallback", std::string("minecraft:stone"));
        if (mNames.empty()) {
            message = "映射表里没有任何方块名：" + path.generic_string();
            return false;
        }
        mLoaded = true;
        return true;
    } catch (std::exception const& error) {
        // 只允许在加载边界收异常（§7.4）：转成"降级"而不是崩
        message = "映射表 JSON 解析失败：" + path.generic_string() + "：" + error.what();
        return false;
    }
}

BlockMapResult BlockMap::map(std::string_view javaName, std::span<BlockState const> states) const {
    BlockMapResult result;
    std::string const name(javaName);
    if (containsString(mDrop, name)) {
        result.kind = BlockKind::Dropped;
        return result;
    }
    if (containsString(mFilter, name)) {
        result.kind = BlockKind::Filtered;
        return result;
    }
    auto const named = mNames.find(name);
    if (named == mNames.end()) {
        result.kind = BlockKind::Unmapped;
        return result;
    }
    result.kind = BlockKind::Mapped;
    result.name = named->second;
    auto const found = mRules.find(name);
    if (found == mRules.end()) {
        result.states.assign(states.begin(), states.end());
        std::sort(result.states.begin(), result.states.end(),
                  [](BlockState const& a, BlockState const& b) { return a.key < b.key; });
        return result;
    }
    Rule const& rule = found->second;
    std::map<std::string, std::string> derived; // when 条件按 Java 原键判断，作用于输出
    for (Rule::When const& condition : rule.when) {
        for (BlockState const& state : states) {
            if (state.key != condition.key || state.value != condition.is) continue;
            for (auto const& [key, value] : condition.set) derived[key] = value;
        }
    }
    std::map<std::string, std::string> merged;
    for (BlockState const& state : states) {
        auto const renamed = rule.rename.find(state.key);
        if (renamed == rule.rename.end()) {
            merged[state.key] = state.value;
            continue;
        }
        auto const mapped = renamed->second.second.find(state.value);
        if (mapped == renamed->second.second.end()) {
            result.droppedKeys.push_back(state.key);
            continue;
        }
        merged[renamed->second.first] = mapped->second;
    }
    for (auto const& [key, value] : rule.add) merged[key] = value;
    for (auto const& [key, value] : derived) merged[key] = value;
    for (std::string const& key : rule.drop) {
        if (merged.erase(key) != 0) result.droppedKeys.push_back(key);
    }
    result.states.reserve(merged.size());
    for (auto const& [key, value] : merged) result.states.push_back(BlockState{key, value});
    return result;
}

BlockMapResult BlockMap::mapStateString(std::string_view javaState) const {
    std::string name;
    std::vector<BlockState> states;
    if (!parseStateString(javaState, name, states)) {
        BlockMapResult failed;
        failed.kind = BlockKind::Unmapped;
        return failed;
    }
    return map(name, states);
}

} // namespace rupina::structures
