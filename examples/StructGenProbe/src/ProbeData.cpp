#include "ProbeData.h"

#include "ShulkerFacing.h"

#include "structgen.h"

#include <nlohmann/json.hpp>

#include <array>
#include <cstdlib>
#include <string_view>
#include <fstream>
#include <map>
#include <system_error>
#include <tuple>
#include <unordered_map>
#include <utility>

namespace sgprobe {
namespace {

namespace fs = std::filesystem;
using Json = nlohmann::json;

// 调色板索引是 u16（.bin 的体素索引宽度）；模板数是 484 级，状态串去重后远小于 65535。
constexpr size_t kMaxPalette = 65535;

bool readJson(fs::path const& path, Json& out, std::string& message) {
    std::ifstream stream(path);
    if (!stream) {
        message = "读不到 " + path.generic_string();
        return false;
    }
    try {
        stream >> out;
    } catch (std::exception const& error) {
        message = "JSON 解析失败 " + path.generic_string() + "：" + error.what();
        return false;
    }
    return true;
}

bool readInt32(Json const& value, int32_t& result) {
    if (!value.is_number_integer()) return false;
    if (value.is_number_unsigned() && !std::in_range<int32_t>(value.get<uint64_t>())) return false;
    auto const number = value.get<int64_t>();
    if (!std::in_range<int32_t>(number)) return false;
    result = static_cast<int32_t>(number);
    return true;
}

std::optional<JavaBlockActor> readJavaBlockActor(Json const& kind, int32_t value) {
    if (!kind.is_string() || value < 0) return std::nullopt;
    auto const& name = kind.get_ref<std::string const&>();
    using Kind = JavaBlockActor::Kind;
    auto const id = static_cast<uint8_t>(value);
    if (name == "bed" && value <= kJavaDyeMax) return JavaBlockActor{Kind::Bed, id};
    if (name == "banner" && value <= kJavaDyeMax) return JavaBlockActor{Kind::Banner, id};
    if (name == "skull" && value <= kJavaSkullRotationMax) return JavaBlockActor{Kind::Skull, id};
    if (name == "note" && value <= kJavaNoteMax) return JavaBlockActor{Kind::Note, id};
    if (name == "bookshelf" && value <= kJavaBookshelfMaskMax) return JavaBlockActor{Kind::Bookshelf, id};
    if (name == "piston" && value <= 1) return JavaBlockActor{Kind::Piston, id}; // 收回或伸出。
    return std::nullopt;
}

bool acceptsJavaActor(std::string_view state, JavaBlockActor::Kind kind) {
    auto const name = state.substr(0, state.find('['));
    using Kind = JavaBlockActor::Kind;
    if (kind == Kind::Bed) return name == "minecraft:bed";
    if (kind == Kind::Banner) return name == "minecraft:standing_banner" || name == "minecraft:wall_banner";
    if (kind == Kind::Note) return name == "minecraft:noteblock" || name == "minecraft:note_block";
    if (kind == Kind::Bookshelf) return name == "minecraft:chiseled_bookshelf";
    if (kind == Kind::Piston) return name == "minecraft:piston" || name == "minecraft:sticky_piston";
    // 床和音符盒不靠排列存储值；头颅只有向上附着时才使用旋转角。
    constexpr std::array<std::string_view, 8> skullNames{
        "minecraft:skull", "minecraft:skeleton_skull", "minecraft:wither_skeleton_skull",
        "minecraft:zombie_head", "minecraft:player_head", "minecraft:creeper_head",
        "minecraft:dragon_head", "minecraft:piglin_head",
    };
    constexpr std::string_view floorSkullState = "[facing_direction=1]";
    if (!state.ends_with(floorSkullState)) return false;
    for (auto const skull : skullNames) if (name == skull) return true;
    return false;
}

} // namespace

fs::path defaultDataDir() {
    if (char const* env = std::getenv("SGP_STRUCT_DIR"); env != nullptr && env[0] != '\0') {
        return fs::path(env);
    }
    return fs::path("mods/StructGenProbe/data/structures");
}

void ProbeData::clear() {
    mLoaded = false;
    mSections = 0;
    mSource.clear();
    mPalettes.clear();
    mVoxels.clear();
}

bool ProbeData::load(fs::path const& dir, std::string& message, bool javaPreview) {
    clear();
    Json manifest;
    if (!readJson(dir / "manifest.json", manifest, message)) return false;
    if (!manifest.contains("sections") || !manifest["sections"].is_array()) {
        message = "manifest.json 缺 sections 数组";
        return false;
    }
    mOffsetY = manifest.value("offsetY", 3);
    mSource = manifest.value("source", std::string{});
    if (javaPreview) {
        if (manifest.value("debugMappingVersion", 0) != 4) {
            message = "需要 v4 Java 映射数据；请同步 data/java-preview，不能只更新 DLL";
            return false;
        }
        auto const digest = manifest.find("sourceNbtManifestSha256");
        if (digest == manifest.end() || !digest->is_string() || digest->get_ref<std::string const&>().size() != 64 ||
            digest->get_ref<std::string const&>().find_first_not_of("0123456789abcdef") != std::string::npos) {
            message = "缺少 Java 原始 NBT 来源哈希；拒绝加载旧预览数据";
            return false;
        }
    }
    std::unordered_map<std::string, uint16_t> paletteIds;
    size_t voxelCount = 0;
    for (auto const& section : manifest["sections"]) {
        std::string const file = section.value("file", std::string{});
        if (file.empty()) {
            message = "manifest 里有 section 缺 file";
            return false;
        }
        fs::path const path = dir / file;
        structgen::NbtTemplate const tpl = structgen::loadPackTemplate(path);
        if (!tpl.ok) {
            message = "模板解析失败 " + path.generic_string() + "：" + tpl.error;
            clear();
            return false;
        }
        if (!section.contains("origin") || !section["origin"].is_array() || section["origin"].size() != 3) {
            message = "manifest 里 " + file + " 的 origin 非法";
            clear();
            return false;
        }
        int32_t const originX = section["origin"][0].get<int32_t>();
        int32_t const originY = section["origin"][1].get<int32_t>();
        int32_t const originZ = section["origin"][2].get<int32_t>();
        voxelCount += tpl.voxels.size();
        for (auto const& voxel : tpl.voxels) {
            if (voxel.blockIndex >= tpl.palette.size()) {
                message = file + " 的体素索引越界";
                clear();
                return false;
            }
            std::string const& state = tpl.palette[voxel.blockIndex];
            auto const         found = paletteIds.find(state);
            uint16_t           id = 0;
            if (found != paletteIds.end()) {
                id = found->second;
            } else {
                if (mPalettes.size() >= kMaxPalette) {
                    message = "调色板超过 65535 条";
                    clear();
                    return false;
                }
                id = static_cast<uint16_t>(mPalettes.size());
                mPalettes.push_back(state);
                paletteIds.emplace(state, id);
            }
            mVoxels.push_back(Voxel{
                originX + voxel.x,
                originY + voxel.y + mOffsetY,
                originZ + voxel.z,
                id,
            });
        }
        ++mSections;
    }
    if (mVoxels.empty()) {
        message = "manifest 里没有任何体素";
        clear();
        return false;
    }
    if (!loadExtra(dir, message) || (javaPreview && (!loadShulkerFacing(dir, message) || !loadJavaBlockActors(dir, message)))) {
        clear();
        return false;
    }
    mLoaded = true;
    return true;
}

bool ProbeData::loadExtra(fs::path const& dir, std::string& message) {
    Json doc;
    if (!readJson(dir / "extra-layer.json", doc, message)) return false;
    try {
        if (doc.at("version") != 1 || !doc.at("water").is_array()) {
            message = "附加层清单格式不符";
            return false;
        }
        std::map<std::tuple<int32_t, int32_t, int32_t>, Voxel*> byOrigin;
        for (auto& voxel : mVoxels) byOrigin.emplace(std::tuple{voxel.x, voxel.y - mOffsetY, voxel.z}, &voxel);
        for (auto const& row : doc.at("water")) {
            auto const pos = std::tuple{row.at(0).get<int32_t>(), row.at(1).get<int32_t>(), row.at(2).get<int32_t>()};
            auto it = byOrigin.find(pos);
            auto const state = row.at(3).get<std::string>();
            if (it == byOrigin.end() || it->second->extra != "minecraft:air" || !state.starts_with("minecraft:water[")) {
                message = "附加层坐标重复、无对应主层，或不是水";
                return false;
            }
            it->second->extra = state;
        }
    } catch (std::exception const& error) {
        message = std::string("附加层清单解析失败：") + error.what();
        return false;
    }
    return true;
}

bool ProbeData::loadShulkerFacing(fs::path const& dir, std::string& message) {
    auto const path = dir / "shulker-facing.json";
    std::error_code ec;
    bool const present = fs::exists(path, ec);
    if (ec) {
        message = "无法检查潜影盒朝向清单：" + ec.message();
        return false;
    }
    if (!present) return true; // 旧预览模板没有朝向清单。
    Json doc;
    if (!readJson(path, doc, message)) return false;
    constexpr int32_t kVersion = 1;
    int32_t version = 0;
    if (!doc.contains("version") || !readInt32(doc["version"], version) || version != kVersion ||
        !doc.contains("facing") || !doc["facing"].is_array()) {
        message = "潜影盒朝向清单格式不符";
        return false;
    }
    std::map<std::tuple<int32_t, int32_t, int32_t>, Voxel*> byDestination;
    for (auto& voxel : mVoxels) {
        auto const [it, inserted] = byDestination.emplace(std::tuple{voxel.x, voxel.y, voxel.z}, &voxel);
        if (!inserted) it->second = nullptr;
    }
    size_t rowNumber = 0;
    for (auto const& row : doc["facing"]) {
        ++rowNumber;
        int32_t x, y, z, facing;
        if (!row.is_array() || row.size() != 4 || !readInt32(row[0], x) || !readInt32(row[1], y) ||
            !readInt32(row[2], z) || !readInt32(row[3], facing) ||
            facing < kShulkerFaceMin || facing > kShulkerFaceMax) {
            message = "潜影盒朝向清单坐标或朝向非法，条目 " + std::to_string(rowNumber);
            return false;
        }
        auto const destinationY = static_cast<int64_t>(y) + mOffsetY;
        auto const it = std::in_range<int32_t>(destinationY)
            ? byDestination.find({x, static_cast<int32_t>(destinationY), z}) : byDestination.end();
        if (it == byDestination.end() || !it->second || it->second->shulkerFacing ||
            !isShulkerBox(mPalettes[it->second->palette])) {
            message = "潜影盒朝向目标不存在、重复或不是潜影盒，条目 " + std::to_string(rowNumber);
            return false;
        }
        it->second->shulkerFacing = static_cast<uint8_t>(facing);
    }
    return true;
}

bool ProbeData::loadJavaBlockActors(fs::path const& dir, std::string& message) {
    auto const path = dir / "block-actors.json";
    std::error_code ec;
    bool const present = fs::exists(path, ec);
    if (ec) {
        message = "无法检查 Java 方块实体清单：" + ec.message();
        return false;
    }
    if (!present) return true;
    Json doc;
    if (!readJson(path, doc, message)) return false;
    constexpr int32_t kVersion = 1;
    int32_t version = 0;
    if (!doc.contains("version") || !readInt32(doc["version"], version) || version != kVersion ||
        !doc.contains("entries") || !doc["entries"].is_array()) {
        message = "Java 方块实体清单格式不符";
        return false;
    }
    if (doc["entries"].empty()) return true;
    std::map<std::tuple<int32_t, int64_t, int32_t>, Voxel*> byOrigin;
    for (auto& voxel : mVoxels) {
        auto const [it, inserted] = byOrigin.emplace(
            std::tuple{voxel.x, static_cast<int64_t>(voxel.y) - mOffsetY, voxel.z}, &voxel);
        if (!inserted) it->second = nullptr;
    }
    size_t rowNumber = 0;
    for (auto const& row : doc["entries"]) {
        ++rowNumber;
        int32_t x, y, z, value;
        if (!row.is_array() || row.size() != 5 || !readInt32(row[0], x) || !readInt32(row[1], y) ||
            !readInt32(row[2], z) || !readInt32(row[4], value)) {
            message = "Java 方块实体坐标或数值非法，条目 " + std::to_string(rowNumber);
            return false;
        }
        auto const actor = readJavaBlockActor(row[3], value);
        auto const it = byOrigin.find({x, y, z});
        if (!actor || it == byOrigin.end() || !it->second || it->second->javaBlockActor ||
            !acceptsJavaActor(mPalettes[it->second->palette], actor->kind)) {
            message = "Java 方块实体类型或数值非法，或目标缺失、重复、不匹配，条目 " + std::to_string(rowNumber);
            return false;
        }
        it->second->javaBlockActor = actor;
    }
    return true;
}

} // namespace sgprobe
