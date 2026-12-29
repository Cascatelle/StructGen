#include "structures/BlockMapInternal.h"

#include <nlohmann/json.hpp>

#include <cstring>
#include <fstream>
#include <stdexcept>
#include <utility>

namespace rupina::structures::detail {
namespace {
using Json = nlohmann::json;

std::vector<std::string> toStringArray(Json const& node) {
    std::vector<std::string> out;
    if (!node.is_array()) return out;
    for (auto const& item : node) {
        if (item.is_string()) out.push_back(item.get<std::string>());
    }
    return out;
}

void addStringMap(Json const& node, FlatMap<std::string>& out) {
    if (node.is_object()) {
        for (auto const& item : node.items()) {
            if (item.value().is_string()) out.add(item.key(), item.value().get<std::string>());
            else if (item.value().is_boolean()) out.add(item.key(), item.value().get<bool>() ? "1" : "0");
            else if (item.value().is_number()) out.add(item.key(), std::to_string(item.value().get<long long>()));
        }
    }
    out.build();
}

bool parseStateRule(Json const& node, CompiledStateRule& rule) {
    if (!node.is_object()) return false;
    rule.drop = node.value("drop", false);
    rule.to = node.value("to", std::string{});
    auto const type = node.value("type", std::string{});
    if (type == "bool") rule.type = ValueKind::Bool;
    else if (type == "int") rule.type = ValueKind::Int;
    else rule.type = ValueKind::String;
    if (node.contains("map")) addStringMap(node["map"], rule.map);
    else rule.map.build();
    return true;
}

void parseRule(Json const& node, CompiledRule& rule) {
    rule.drop = toStringArray(node.value("drop", Json::array()));
    if (node.contains("add")) addStringMap(node["add"], rule.add);
    else rule.add.build();
    if (node.contains("rename") && node["rename"].is_object()) {
        for (auto const& item : node["rename"].items()) {
            if (!item.value().is_array() || item.value().size() < 2) continue;
            CompiledRename rename;
            rename.to = item.value().at(0).get<std::string>();
            if (item.value().at(1).is_object()) addStringMap(item.value().at(1), rename.map);
            else rename.map.build();
            rule.rename.add(item.key(), std::move(rename));
        }
    }
    rule.rename.build();
    if (node.contains("when") && node["when"].is_array()) {
        for (auto const& cond : node["when"]) {
            CompiledWhen when;
            when.key = cond.value("key", std::string{});
            when.is = cond.value("is", std::string{});
            if (cond.contains("set")) addStringMap(cond["set"], when.set);
            else when.set.build();
            if (!when.key.empty() && !when.set.empty()) rule.when.push_back(std::move(when));
        }
    }
}

void applyKind(FlatMap<NameInfo>& names, View name, NameKind kind) {
    if (auto* existing = names.findMutable(name)) {
        if (kind == NameKind::Dropped) existing->kind = NameKind::Dropped;
        else if (existing->kind != NameKind::Dropped) existing->kind = kind;
        return;
    }
    NameInfo info;
    info.kind = kind;
    names.add(std::string(name), std::move(info));
}

bool parseNameMap(Json const& names, CompiledMap& out) {
    for (auto const& item : names.items()) {
        Json const& value = item.value();
        if (value.is_array() && !value.empty() && value.at(0).is_string()) {
            NameInfo info;
            info.target = value.at(0).get<std::string>();
            info.kind = NameKind::Mapped;
            out.names.add(item.key(), std::move(info));
            ++out.nameMapCount;
        } else if (value.is_string()) {
            NameInfo info;
            info.target = value.get<std::string>();
            info.kind = NameKind::Mapped;
            out.names.add(item.key(), std::move(info));
            ++out.nameMapCount;
        }
    }
    return out.nameMapCount != 0;
}

void addExact(FamilyMatcher& matcher, View pattern, std::uint32_t family) {
    if (auto* existing = matcher.exact.findMutable(pattern)) {
        *existing = std::min(*existing, family);
        return;
    }
    matcher.exact.add(std::string(pattern), family);
}

void addPattern(FamilyMatcher& matcher, View pattern, std::uint32_t family) {
    if (!pattern.empty() && pattern.front() == '*') {
        auto const text = pattern.substr(1);
        if (text.empty()) matcher.anySuffix.push_back(MatchPattern{std::string(text), family});
        else {
            matcher.suffix[static_cast<unsigned char>(text.back())].push_back(
                MatchPattern{std::string(text), family});
        }
    }
    if (!pattern.empty() && pattern.back() == '*') {
        auto const text = pattern.substr(0, pattern.size() - 1);
        if (!text.empty()) {
            matcher.prefix[static_cast<unsigned char>(text.front())].push_back(
                MatchPattern{std::string(text), family});
        }
    }
    // 旧实现即使前缀/后缀分支未命中，最后仍会把 pattern 当作精确名比较一次。
    addExact(matcher, pattern, family);
}

bool loadFamilies(std::filesystem::path const& path, CompiledMap& out) {
    std::ifstream stream(path, std::ios::binary);
    if (!stream) return false;
    try {
        Json const doc = Json::parse(stream);
        std::vector<CompiledFamily> families;
        FamilyMatcher matcher;
        FlatMap<CompiledStateRule> global;
        FlatMap<std::string> doubleNames;
        for (auto const& item : doc.at("families").items()) {
            CompiledFamily family;
            family.name = item.key();
            auto const patterns = toStringArray(item.value().value("match", Json::array()));
            if (item.value().contains("add")) addStringMap(item.value()["add"], family.add);
            else family.add.build();
            if (item.value().contains("java") && item.value()["java"].is_object()) {
                for (auto const& rule : item.value()["java"].items()) {
                    CompiledStateRule parsed;
                    if (parseStateRule(rule.value(), parsed)) family.java.add(rule.key(), std::move(parsed));
                }
            }
            family.java.build();
            if (patterns.empty()) continue;
            auto const index = static_cast<std::uint32_t>(families.size());
            families.push_back(std::move(family));
            for (auto const& pattern : patterns) addPattern(matcher, pattern, index);
        }
        if (doc.contains("global") && doc["global"].is_object()) {
            for (auto const& item : doc["global"].items()) {
                CompiledStateRule rule;
                if (parseStateRule(item.value(), rule)) global.add(item.key(), std::move(rule));
            }
        }
        global.build();
        if (doc.contains("nameOverrides") && doc["nameOverrides"].is_object()) {
            for (auto const& item : doc["nameOverrides"].items()) {
                if (item.value().is_object() && item.value().contains("name"))
                    doubleNames.add(item.key(), item.value()["name"].get<std::string>());
            }
        }
        doubleNames.build();
        matcher.exact.build();
        out.families = std::move(families);
        out.matcher = std::move(matcher);
        out.global = std::move(global);
        out.doubleNames = std::move(doubleNames);
        return true;
    } catch (std::exception const&) {
        return false;
    }
}

} // namespace

std::uint64_t hashText(View text) noexcept {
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

std::shared_ptr<CompiledMap> loadCompiled(std::filesystem::path const& path, std::string& message) {
    std::ifstream stream(path, std::ios::binary);
    if (!stream) {
        message = "打不开映射表：" + path.generic_string();
        return {};
    }
    try {
        Json const doc = Json::parse(stream);
        if (!doc.contains("version") || doc["version"].get<int>() != 1) {
            message = "映射表版本不支持（期望 1）：" + path.generic_string();
            return {};
        }
        auto out = std::make_shared<CompiledMap>();
        if (!parseNameMap(doc.at("nameMap"), *out)) {
            message = "映射表里没有任何方块名：" + path.generic_string();
            return {};
        }
        if (doc.contains("states") && doc["states"].is_object()) {
            for (auto const& item : doc["states"].items()) {
                CompiledRule rule;
                parseRule(item.value(), rule);
                out->rules.add(item.key(), std::move(rule));
            }
        }
        auto const applyList = [&](char const* key, NameKind kind) {
            if (!doc.contains(key) || !doc[key].is_array()) return;
            for (auto const& value : doc[key]) {
                if (value.is_string()) applyKind(out->names, value.get<std::string>(), kind);
            }
        };
        applyList("drop", NameKind::Dropped);
        applyList("filter", NameKind::Filtered);
        applyList("connectors", NameKind::Filtered);
        out->names.build();
        out->rules.build();
        out->fallback = doc.value("fallback", std::string("minecraft:stone"));
        (void)loadFamilies(path.parent_path() / BlockMap::kFamiliesFile, *out);
        return out;
    } catch (std::exception const& error) {
        // 只允许在加载边界收异常：转成"降级"而不是崩。
        message = "映射表 JSON 解析失败：" + path.generic_string() + "：" + error.what();
        return {};
    }
}

} // namespace rupina::structures::detail
