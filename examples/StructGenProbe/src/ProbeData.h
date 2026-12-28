// StructGenProbe 的数据层：读 StructGen 生成的 `.bin` 模板 + manifest，摊平成"世界坐标 + 调色板索引"。
//
// 这一层只依赖 StructGen 的公共头（structures/NbtTemplate.h），不碰世界 —— 证明静态库能被任意插件用。
#pragma once

#include "JavaBlockActor.h"

#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <vector>

namespace sgprobe {

struct Voxel {
    int32_t  x = 0;
    int32_t  y = 0;
    int32_t  z = 0;
    uint16_t palette = 0;   // 指向 ProbeData::palettes()
    std::string extra = "minecraft:air";
    std::optional<uint8_t> shulkerFacing;
    std::optional<JavaBlockActor> javaBlockActor;
};

class ProbeData {
public:
    // Java 预览额外读取可选的潜影盒朝向及方块实体清单。
    bool load(std::filesystem::path const& dir, std::string& message, bool javaPreview = false);

    void clear();

    bool                        loaded() const { return mLoaded; }
    size_t                      sections() const { return mSections; }
    size_t                      voxelCount() const { return mVoxels.size(); }
    size_t                      paletteCount() const { return mPalettes.size(); }
    int                         offsetY() const { return mOffsetY; }
    std::string const&          source() const { return mSource; }
    std::vector<std::string> const& palettes() const { return mPalettes; }
    std::vector<Voxel> const&       voxels() const { return mVoxels; }

private:
    bool loadExtra(std::filesystem::path const& dir, std::string& message);
    bool loadShulkerFacing(std::filesystem::path const& dir, std::string& message);
    bool loadJavaBlockActors(std::filesystem::path const& dir, std::string& message);
    bool                     mLoaded = false;
    int                      mOffsetY = 3;
    size_t                   mSections = 0;
    std::string              mSource;
    std::vector<std::string> mPalettes;
    std::vector<Voxel>       mVoxels;
};

// 默认数据目录（相对服务器运行目录）：env SGP_STRUCT_DIR 优先，否则 mods/StructGenProbe/data/structures。
std::filesystem::path defaultDataDir();

} // namespace sgprobe
