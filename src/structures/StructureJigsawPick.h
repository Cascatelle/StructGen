#pragma once

// 拼图装配的"从池里挑候选"（2026-11-22 从 StructureJigsawAssemble.cpp 拆出，R401 单文件 ≤400 行）：
#include "structures/StructureJigsaw.h"

#include <algorithm>
#include <cstdint>
#include <string_view>

namespace rupina::structures::jigsaw {

// 一个"能摆模板"的池元素（只留装配需要的两个字段；location 指向池表里的字符串，不拥有）
struct Candidate {
    char const* location = nullptr;
    int         weight   = 1;
};

// 池里能摆模板的元素（single / legacy_single / list）。返回条数；cap = 最多看几个。
inline int collectCandidates(VanillaPool const& pool, Candidate* out, int cap) {
    int n = 0;
    for (PoolElement const& element : pool.elements) {
        if (n >= cap) break;
        if (element.kind != PoolElementKind::Single && element.kind != PoolElementKind::LegacySingle &&
            element.kind != PoolElementKind::List)
            continue;
        if (element.location.empty()) continue;
        out[n++] = Candidate{element.location.c_str(), std::max(1, element.weight)};
    }
    return n;
}

// 按权重挑：返回候选下标（-1 = 没有可挑的）。确定性：hash(seed, 序号) 落进累计权重区间。
// 返回下标而不是指针，是为了让调用方能记住"这个候选试过了 / 读不出"（见 StructureJigsawAssemble.cpp）。
inline int pickWeightedIndex(Candidate const* list, int n, uint64_t seed, int index) {
    // 黄金比例常量（Knuth 乘法散列），只为把 hash 打散进权重区间；与装配器的其它盐互不相同。
    constexpr uint32_t kWeightMixPrime = 0x9e3779b9u;
    // 挑哪个元素用哪个盐：'JGP1'（jigsaw pick 1）。换盐会让"同 seed 同结构"整批变样。
    constexpr uint32_t kPickSalt = 0x4a475031u;
    int                total     = 0;
    for (int i = 0; i < n; ++i) total += list[i].weight;
    if (total <= 0) return -1;
    uint32_t const h   = uint32_t(seed) ^ uint32_t(seed >> 32) ^ (uint32_t(index + 1) * kPickSalt);
    int            hit = int(((h * kWeightMixPrime) >> 8) % uint32_t(total));
    for (int i = 0; i < n; ++i) {
        hit -= list[i].weight;
        if (hit < 0) return i;
    }
    return n - 1;
}

// 池 id 是不是"空池"（`minecraft:empty`）：原版语义 = 这个位置什么都不放。worldgen.json 里
// `empty` 池本就 0 个元素、且 fallback 指向自己（自指），只能按名字判 —— 只靠"池不存在"的话，
// 沿 fallback 走到它还是空池。
inline bool isEmptyPoolId(std::string_view id) {
    auto const cut = id.find(':');
    return (cut == std::string_view::npos ? id : id.substr(cut + 1)) == "empty";
}

} // namespace rupina::structures::jigsaw
