// BlockMap 实现：预编译 blockmap.json 与 state_families.json 的规则，
// 查询时只读映射、在结果容器上合并状态，不再构造临时 std::map 或解释 JSON 结构。
#include "structures/BlockMap.h"

#include "structures/BlockMapInternal.h"

#include <algorithm>
#include <array>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace rupina::structures {
namespace {
using detail::CompiledFamily;
using detail::CompiledMap;
using detail::CompiledRule;
using detail::CompiledStateRule;
using detail::FlatMap;
using View = std::string_view;

struct StateView {
    View key;
    View value;
};

class StateList {
    static constexpr std::size_t kInline = 16;
    std::array<StateView, kInline> mInline{};
    std::vector<StateView> mHeap;
    std::size_t mSize = 0;

public:
    void push(View key, View value) {
        StateView const state{key, value};
        if (mHeap.empty() && mSize < kInline) {
            mInline[mSize++] = state;
            return;
        }
        if (mHeap.empty()) {
            mHeap.reserve(kInline * 2);
            mHeap.insert(mHeap.end(), mInline.begin(), mInline.begin() + mSize);
        }
        mHeap.push_back(state);
        ++mSize;
    }

    StateView const& at(std::size_t index) const { return mHeap.empty() ? mInline[index] : mHeap[index]; }
    std::size_t size() const noexcept { return mSize; }
};

void sortStates(std::vector<BlockState>& states) {
    std::sort(states.begin(), states.end(), [](BlockState const& a, BlockState const& b) { return a.key < b.key; });
}

View shortName(View name) {
    auto const colon = name.find(':');
    return colon == View::npos ? name : name.substr(colon + 1);
}

bool endsWith(View text, View suffix) {
    return text.size() >= suffix.size() && text.substr(text.size() - suffix.size()) == suffix;
}

bool parseStateView(View text, View& name, StateList& states) {
    auto const open = text.find('[');
    if (open == View::npos) {
        name = text;
        return !name.empty();
    }
    if (text.back() != ']' || open == 0) return false;
    name = text.substr(0, open);
    View const body = text.substr(open + 1, text.size() - open - 2);
    std::size_t start = 0;
    while (start < body.size()) {
        auto const comma = body.find(',', start);
        auto const pair = body.substr(start, comma == View::npos ? View::npos : comma - start);
        auto const equal = pair.find('=');
        if (equal == View::npos) return false;
        states.push(pair.substr(0, equal), pair.substr(equal + 1));
        if (comma == View::npos) break;
        start = comma + 1;
    }
    return true;
}

std::string typedValue(CompiledStateRule const& rule, View value) {
    if (rule.type == detail::ValueKind::Bool) return (value == "1" || value == "true") ? "1" : "0";
    if (rule.type == detail::ValueKind::Int) {
        try {
            return std::to_string(std::stoll(std::string(value)));
        } catch (std::exception const&) {
            return std::string(value);
        }
    }
    return std::string(value);
}

void pushState(BlockMapResult& out, View key, View value) {
    out.states.push_back(BlockState{std::string(key), std::string(value)});
}

void assignState(BlockMapResult& out, View key, View value) {
    for (auto& state : out.states) {
        if (View(state.key) != key) continue;
        if (value.empty()) state.value.clear();
        else state.value.assign(value.data(), value.size());
        return;
    }
    pushState(out, key, value);
}

bool eraseState(BlockMapResult& out, View key) {
    for (std::size_t i = 0; i < out.states.size(); ++i) {
        if (View(out.states[i].key) != key) continue;
        out.states.erase(out.states.begin() + static_cast<std::ptrdiff_t>(i));
        return true;
    }
    return false;
}

void dropKey(BlockMapResult& out, View key) { out.droppedKeys.emplace_back(key); }

void applyGlobal(CompiledMap const& impl, View key, View value, BlockMapResult& out) {
    auto const* rule = impl.global.find(key);
    if (!rule || rule->drop) {
        dropKey(out, key);
        return;
    }
    auto const target = rule->to.empty() ? key : View(rule->to);
    if (!rule->map.empty()) {
        auto const* mapped = rule->map.find(value);
        if (!mapped) {
            dropKey(out, key);
            return;
        }
        assignState(out, target, *mapped);
        return;
    }
    auto const typed = typedValue(*rule, value);
    assignState(out, target, typed);
}

void applyGlobalOnly(CompiledMap const& impl, StateList const& states, BlockMapResult& out) {
    for (std::size_t i = 0; i < states.size(); ++i) {
        auto const& state = states.at(i);
        auto const* rule = impl.global.find(state.key);
        if (!rule || rule->drop) {
            dropKey(out, state.key);
            continue;
        }
        auto const target = rule->to.empty() ? state.key : View(rule->to);
        if (!rule->map.empty()) {
            auto const* mapped = rule->map.find(state.value);
            if (!mapped) dropKey(out, state.key);
            else pushState(out, target, *mapped);
            continue;
        }
        auto const typed = typedValue(*rule, state.value);
        pushState(out, target, typed);
    }
}

void mapWithFamily(CompiledMap const& impl, CompiledFamily const& family, StateList const& states,
                   BlockMapResult& out) {
    out.states.reserve(states.size() * 2 + family.add.size() + 1);
    for (auto const& entry : family.add.entries()) assignState(out, View(entry.key), View(entry.value));
    for (std::size_t i = 0; i < states.size(); ++i) {
        auto const& state = states.at(i);
        auto const* rule = family.java.find(state.key);
        if (!rule) {
            applyGlobal(impl, state.key, state.value, out);
            continue;
        }
        if (rule->drop) {
            dropKey(out, state.key);
            continue;
        }
        auto const target = rule->to.empty() ? state.key : View(rule->to);
        if (!rule->map.empty()) {
            auto const* mapped = rule->map.find(state.value);
            if (!mapped) dropKey(out, state.key);
            else assignState(out, target, *mapped);
            continue;
        }
        auto const typed = typedValue(*rule, state.value);
        assignState(out, target, typed);
    }
}

void mapWithRule(CompiledRule const& rule, StateList const& states, BlockMapResult& out) {
    out.states.reserve(states.size() * 2 + rule.add.size() + rule.when.size() * 4);
    for (auto const& entry : rule.add.entries()) assignState(out, View(entry.key), View(entry.value));
    for (std::size_t i = 0; i < states.size(); ++i) {
        auto const& state = states.at(i);
        auto const* renamed = rule.rename.find(state.key);
        if (!renamed) {
            assignState(out, state.key, state.value);
            continue;
        }
        auto const* mapped = renamed->map.find(state.value);
        if (!mapped) {
            dropKey(out, state.key);
            continue;
        }
        assignState(out, View(renamed->to), *mapped);
    }
    for (auto const& condition : rule.when) {
        for (std::size_t i = 0; i < states.size(); ++i) {
            auto const& state = states.at(i);
            if (state.key != condition.key || state.value != condition.is) continue;
            for (auto const& entry : condition.set.entries())
                assignState(out, View(entry.key), View(entry.value));
        }
    }
    for (auto const& key : rule.drop) {
        if (eraseState(out, key)) dropKey(out, key);
    }
}

std::string doubleName(CompiledMap const& impl, View name) {
    if (auto const* overrideName = impl.doubleNames.find(name)) return *overrideName;
    std::string out(name);
    constexpr View cutCopper = "cut_copper_slab";
    auto const copper = out.find(cutCopper);
    if (copper != std::string::npos) {
        out.replace(copper, cutCopper.size(), "double_cut_copper_slab");
        return out;
    }
    if (endsWith(out, "_slab")) out.replace(out.size() - 5, 5, "_double_slab");
    return out;
}

CompiledFamily const* familyOf(CompiledMap const& impl, View name) {
    auto const index = impl.matcher.find(shortName(name));
    return index == detail::kNoFamily ? nullptr : &impl.families[index];
}

BlockMapResult mapView(CompiledMap const& impl, View javaName, StateList const& states) {
    BlockMapResult result;
    auto const* info = impl.names.find(javaName);
    if (!info || info->kind == detail::NameKind::Unmapped) return result;
    if (info->kind == detail::NameKind::Dropped) {
        result.kind = BlockKind::Dropped;
        return result;
    }
    if (info->kind == detail::NameKind::Filtered) {
        result.kind = BlockKind::Filtered;
        return result;
    }
    result.kind = BlockKind::Mapped;
    result.name = info->target;
    bool isDouble = false;
    bool waterlogged = false;
    for (std::size_t i = 0; i < states.size(); ++i) {
        auto const& state = states.at(i);
        if (state.key == "type" && state.value == "double") isDouble = true;
        if (state.key == "waterlogged" && state.value == "true") waterlogged = true;
    }
    if (isDouble && (impl.doubleNames.find(javaName) != nullptr || endsWith(javaName, "_slab"))) {
        result.name = doubleName(impl, javaName);
        for (std::size_t i = 0; i < states.size(); ++i) dropKey(result, states.at(i).key);
        return result;
    }
    if (auto const* family = familyOf(impl, javaName)) {
        mapWithFamily(impl, *family, states, result);
    } else if (auto const* rule = impl.rules.find(javaName)) {
        mapWithRule(*rule, states, result);
    } else {
        applyGlobalOnly(impl, states, result);
    }
    sortStates(result.states);
    bool const aquatic = javaName == "minecraft:kelp" || javaName == "minecraft:kelp_plant"
                      || javaName == "minecraft:seagrass" || javaName == "minecraft:tall_seagrass"
                      || javaName == "minecraft:bubble_column";
    if (waterlogged || aquatic) {
        result.extra = BlockMapExtra{"minecraft:water", {BlockState{"liquid_depth", "0"}}};
    }
    return result;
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
    auto impl = detail::loadCompiled(path, message);
    if (!impl) return false;
    mFallback = impl->fallback;
    mImpl = std::move(impl);
    return true;
}

bool BlockMap::loaded() const { return mImpl != nullptr; }
size_t BlockMap::nameCount() const { return mImpl ? mImpl->nameMapCount : 0; }
size_t BlockMap::ruleCount() const { return mImpl ? mImpl->rules.size() : 0; }
size_t BlockMap::familyCount() const { return mImpl ? mImpl->families.size() : 0; }

std::string const& BlockMap::fallback() const { return mFallback; }

BlockMapResult BlockMap::map(std::string_view javaName, std::span<BlockState const> states) const {
    if (!mImpl) return {};
    StateList parsed;
    for (auto const& state : states) parsed.push(state.key, state.value);
    return mapView(*mImpl, javaName, parsed);
}

BlockMapResult BlockMap::mapStateString(std::string_view javaState) const {
    if (!mImpl) return {};
    View name;
    StateList states;
    if (!parseStateView(javaState, name, states)) return {};
    return mapView(*mImpl, name, states);
}

} // namespace rupina::structures
