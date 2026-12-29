#include "structures/ReleaseBlockMap.h"
#include "structures/BlockMap.h"
#include "structures/ObservedStates.h"

#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>
#ifdef _WIN32
#include <windows.h>
#include <psapi.h>
#endif

namespace {
namespace sg = rupina::structures;
namespace fs = std::filesystem;
using View = std::string_view;
using Status = sg::ReleaseStatus;
using Table = std::shared_ptr<sg::ReleaseBlockMap const>;
constexpr View target = "1.26.60";

struct RowCounter {
    std::uint64_t count = 0;
};

void countRow(void* context, sg::ReleaseRowView const&) {
    ++static_cast<RowCounter*>(context)->count;
}

void check(bool ok, char const* why) {
    if (!ok) throw std::runtime_error(why);
}

bool sameTranslation(sg::ReleaseTranslation const& a, sg::ReleaseTranslation const& b) {
    return a.primary == b.primary && a.extra == b.extra && a.status == b.status && a.origin == b.origin
        && a.shared == b.shared;
}

Table openTable(fs::path const& root, View version) {
    std::string error;
    auto table = sg::ReleaseBlockMap::open(root, version, target, error);
    if (!table) throw std::runtime_error(error);
    check(table->javaVersion() == version && table->bedrockVersion() == target, "打开了错误版本");
    return table;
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

template <typename Fn>
double medianMs(int rounds, Fn&& run) {
    constexpr int capacity = 7;
    check(rounds > 0 && rounds <= capacity, "基准轮数越界");
    std::array<double, capacity> times{};
    std::uint64_t expected{};
    for (int i = 0; i < rounds; ++i) {
        auto const began = std::chrono::steady_clock::now();
        auto const result = run();
        times[i] = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - began).count();
        if (i == 0) expected = result;
        else check(result == expected, "基准输出不稳定");
    }
    std::sort(times.begin(), times.begin() + rounds);
    return times[rounds / 2];
}

struct TranslateSamples {
    std::vector<std::string> variants;
    std::vector<View> originals;
};

TranslateSamples translateSamples(Table const& table) {
    TranslateSamples out;
    auto const stride = std::max<std::size_t>(1, table->size() / 2048);
    for (std::size_t i = 0; i < table->size() && out.variants.size() < 1024; i += stride) {
        auto const key = table->keyAt(i);
        if (!key.starts_with("minecraft:") || key.find('[') == View::npos || key.back() != ']') continue;
        View body = key;
        body.remove_prefix(std::string_view("minecraft:").size());
        auto const open = body.find('[');
        if (open == View::npos) continue;
        std::vector<View> pairs;
        View fields = body.substr(open + 1, body.size() - open - 2);
        while (!fields.empty()) {
            auto const comma = fields.find(',');
            pairs.push_back(fields.substr(0, comma));
            if (comma == View::npos) break;
            fields.remove_prefix(comma + 1);
        }
        std::string variant(body.substr(0, open));
        variant += '[';
        for (auto it = pairs.rbegin(); it != pairs.rend(); ++it) {
            if (it != pairs.rbegin()) variant += ',';
            variant.append(*it);
        }
        variant += ']';
        out.variants.push_back(std::move(variant));
        out.originals.push_back(key);
    }
    check(!out.variants.empty(), "缺少翻译基准样本");
    return out;
}

#ifdef _WIN32
std::pair<double, double> memoryMb() {
    PROCESS_MEMORY_COUNTERS_EX counters{};
    if (!GetProcessMemoryInfo(GetCurrentProcess(), reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&counters),
                              sizeof(counters))) return {0.0, 0.0};
    return {static_cast<double>(counters.WorkingSetSize) / (1024.0 * 1024.0),
            static_cast<double>(counters.PeakWorkingSetSize) / (1024.0 * 1024.0)};
}
#else
std::pair<double, double> memoryMb() { return {0.0, 0.0}; }
#endif

void benchmarkOpens(fs::path const& root, Table& table) {
    using Clock = std::chrono::steady_clock;
    auto const start = Clock::now();
    table = openTable(root, "26.3");
    auto const openMs = std::chrono::duration<double, std::milli>(Clock::now() - start).count();
    std::clog << "open_26.3_ms=" << openMs << '\n';
    auto const smallStart = Clock::now();
    auto const smallRow = table->lookup("minecraft:stone");
    auto const smallMs = std::chrono::duration<double, std::milli>(Clock::now() - smallStart).count();
    check(smallRow.status != Status::UnknownInput, "v2 小方块组首次查询失败");
    std::clog << "first_small_group_lookup_ms=" << smallMs << '\n';
    constexpr View complexKey = "minecraft:redstone_wire[east=none,north=none,power=0,south=none,west=none]";
    auto const complexStart = Clock::now();
    auto const complex = table->lookup(complexKey);
    auto const complexMs = std::chrono::duration<double, std::milli>(Clock::now() - complexStart).count();
    check(complex.status != Status::UnknownInput, "v2 复杂方块组首次查询失败");
    std::clog << "first_complex_group_lookup_ms=" << complexMs << '\n';
    auto const firstMemory = memoryMb();
    std::clog << "working_set_after_first_group_mb=" << firstMemory.first
              << " peak_after_first_group_mb=" << firstMemory.second << '\n';
    constexpr int cachedRepeats = 100000;
    auto const cachedMs = medianMs(7, [&] {
        std::uint64_t sum{};
        for (int i = 0; i < cachedRepeats; ++i) {
            auto const row = table->lookup(complexKey);
            sum += row.primary.size() + row.extra.size();
        }
        return sum;
    });
    std::clog << "cached_group_lookup_ms=" << cachedMs << " queries=" << cachedRepeats
              << " ns_query=" << cachedMs * 1e6 / cachedRepeats << '\n';
    auto const reopen = medianMs(5, [&] {
        return static_cast<std::uint64_t>(openTable(root, "26.3")->size());
    });
    std::clog << "reopen_26.3_ms=" << reopen << '\n';
    auto const firstShared = openTable(root, "26.4");
    auto const shared = medianMs(5, [&] {
        return static_cast<std::uint64_t>(openTable(root, "26.4.1")->size());
    });
    std::clog << "shared_open_26.4.1_ms=" << shared << " rows=" << firstShared->size() << '\n';
}

void benchmarkHandle(Table const& table) {
    std::array<sg::BlockState, 5> wireStates{{{"east", "none"}, {"north", "none"}, {"power", "0"},
                                              {"south", "none"}, {"west", "none"}}};
    auto const handle = table->resolveBlock("minecraft:redstone_wire");
    check(handle.valid(), "基准方块句柄无效");
    constexpr int repeats = 100000;
    auto const handleMs = medianMs(7, [&] {
        std::uint64_t sum{};
        for (int repeat = 0; repeat < repeats; ++repeat) {
            auto const row = handle.translate(wireStates);
            sum += row.primary.size() + row.extra.size();
        }
        return sum;
    });
    auto const mapMs = medianMs(7, [&] {
        std::uint64_t sum{};
        for (int repeat = 0; repeat < repeats; ++repeat) {
            auto const row = table->translate("minecraft:redstone_wire", wireStates);
            sum += row.primary.size() + row.extra.size();
        }
        return sum;
    });
    std::clog << "handle_translate_ms=" << handleMs << " map_direct_translate_ms=" << mapMs
              << " queries=" << repeats << " handle_ns=" << handleMs * 1e6 / repeats
              << " map_ns=" << mapMs * 1e6 / repeats << '\n';
}

void benchmarkTranslateQueries(Table const& table) {
    auto const samples = translateSamples(table);
    for (std::size_t i = 0; i < samples.variants.size(); ++i)
        check(sameTranslation(table->translate(samples.variants[i]), table->lookup(samples.originals[i])),
              "乱序翻译与规范查询不一致");
    constexpr int lookupRepeats = 20;
    auto lookupMs = medianMs(7, [&] {
        std::uint64_t sum{};
        for (int repeat = 0; repeat < lookupRepeats; ++repeat)
            for (std::size_t i = 0; i < table->size(); ++i) {
                auto const row = table->lookup(table->keyAt(i));
                sum += row.primary.size() + row.extra.size();
            }
        return sum;
    });
    std::clog << "lookup_all_ms=" << lookupMs << " queries=" << std::uint64_t(lookupRepeats) * table->size()
              << " ns_query=" << lookupMs * 1e6 / (static_cast<double>(lookupRepeats) * table->size()) << '\n';
    auto const translateMs = medianMs(5, [&] {
        std::uint64_t sum{};
        for (std::size_t i = 0; i < table->size(); ++i) {
            auto const row = table->translate(table->keyAt(i));
            sum += row.primary.size() + row.extra.size();
        }
        return sum;
    });
    std::clog << "translate_canonical_ms=" << translateMs << " queries=" << table->size() << '\n';
    constexpr int unorderedRepeats = 100;
    auto const unorderedMs = medianMs(7, [&] {
        std::uint64_t sum{};
        for (int repeat = 0; repeat < unorderedRepeats; ++repeat)
            for (auto const& variant : samples.variants) {
                auto const row = table->translate(variant);
                sum += row.primary.size() + row.extra.size();
            }
        return sum;
    });
    std::clog << "translate_unordered_ms=" << unorderedMs
              << " queries=" << std::uint64_t(unorderedRepeats) * samples.variants.size() << '\n';
    constexpr int rowRepeats = 5;
    auto const forEachMs = medianMs(7, [&] {
        RowCounter counter;
        for (int repeat = 0; repeat < rowRepeats; ++repeat) table->forEachRow(countRow, &counter);
        return counter.count;
    });
    std::clog << "forEach_row_ms=" << forEachMs << " rows=" << std::uint64_t(rowRepeats) * table->size()
              << " ns_row=" << forEachMs * 1e6 / (static_cast<double>(rowRepeats) * table->size()) << '\n';
    benchmarkHandle(table);
}

void prepareRailKeys(Table const& table, std::vector<std::string> const& keys,
                     std::vector<std::vector<sg::BlockState>>& parsed, std::vector<std::string>& names) {
    parsed.resize(keys.size());
    names.resize(keys.size());
    for (std::size_t i = 0; i < keys.size(); ++i) {
        check(sg::parseStateString(keys[i], names[i], parsed[i]), "解析基准键失败");
        View name = names[i];
        if (name.starts_with("minecraft:")) name.remove_prefix(std::string_view("minecraft:").size());
        std::vector<sg::BlockState> reversed(parsed[i].rbegin(), parsed[i].rend());
        check(sameTranslation(table->translate(name, reversed), table->lookup(keys[i])),
              "直接状态翻译与表查询不一致");
    }
}

void benchmarkLegacy(Table const& table, sg::BlockMap const& map, std::vector<std::string> const& keys) {
    using Clock = std::chrono::steady_clock;
    constexpr int repeats = 1000, rounds = 7;
    std::vector<std::vector<sg::BlockState>> parsed;
    std::vector<std::string> names;
    prepareRailKeys(table, keys, parsed, names);
    std::array<double, rounds> old{}, fast{};
    auto ms = [](auto start) {
        return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
    };
    auto timed = [&](auto run, double& elapsed) {
        auto const began = Clock::now();
        std::size_t sum{};
        for (int j = 0; j < repeats; ++j) for (auto const& key : keys) sum += run(key);
        elapsed = ms(began);
        return sum;
    };
    auto normal = [&](auto const& key) {
        auto const result = map.mapStateString(key);
        return sg::renderStateString(result.name, result.states).size()
             + (result.extra ? sg::renderStateString(result.extra->name, result.extra->states).size() : 0);
    };
    auto indexed = [&](auto const& key) {
        auto const result = table->lookup(key);
        return result.primary.size() + result.extra.size();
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
    auto const directMs = medianMs(5, [&] {
        std::uint64_t sum{};
        for (int j = 0; j < repeats; ++j)
            for (std::size_t i = 0; i < keys.size(); ++i) {
                auto const result = map.map(names[i], parsed[i]);
                sum += sg::renderStateString(result.name, result.states).size();
                if (result.extra) sum += sg::renderStateString(result.extra->name, result.extra->states).size();
            }
        return sum;
    });
    std::clog << "legacy_direct_map_render_ms=" << directMs << '\n';
}
} // namespace

void runBenchmark(std::filesystem::path const& root, rupina::structures::BlockMap const& map) {
    Table table;
    benchmarkOpens(root, table);
    auto const keys = verifyRails(root, table, map);
    benchmarkTranslateQueries(table);
    benchmarkLegacy(table, map, keys);
    auto const memory = memoryMb();
    std::clog << "working_set_mb=" << memory.first << " peak_working_set_mb=" << memory.second << '\n';
}
