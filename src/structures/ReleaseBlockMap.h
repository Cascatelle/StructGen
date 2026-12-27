#pragma once

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <memory>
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

// 一实例一对版本，不依赖 setBlockmapProfile 或进程环境。装载后可跨线程并发只读。
class ReleaseBlockMap {
    struct Data;
    std::shared_ptr<Data const> mData;
    explicit ReleaseBlockMap(std::shared_ptr<Data const> data);

public:
    // root 指向 data/blockmap。源或目标未安装、索引损坏均返回空，不静默回落。
    static std::shared_ptr<ReleaseBlockMap const> open(std::filesystem::path const& root,
        std::string_view java, std::string_view bedrock, std::string& error);
    std::string_view javaVersion() const noexcept;
    std::string_view bedrockVersion() const noexcept;
    std::string_view evidence() const noexcept;
    std::size_t size() const noexcept;

    // 规范键：完整命名空间、属性按键名升序，或旧版的十进制 id:meta。无分配、无锁。
    ReleaseTranslation lookup(std::string_view canonicalKey) const noexcept;
    // 便捷入口：接受省略 minecraft: 或属性乱序。非法/未知输入返回 UnknownInput。
    ReleaseTranslation translate(std::string_view javaState) const;
    // 按生成时的字典序枚举，越界返回空串。可用于材质烘焙器一次性导入全部状态。
    std::string_view keyAt(std::size_t index) const noexcept;
};

} // namespace rupina::structures
