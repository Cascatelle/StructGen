#pragma once

#include "structures/BlockMap.h"

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <span>
#include <string>
#include <string_view>

namespace rupina::structures {

// Candidate 是跨版映射候选，不等于 BDS 已回读。落块仍必须经过宿主的实测门。
enum class ReleaseStatus : std::uint8_t {
    UnknownInput, Candidate, Rail, Unmapped, ContextRequired, Filtered, Dropped
};

enum class ReleaseOrigin : std::uint8_t { Explicit, Default, Legacy, LegacyContext };

// 所有视图只在持有对应 ReleaseBlockMap 时有效；长期保存请复制到自己的字符串。
struct ReleaseTranslation {
    std::string_view primary;
    std::string_view extra;
    ReleaseStatus status = ReleaseStatus::UnknownInput;
    ReleaseOrigin origin = ReleaseOrigin::Explicit;
    bool shared = false; // 同版本另一个输入也得到这对主层/水层；不暗示无损。
};

struct ReleaseRowView {
    std::string_view key;
    ReleaseTranslation translation;
};
using ReleaseRowVisitor = void (*)(void* context, ReleaseRowView const& row);

// 一实例一对版本，不依赖 setBlockmapProfile 或进程环境。装载后可跨线程并发只读。
class ReleaseBlockMap {
    struct Data;
    std::shared_ptr<Data const> mData;
    explicit ReleaseBlockMap(std::shared_ptr<Data const> data);

public:
    // 一个已解析/缓存方块组句柄。句柄持有映射数据，destroy map 后视图仍有效直到句柄销毁。
    // v2 直接查该组，跳过方块级索引；v1 作为兼容回退仍查完整表。
    class BlockHandle {
        std::shared_ptr<Data const> mData;
        void const* mGroup = nullptr;
        std::string mName;
        BlockHandle(std::shared_ptr<Data const> data, void const* group, std::string name);
        friend class ReleaseBlockMap;

    public:
        BlockHandle() = default;
        bool valid() const noexcept { return static_cast<bool>(mData); }
        std::string_view name() const noexcept { return mName; }
        ReleaseTranslation translate(std::span<BlockState const> states) const;
        ReleaseTranslation translate(std::string_view javaState) const;
    };

    // root 指向 data/blockmap。源或目标未安装、索引损坏均返回空，不静默回落。
    static std::shared_ptr<ReleaseBlockMap const> open(std::filesystem::path const& root,
        std::string_view java, std::string_view bedrock, std::string& error);
    std::string_view javaVersion() const noexcept;
    std::string_view bedrockVersion() const noexcept;
    std::string_view evidence() const noexcept;
    std::size_t size() const noexcept;

    // 规范键：完整命名空间、属性按键名升序，或旧版的十进制 id:meta。
    // v1 查询无分配、无锁；v2 首次访问一个方块组时会解压并缓存该组，之后组内查询无锁。
    // v2 的容器损坏/读取失败可能抛异常，因此不再标记 noexcept。
    ReleaseTranslation lookup(std::string_view canonicalKey) const;
    // 便捷入口：接受省略 minecraft: 或属性乱序。非法/未知输入返回 UnknownInput。
    ReleaseTranslation translate(std::string_view javaState) const;
    // 直接按名字和状态查询，语义等同于 translate(renderStateString(name, states))，
    // 但常规状态只构造在栈缓冲区，不产生临时状态字符串或属性数组分配。
    ReleaseTranslation translate(std::string_view javaName, std::span<BlockState const> states) const;
    // 按生成时的字典序枚举，越界返回空串。v2 首次枚举会加载当前版本全部方块组；
    // 完整枚举不使用懒加载。失败可能抛异常。
    std::string_view keyAt(std::size_t index) const;

    // 解析并缓存一个方块组（v2）；v1 返回兼容句柄但不会预加载。未知方块返回空句柄。
    BlockHandle resolveBlock(std::string_view javaName) const;
    // 预加载一个方块组；未知方块返回 false。v2 的读取/校验错误会抛异常。
    bool prefetchBlock(std::string_view javaName) const;
    // 按规范键字典序顺序访问全部行；v2 不逐行做哈希查询，完整枚举会加载全部组。
    void forEachRow(ReleaseRowVisitor visitor, void* context) const;
    // 批量查询；out 必须与 javaStates 等长，否则抛 std::invalid_argument。
    void translateBatch(std::span<std::string_view const> javaStates,
                        std::span<ReleaseTranslation> out) const;
};

} // namespace rupina::structures
