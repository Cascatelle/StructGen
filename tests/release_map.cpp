// 离线回归：每个正式版均加载、逐行查找；输出稳定摘要供 Python 独立复核。
#include "structures/ReleaseBlockMap.h"
#include "structures/BlockMap.h"
#include <nlohmann/json.hpp>

#include <array>
#include <atomic>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <span>
#include <stdexcept>
#include <thread>

namespace {
namespace sg = rupina::structures;
namespace fs = std::filesystem;
using View = std::string_view;
using Status = sg::ReleaseStatus;
using Table = std::shared_ptr<sg::ReleaseBlockMap const>;
constexpr View target = "1.26.60";

struct LegacyCounters {
    std::uint64_t mapped{}, filtered{}, dropped{}, unmapped{}, states{}, droppedKeys{}, extras{};
};

struct RowSink {
    std::vector<std::string> keys;
    std::vector<sg::ReleaseTranslation> translations;
};

void collectRow(void* context, sg::ReleaseRowView const& row) {
    auto& sink = *static_cast<RowSink*>(context);
    sink.keys.emplace_back(row.key);
    sink.translations.push_back(row.translation);
}

void check(bool ok, char const* why) {
    if (!ok) throw std::runtime_error(why);
}

void digest(std::uint64_t& hash, View value) {
    auto const size = static_cast<std::uint64_t>(value.size());
    for (unsigned i = 0; i < 8; ++i) {
        hash ^= size >> (i * 8);
        hash *= 1099511628211ull;
    }
    for (unsigned char byte : value) {
        hash ^= byte;
        hash *= 1099511628211ull;
    }
}

void digest(std::uint64_t& hash, std::uint64_t value) {
    for (unsigned i = 0; i < 8; ++i) {
        hash ^= value >> (i * 8);
        hash *= 1099511628211ull;
    }
}

bool sameTranslation(sg::ReleaseTranslation const& a, sg::ReleaseTranslation const& b) {
    return a.primary == b.primary && a.extra == b.extra && a.status == b.status && a.origin == b.origin
        && a.shared == b.shared;
}

std::uint64_t legacyDigest(Table const& table, sg::BlockMap const& map, LegacyCounters& counters) {
    std::uint64_t hash = 1469598103934665603ull;
    for (std::size_t i = 0; i < table->size(); ++i) {
        auto const key = table->keyAt(i);
        auto const result = map.mapStateString(key);
        digest(hash, static_cast<std::uint64_t>(result.kind));
        digest(hash, result.name);
        digest(hash, static_cast<std::uint64_t>(result.states.size()));
        for (auto const& state : result.states) {
            digest(hash, state.key);
            digest(hash, state.value);
        }
        digest(hash, static_cast<std::uint64_t>(result.droppedKeys.size()));
        for (auto const& dropped : result.droppedKeys) digest(hash, dropped);
        digest(hash, static_cast<std::uint64_t>(result.extra.has_value()));
        if (result.extra) {
            digest(hash, result.extra->name);
            digest(hash, static_cast<std::uint64_t>(result.extra->states.size()));
            for (auto const& state : result.extra->states) {
                digest(hash, state.key);
                digest(hash, state.value);
            }
        }
        switch (result.kind) {
        case sg::BlockKind::Mapped: ++counters.mapped; break;
        case sg::BlockKind::Filtered: ++counters.filtered; break;
        case sg::BlockKind::Dropped: ++counters.dropped; break;
        case sg::BlockKind::Unmapped: ++counters.unmapped; break;
        }
        counters.states += result.states.size();
        counters.droppedKeys += result.droppedKeys.size();
        counters.extras += result.extra.has_value();
    }
    return hash;
}

Table openTable(fs::path const& root, View version) {
    std::string error;
    auto table = sg::ReleaseBlockMap::open(root, version, target, error);
    if (!table) throw std::runtime_error(error);
    check(table->javaVersion() == version && table->bedrockVersion() == target, "打开了错误版本");
    return table;
}

void checkBlockApis(Table const& rows, Table const& c, View rail, View slab,
                    std::array<sg::BlockState, 2> const& unorderedStates) {
    auto const railHandle = c->resolveBlock("rail");
    check(railHandle.valid(), "方块句柄解析失败");
    check(sameTranslation(railHandle.translate(unorderedStates), c->translate(rail)), "方块句柄状态翻译不一致");
    check(sameTranslation(railHandle.translate(rail), c->translate(rail)), "方块句柄字符串翻译不一致");
    check(!c->resolveBlock("minecraft:not_a_block").valid(), "未知方块句柄有效");
    check(c->prefetchBlock("minecraft:stone") && !c->prefetchBlock("minecraft:not_a_block"), "预加载结果异常");
    std::array<View, 2> batchKeys{rail, slab};
    std::array<sg::ReleaseTranslation, 2> batch{};
    c->translateBatch(batchKeys, batch);
    check(sameTranslation(batch[0], c->translate(rail)) && sameTranslation(batch[1], c->translate(slab)),
          "批量翻译不一致");
    RowSink sink;
    rows->forEachRow(collectRow, &sink);
    check(sink.keys.size() == rows->size(), "顺序遍历行数不符");
    for (std::size_t i = 0; i < sink.keys.size(); ++i) {
        check(sink.keys[i] == rows->keyAt(i), "顺序遍历不是字典序");
        check(sameTranslation(sink.translations[i], rows->lookup(sink.keys[i])), "顺序遍历翻译不一致");
    }
}

void checkVersions(fs::path const& root) {
    auto const earliest = openTable(root, "1.0");
    auto const old = openTable(root, "1.12.2");
    auto const a = openTable(root, "1.13");
    auto const b = openTable(root, "1.14");
    auto const c = openTable(root, "1.17");
    auto const latest = openTable(root, "26.4.1");
    check(earliest->lookup("157:0").status == Status::UnknownInput, "激活铁轨提前出现");
    check(earliest->lookup("95:0").status == Status::UnknownInput, "锁箱误译为染色玻璃");
    check(old->lookup("2:0").primary == "minecraft:grass_block", "旧版草方块");
    check(old->lookup("27:11").primary == "minecraft:golden_rail[rail_data_bit=1,rail_direction=3]", "旧动力铁轨");
    check(a->translate("grass").primary == "minecraft:short_grass", "现代草丛");
    constexpr View slab = "stone_slab[waterlogged=false,type=bottom]";
    check(a->translate(slab).primary.starts_with("minecraft:smooth_stone_slab["), "旧半砖");
    check(b->translate(slab).primary.starts_with("minecraft:normal_stone_slab["), "新半砖");
    check(b->translate("rail[shape=north_east]").primary == "minecraft:rail[rail_direction=9]", "弯轨");
    constexpr View rail = "rail[waterlogged=true,shape=north_east]";
    check(b->translate(rail).status == Status::UnknownInput, "1.14 不应识别含水铁轨");
    check(c->translate(rail).extra == "minecraft:water[liquid_depth=0]", "水层丢失");
    check(c->translate("rail[shape=north_east,shape=north_east]").status == Status::UnknownInput, "重复属性");
    std::array<sg::BlockState, 2> unorderedStates{{{"waterlogged", "true"}, {"shape", "north_east"}}};
    check(sameTranslation(c->translate("rail", unorderedStates), c->translate(rail)), "直接状态翻译不一致");
    checkBlockApis(earliest, c, rail, slab, unorderedStates);
    check(sameTranslation(a->translate("grass", std::span<sg::BlockState const>{}), a->translate("grass")),
          "无状态直接翻译不一致");
    std::vector<sg::BlockState> manyStates;
    for (int i = 0; i < 20; ++i) manyStates.push_back({"key" + std::to_string(i), std::string(40, 'x')});
    check(a->translate("unknown_block", manyStates).status == Status::UnknownInput, "多属性回退路径异常");
    std::vector<sg::BlockState> longState{{"key", std::string(600, 'x')}};
    check(a->translate("unknown_block", longState).status == Status::UnknownInput, "长属性回退路径异常");
    check(latest->translate("brittle_ice[age=0]").status == Status::Unmapped, "不能猜测新版目标");
    check(latest->translate("test_block[mode=start]").status == Status::Unmapped, "测试块应显式未映射");
    std::string error;
    for (auto version : {"1.26.70", "1.26.20", "../1.26.60", ""})
        check(!sg::ReleaseBlockMap::open(root, "1.14", version, error) && !error.empty(), "错误目标回退");
    check(!sg::ReleaseBlockMap::open(root, "1.14-pre1", target, error), "非正式版回退");
    std::atomic<bool> ok{true};
    constexpr unsigned iterations = 10000;
    auto read = [&](Table const& t, View expected) {
        for (unsigned i = 0; i < iterations; ++i) if (!t->translate(slab).primary.starts_with(expected)) ok = false;
    };
    std::jthread first(read, a, "minecraft:smooth_stone_slab[");
    std::jthread second(read, b, "minecraft:normal_stone_slab[");
    first.join();
    second.join();
    check(ok, "并发串档");
}

// 与 Python 一致的 32 位 FNV-1a，域之间加零分隔，避免只比较命中条数。
void mix(std::uint32_t& sum, View value) {
    constexpr std::uint32_t prime = 16777619u;
    for (unsigned char c : value) sum = (sum ^ c) * prime;
    sum *= prime;
}

std::uint32_t verify(Table const& table) {
    constexpr std::array<View, 7> states{"unknown_input", "candidate", "rail", "unmapped", "context_required", "filtered", "dropped"};
    constexpr std::array<View, 4> origins{"", "default", "legacy", "context"};
    std::uint32_t sum = 2166136261u;
    check(table->keyAt(table->size()).empty(), "越界枚举");
    for (std::size_t i = 0; i < table->size(); ++i) {
        View key = table->keyAt(i);
        auto const row = table->lookup(key);
        check(row.status != Status::UnknownInput, "枚举键未命中");
        mix(sum, key);
        mix(sum, row.primary);
        mix(sum, row.extra);
        mix(sum, states.at(static_cast<unsigned>(row.status)));
        mix(sum, origins.at(static_cast<unsigned>(row.origin)));
        mix(sum, row.shared ? "shared" : "");
    }
    return sum;
}

void verifyAll(fs::path const& root, sg::BlockMap const& map) {
    auto const doc = nlohmann::json::parse(std::ifstream(root / "releases" / target / "index.json"));
    std::size_t rows = 0;
    std::uint64_t legacyAggregate = 1469598103934665603ull;
    LegacyCounters counters;
    for (auto const& [name, entry] : doc.at("profiles").items()) {
        auto table = openTable(root, name);
        check(entry.at("count") == table->size(), "行数不符");
        rows += table->size();
        digest(legacyAggregate, legacyDigest(table, map, counters));
        std::clog << "profile " << name << ' ' << table->size() << ' ' << verify(table) << '\n';
    }
    std::clog << "profiles=" << doc.at("profiles").size() << " rows=" << rows << '\n';
    std::clog << "legacy_rows=" << counters.mapped + counters.filtered + counters.unmapped + counters.dropped
              << " legacy_digest=" << legacyAggregate << " mapped=" << counters.mapped
              << " filtered=" << counters.filtered << " dropped=" << counters.dropped
              << " unmapped=" << counters.unmapped << " states=" << counters.states
              << " dropped_keys=" << counters.droppedKeys << " extras=" << counters.extras << '\n';
}
} // namespace

void runBenchmark(std::filesystem::path const& root, rupina::structures::BlockMap const& map);

int main(int argc, char** argv) {
    try {
        bool const benchmarkOnly = argc == 3 && std::string_view(argv[2]) == "--bench";
        if (argc != 2 && !benchmarkOnly)
            throw std::runtime_error("用法：sg_release_test <data/blockmap> [--bench]");
        fs::path const root = argv[1];
        std::string error;
        sg::BlockMap map;
        check(map.load(root / "blockmap.json", error), "源头表加载失败");
        if (!benchmarkOnly) {
            checkVersions(root);
            verifyAll(root, map);
        }
        runBenchmark(root, map);
        if (benchmarkOnly) std::clog << "PASS: cold benchmark-only run\n";
        else std::clog << "PASS: release maps, strict versioning, parallel reads, rail layers\n";
        return 0;
    } catch (std::exception const& e) {
        std::cerr << "FAIL: " << e.what() << '\n';
        return 1;
    }
}
