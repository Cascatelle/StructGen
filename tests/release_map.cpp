// 离线回归：每个正式版均加载、逐行查找；输出稳定摘要供 Python 独立复核。
#include "structures/ReleaseBlockMap.h"
#include "structures/BlockMap.h"
#include "structures/ObservedStates.h"
#include <nlohmann/json.hpp>

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <thread>

namespace {
namespace sg = rupina::structures;
namespace fs = std::filesystem;
using View = std::string_view;
using Status = sg::ReleaseStatus;
using Table = std::shared_ptr<sg::ReleaseBlockMap const>;
constexpr View target = "1.26.60";

void check(bool ok, char const* why) {
    if (!ok) throw std::runtime_error(why);
}

Table openTable(fs::path const& root, View version) {
    std::string error;
    auto table = sg::ReleaseBlockMap::open(root, version, target, error);
    if (!table) throw std::runtime_error(error);
    check(table->javaVersion() == version && table->bedrockVersion() == target, "打开了错误版本");
    return table;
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

void verifyAll(fs::path const& root) {
    auto const doc = nlohmann::json::parse(std::ifstream(root / "releases" / target / "index.json"));
    std::size_t rows = 0;
    for (auto const& [name, entry] : doc.at("profiles").items()) {
        auto table = openTable(root, name);
        check(entry.at("count") == table->size(), "行数不符");
        rows += table->size();
        std::clog << "profile " << name << ' ' << table->size() << ' ' << verify(table) << '\n';
    }
    std::clog << "profiles=" << doc.at("profiles").size() << " rows=" << rows << '\n';
}

std::vector<std::string> verifyRails(fs::path const& root, Table const& table, sg::BlockMap const& map) {
    std::string error;
    sg::ObservedStates observed;
    check(observed.load(root / "bedrock_states.json", error), "实测表不可用");
    std::vector<std::string> keys;
    for (std::size_t i = 0; i < table->size(); ++i) {
        auto const key = table->keyAt(i);
        auto const value = table->lookup(key);
        if (value.status != Status::Rail || value.origin != sg::ReleaseOrigin::Explicit) continue;
        auto result = map.mapStateString(key);
        check(result.kind == sg::BlockKind::Mapped, "正式规则漏铁轨");
        check(observed.gate(result.name, result.states, result.droppedKeys) == 0, "铁轨被实测门拦截");
        check(sg::renderStateString(result.name, result.states) == value.primary, "主层不一致");
        auto const extra = result.extra ? sg::renderStateString(result.extra->name, result.extra->states) : "";
        check(extra == value.extra, "附加层不一致");
        keys.emplace_back(key);
    }
    check(keys.size() == 92, "四类铁轨应有 92 种主层/水层组合");
    return keys;
}

void benchmark(fs::path const& root) {
    using Clock = std::chrono::steady_clock;
    std::string error;
    sg::BlockMap map;
    check(map.load(root / "blockmap.json", error), "源头表加载失败");
    auto const start = Clock::now();
    auto const table = openTable(root, "26.3");
    auto ms = [](auto t) { return std::chrono::duration<double, std::milli>(Clock::now() - t).count(); };
    std::clog << "open_26.3_ms=" << ms(start) << '\n';
    auto const keys = verifyRails(root, table, map);
    constexpr int repeats = 1000, rounds = 7;
    std::array<double, rounds> old{}, fast{};
    auto timed = [&](auto run, double& elapsed) {
        auto const began = Clock::now();
        std::size_t sum{};
        for (int j = 0; j < repeats; ++j) for (auto const& key : keys) sum += run(key);
        elapsed = ms(began);
        return sum;
    };
    auto normal = [&](auto const& key) {
        auto const r = map.mapStateString(key);
        return sg::renderStateString(r.name, r.states).size() +
               (r.extra ? sg::renderStateString(r.extra->name, r.extra->states).size() : 0);
    };
    auto indexed = [&](auto const& key) {
        auto const r = table->lookup(key);
        return r.primary.size() + r.extra.size();
    };
    for (int n = 0; n < rounds; ++n) {
        auto const a = n % 2 ? timed(indexed, fast[n]) : timed(normal, old[n]);
        auto const b = n % 2 ? timed(normal, old[n]) : timed(indexed, fast[n]);
        check(a == b && a, "输出长度不一致");
    }
    std::sort(old.begin(), old.end());
    std::sort(fast.begin(), fast.end());
    std::clog << "rails=92 queries=" << repeats * keys.size() << " rounds=" << rounds
              << " parse_map_render_ms=" << old[rounds / 2] << " indexed_view_ms=" << fast[rounds / 2] << '\n';
}
} // namespace

int main(int argc, char** argv) {
    try {
        if (argc != 2) throw std::runtime_error("用法：sg_release_test <data/blockmap>");
        fs::path const root = argv[1];
        checkVersions(root);
        verifyAll(root);
        benchmark(root);
        std::clog << "PASS: release maps, strict versioning, parallel reads, rail layers\n";
        return 0;
    } catch (std::exception const& e) {
        std::cerr << "FAIL: " << e.what() << '\n';
        return 1;
    }
}
