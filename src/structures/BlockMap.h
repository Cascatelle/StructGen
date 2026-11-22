// Java → Bedrock 方块名/状态映射（S1c）。
// 表在 packs/structures/blockmap.json：**我们自建的映射知识**（可入库），不含 Mojang 数据文件。
// 未映射返回 kind=Unmapped + 空名字，由调用方决定（过滤 / fallback）；绝不静默。
#pragma once

#include <cstdint>
#include <filesystem>
#include <map>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace rupina::structures {

struct BlockState {
    std::string key;
    std::string value;
};

enum class BlockKind : uint8_t {
    Mapped = 0,   // 有映射
    Filtered = 1, // 识别但不写（jigsaw / structure_block / structure_void）
    Dropped = 2,  // 识别但丢弃（air / cave_air）
    Unmapped = 3, // 表里没有 → 调用方决定（换占位 + 计数）
};

struct BlockMapResult {
    BlockKind kind = BlockKind::Unmapped;
    std::string name;                     // 映射后的 Bedrock 名；Filtered/Dropped/Unmapped 时为空
    std::vector<BlockState> states;       // 按 key 排序
    std::vector<std::string> droppedKeys; // 因 Bedrock 无对应状态而被丢弃的 Java 键（诊断/日志）
};

class BlockMap {
public:
    static constexpr char const kDefaultPath[] = "packs/structures/blockmap.json";

    // 加载失败返回 false 并写 message；调用方按 H4 降级（禁用结构、保留地形），不抛异常
    bool load(std::filesystem::path const& path, std::string& message);

    bool loaded() const { return mLoaded; }
    size_t nameCount() const { return mNames.size(); }
    size_t ruleCount() const { return mRules.size(); }
    std::string const& fallback() const { return mFallback; }

    BlockMapResult map(std::string_view javaName, std::span<BlockState const> states) const;
    BlockMapResult mapStateString(std::string_view javaState) const;

    // 一条方块的状态规则（从 blockmap.json 的 "states" 读入）；放公开区只为让 .cpp 的解析函数能引用
    struct Rule {
        struct When {
            std::string key;
            std::string is;
            std::map<std::string, std::string> set;
        };
        std::vector<std::string> drop;
        // 原键 → (新键, 值映射)；值不在映射里 → 丢弃该键
        std::map<std::string, std::pair<std::string, std::map<std::string, std::string>>> rename;
        std::map<std::string, std::string> add;
        std::vector<When> when;
    };

private:
    std::map<std::string, std::string> mNames;
    std::map<std::string, Rule> mRules;
    std::vector<std::string> mFilter;
    std::vector<std::string> mDrop;
    std::string mFallback = "minecraft:stone";
    bool mLoaded = false;
};

// "minecraft:oak_stairs[facing=north,half=top]" ↔ (name, states)；规则必须与 tools/nbt2pack.py 一致
bool parseStateString(std::string_view text, std::string& name, std::vector<BlockState>& states);
std::string renderStateString(std::string_view name, std::span<BlockState const> states);

} // namespace rupina::structures
