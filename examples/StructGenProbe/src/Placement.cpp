#include "Placement.h"

#include "BlockStates.h"
#include "ProbeData.h"
#include "ReplayVisual.h"
#include "ReplayFreeze.h"

#include "ll/api/mod/NativeMod.h"

#include "mc/world/level/BlockPos.h"
#include "mc/world/level/BlockSource.h"
#include "mc/world/level/block/BlockChangeContext.h"
#include "mc/world/level/dimension/Dimension.h"
#include "mc/world/level/dimension/DimensionType.h"

#include <nlohmann/json.hpp>

#include <fmt/format.h>

#include <algorithm>
#include <fstream>
#include <system_error>

namespace sgprobe {
namespace {

namespace fs = std::filesystem;
using Json = nlohmann::json;

// 单 tick 扫描预算；按已加载区块处理，不主动加载世界。
constexpr size_t kBatch = 256;
constexpr int kNotifyClients = 2; // 方块更新 flags：只同步客户端，不主动通知邻居
constexpr auto kAir = "minecraft:air";
constexpr std::array kFamilies{std::string_view{"栅栏"}, std::string_view{"墙"}, std::string_view{"展示架"},
                               std::string_view{"床"}, std::string_view{"头颅"}, std::string_view{"音符盒"}};

size_t familyIndex(std::string_view state) {
    auto const name = state.substr(0, state.find('['));
    if (name.ends_with("_fence") || name == "minecraft:fence") return 0;
    if (name.ends_with("_wall")) return 1;
    if (name.ends_with("_shelf")) return 2;
    if (name == "minecraft:bed") return 3;
    if (name.ends_with("_head") || name.ends_with("_skull") || name == "minecraft:skull") return 4;
    if (name == "minecraft:noteblock" || name == "minecraft:note_block") return 5;
    return kFamilies.size();
}

ll::io::Logger& logger() { return ll::mod::NativeMod::current()->getLogger(); }

} // namespace

Placement& Placement::getInstance() {
    static Placement instance;
    return instance;
}

fs::path Placement::recordPath() const { return fs::path("mods/StructGenProbe/placed.json"); }

bool Placement::loadRecord(std::vector<Entry>& entries, std::string& source, std::string& message) const {
    std::ifstream stream(recordPath());
    if (!stream) {
        message = "没有放置记录（" + recordPath().generic_string() + "）；先 /sgtest place";
        return false;
    }
    Json doc;
    try {
        stream >> doc;
    } catch (std::exception const& error) {
        message = std::string("放置记录 JSON 坏了：") + error.what();
        return false;
    }
    source = doc.value("source", std::string{});
    if (!doc.contains("entries") || !doc["entries"].is_array()) {
        message = "放置记录缺 entries";
        return false;
    }
    entries.clear();
    for (auto const& row : doc["entries"]) {
        if (!row.is_array() || row.size() < 4) continue;
        Entry entry;
        entry.x    = row[0].get<int32_t>();
        entry.y    = row[1].get<int32_t>();
        entry.z    = row[2].get<int32_t>();
        entry.name = row[3].get<std::string>();
        if (row.size() >= 5) entry.extra = row[4].get<std::string>();
        entries.push_back(std::move(entry));
    }
    return !entries.empty();
}

bool Placement::writeRecord(std::vector<Entry> const& entries, std::string const& source,
                            std::string& message) const {
    fs::path const path = recordPath();
    std::error_code ec;
    fs::create_directories(path.parent_path(), ec);
    Json doc;
    doc["version"] = 2;
    doc["source"]  = source;
    Json rows = Json::array();
    for (Entry const& entry : entries) {
        rows.push_back(Json::array({entry.x, entry.y, entry.z, entry.name, entry.extra}));
    }
    doc["entries"] = std::move(rows);
    fs::path temporary = path;
    temporary += ".tmp";
    std::ofstream stream(temporary, std::ios::trunc);
    if (!stream) {
        message = "写不了放置记录：" + path.generic_string();
        return false;
    }
    stream << doc.dump() << '\n';
    stream.close();
    if (!stream) {
        message = "清理记录未写完整：" + temporary.generic_string();
        return false;
    }
    fs::rename(temporary, path, ec);
    if (ec) {
        message = "无法替换清理记录：" + ec.message();
        return false;
    }
    return true;
}

bool Placement::startPlace(ProbeData const& data, std::string& message, bool javaPreview) {
    if (active()) {
        message = "已有任务在执行：" + status();
        return false;
    }
    std::error_code ec;
    if (fs::exists(recordPath(), ec)) {
        message = "已有放置记录（上次 place 还没 clean）；先 /sgtest clean";
        return false;
    }
    if (!data.loaded() || data.voxelCount() == 0) {
        message = "结构数据没加载（先 /sgtest reload 或检查数据目录）";
        return false;
    }
    mEntries.clear();
    mSkipped = mOccupied = mUnloaded = mStable = mDrift = mVerifyUnavailable = 0;
    mFamilies = {};
    mNoteInstrumentMismatch = 0;
    mOffsetY = data.offsetY();
    if (mOffsetY != 3) {
        message = "仅支持原位上方 3 格的测试数据";
        return false;
    }
    for (Voxel const& voxel : data.voxels()) {
        mEntries.push_back({voxel.x, voxel.y, voxel.z, data.palettes()[voxel.palette], voxel.extra});
        if (javaPreview) {
            mEntries.back().shulkerFacing = voxel.shulkerFacing;
            mEntries.back().javaBlockActor = voxel.javaBlockActor;
        }
    }
    if (mEntries.empty()) {
        message = "没有任何方块能解析（注册表查询全失败）";
        return false;
    }
    std::string const source = data.source();
    // 初始化空账本；具体条目只登记实际尝试写入的格子。
    mWritten.clear();
    if (!startFreeze()) {
        message = "冻结钩子未全部安装，拒绝放置";
        return false;
    }
    if (!writeRecord(mWritten, source, message)) return false;
    mJavaPreview = javaPreview;
    mKind   = Kind::Place;
    mCursor = 0;
    mDone   = 0;
    mFailed = 0;
    mSource = source;
    logger().info("[sgtest] 模式 {}", mJavaPreview ? "JAVA：跨版对照" : "BEDROCK：原图回放，不验证跨版映射");
    logger().info("[sgtest] place 开始 | 待核对 {} 格 | 模板 {} | 来源 {}",
                  mEntries.size(), data.sections(), source);
    return true;
}

bool Placement::startClean(std::string& message) {
    if (active()) {
        message = "已有任务在执行：" + status();
        return false;
    }
    std::vector<Entry> entries;
    if (!loadRecord(entries, mSource, message)) return false;
    mEntries = std::move(entries);
    mWritten.clear();
    mKind   = Kind::Clean;
    mCursor = 0;
    mDone   = 0;
    mSkipped = 0;
    mFailed = 0;
    logger().info("[sgtest] clean 开始 | 记录 {} 格 | 来源 {}", mEntries.size(), mSource);
    return true;
}

void Placement::tick(::Level& level) {
    if (mKind == Kind::None) return;
    auto dimension = level.getDimension(DimensionType(0)).lock();
    if (!dimension) return;   // 世界还没就绪：下一 tick 再试（不丢任务）
    ::BlockSource& source = dimension->getBlockSourceFromMainChunkSource();
    size_t const   end = std::min(mEntries.size(), mCursor + kBatch);
    size_t const before = mWritten.size();
    for (; mCursor < end; ++mCursor) {
        Entry& entry = mEntries[mCursor];
        if (mKind == Kind::Place) placeOne(source, entry);
        else if (mKind == Kind::Verify) verifyOne(source, entry);
        else cleanOne(source, entry);
    }
    if (mKind == Kind::Place && before != mWritten.size()) {
        std::string message;
        if (!writeRecord(mWritten, mSource, message)) {
            logger().error("[sgtest] 无法保存清理记录，停止继续放置：{}", message);
            mKind = Kind::Verify;
            finish();
            return;
        }
    }
    if (mCursor < mEntries.size()) return;
    if (mKind == Kind::Place) {
        mKind = Kind::Verify;
        mCursor = 0;
        mStable = mDrift = mVerifyUnavailable = 0;
        return; // 下一 tick 开始复核，能发现部分邻接/计划刻导致的改变。
    }
    finish();
}

void Placement::placeOne(BlockSource& source, Entry& entry) {
    BlockPos const pos{entry.x, entry.y, entry.z};
    BlockPos const original{entry.x, entry.y - mOffsetY, entry.z};
    if (!source.getChunkAt(pos)) {
        entry.stage = "place_unloaded";
        ++mUnloaded;
        ++mSkipped;
        return;
    }
    Block const* primary = mJavaPreview ? nullptr : &source.getBlock(original);
    auto const actual = primary ? serializedState(*primary) : std::string{};
    auto const family = familyIndex(entry.name);
    auto* const counts = family < kFamilies.size() ? &mFamilies[family] : nullptr;
    Block const* desired = primary;
    if (mJavaPreview || actual != entry.name) {
        if (counts && !mJavaPreview) ++counts->sourceMismatch;
        // 原位可能已经变化或消失；以模板完整排列为准。
        desired = resolveExact(entry.name);
        if (!desired) {
            entry.stage = "unresolved";
            ++mFailed;
            if ((!mJavaPreview && counts && counts->sourceMismatch <= 4) || mFailed <= 12) {
                logger().warn("[sgtest] 注册表无精确排列 ({},{},{}) | 模板 {} | 原位 {}",
                              original.x, original.y, original.z, entry.name, mJavaPreview ? "不读取" : actual);
            }
            return;
        }
        if (counts) ++counts->recovered;
    }
    if (!source.getBlock(pos).isAir() || !source.getExtraBlock(pos).isAir()) {
        entry.stage = "occupied";
        entry.actual = serializedState(source.getBlock(pos));
        entry.actualExtra = serializedState(source.getExtraBlock(pos));
        ++mOccupied;
        ++mSkipped;
        return;
    }
    Block const* extra = entry.extra == kAir ? nullptr : resolveExact(entry.extra);
    if (entry.extra != kAir && !extra) {
        entry.stage = "unresolved_extra";
        ++mFailed;
        return;
    }
    entry.attempted = true;
    writeReplayLayers(source, pos, *desired, extra, airBlock(), kNotifyClients);
    if (!source.getBlock(pos).isAir() || !source.getExtraBlock(pos).isAir()) freezeCell(source, pos);
    restorePermutation(source, pos, *desired);
    auto const landed = serializedState(source.getBlock(pos));
    auto const landedExtra = serializedState(source.getExtraBlock(pos));
    entry.actual = landed;
    entry.actualExtra = landedExtra;
    bool const blocksMatch = landed == entry.name && landedExtra == entry.extra;
    bool const visualMatches = mJavaPreview ? applyJavaVisual(source, pos, entry, blocksMatch) :
        (!counts || (blocksMatch && copyVisual(source, original, pos, kFamilies[family])));
    recordWrite(entry, counts, blocksMatch, visualMatches,
                !source.getBlock(pos).isAir() || !source.getExtraBlock(pos).isAir());
}

void Placement::cleanOne(BlockSource& source, Entry const& entry) {
    BlockPos const pos{entry.x, entry.y, entry.z};
    if (!source.getChunkAt(pos)) {
        mWritten.push_back(entry);
        ++mSkipped;
        return;
    }
    auto const& current = source.getBlock(pos);
    auto const& extra = source.getExtraBlock(pos);
    // 旧版记录只有名称，保留兼容清理口径；新版必须两层状态全匹配。
    bool const matches = entry.extra.empty() ? current.getTypeName() == entry.name :
        serializedState(current) == entry.name && serializedState(extra) == entry.extra;
    if (!matches) {
        if (current.isAir() && extra.isAir()) {
            thawCell(source, pos);
            ++mDone;
        } else {
            // 无法确认归属：不删除方块，也不丢失记录。
            mWritten.push_back(entry);
            ++mSkipped;
        }
        return;
    }
    thawCell(source, pos);
    if (auto const* air = airBlock()) {
        if (!extra.isAir()) source.setExtraBlock(pos, *air, kNotifyClients);
        if (!current.isAir()) source.setBlock(pos, *air, kNotifyClients, nullptr, BlockChangeContext{});
    }
    auto const& remaining = source.getBlock(pos);
    auto const& remainingExtra = source.getExtraBlock(pos);
    if (remaining.isAir() && remainingExtra.isAir()) {
        ++mDone;
    } else {
        ++mFailed;
        mWritten.push_back({entry.x, entry.y, entry.z, serializedState(remaining), serializedState(remainingExtra)});
    }
}

void Placement::verifyOne(BlockSource& source, Entry& entry) {
    if (!entry.attempted) return; // 未尝试写入，不算回读成功
    BlockPos const pos{entry.x, entry.y, entry.z};
    if (!source.getChunkAt(pos)) {
        entry.stage += ";verify_unloaded";
        ++mVerifyUnavailable;
        return;
    }
    auto const actual = serializedState(source.getBlock(pos));
    auto const actualExtra = serializedState(source.getExtraBlock(pos));
    entry.actual = actual;
    entry.actualExtra = actualExtra;
    auto const family = familyIndex(entry.name);
    auto* const counts = family < kFamilies.size() ? &mFamilies[family] : nullptr;
    BlockPos const original{entry.x, entry.y - mOffsetY, entry.z};
    bool const visualMatches = mJavaPreview ? verifyJavaVisual(source, pos, entry) :
        (!counts || verifyVisual(source, original, pos, kFamilies[family]));
    if (visualMatches && actual == entry.name && counts && kFamilies[family] == "音符盒" &&
        !sameNoteInstrument(source, original, pos)) {
        if (++mNoteInstrumentMismatch <= 4) {
            logger().warn("[sgtest] 音符盒音高一致但音色不同 ({},{},{}) | 检查下方方块", pos.x, pos.y, pos.z);
        }
    }
    if (actual == entry.name && actualExtra == entry.extra && visualMatches) {
        entry.stage += ";verify_match";
        ++mStable;
        if (counts) ++counts->verified;
        return;
    }
    entry.stage += ";verify_mismatch";
    ++mDrift;
    if (counts) ++counts->delayedMismatch;
    if ((counts && counts->delayedMismatch <= 4) || mDrift <= 12) {
        logger().warn("[sgtest] 后续状态不符 ({},{},{}) | 方块实体一致 {} | 期望 {} + {} | 实际 {} + {}",
                      pos.x, pos.y, pos.z, visualMatches, entry.name, entry.extra, actual, actualExtra);
    }
}

void Placement::finish() {
    bool const wasPlace = mKind == Kind::Verify;
    if (wasPlace) {
        writeReplayReport();
        logger().info("[sgtest] 延后回读 | 完整匹配 {} | 不匹配 {} | 回读时未加载 {}",
                      mStable, mDrift, mVerifyUnavailable);
        logger().info("[sgtest] 放置前跳过 | 目标被占用 {} | 区块未加载 {}", mOccupied, mUnloaded);
        logger().info("[sgtest] 音符盒音高已匹配的样本中，音色不同 {} 格", mNoteInstrumentMismatch);
        for (size_t i = 0; i < kFamilies.size(); ++i) {
            auto const& count = mFamilies[i];
            logger().info("[sgtest] {} | 源不符 {} | 找回模板态 {} | 写入不符 {} | 延后匹配 {} | 延后不符 {}",
                          kFamilies[i], count.sourceMismatch, count.recovered, count.writeMismatch,
                          count.verified, count.delayedMismatch);
        }
    }
    mKind = Kind::None;
    logger().info("[sgtest] {} 完成 | 成功 {} | 跳过 {} | 失败 {}", wasPlace ? "place" : "clean", mDone,
                  mSkipped, mFailed);
    std::string message;
    if (mWritten.empty()) {
        std::error_code ec;
        fs::remove(recordPath(), ec);
        if (ec) logger().warn("[sgtest] 删除放置记录失败：{}", ec.message());
    } else if (!writeRecord(mWritten, mSource, message)) {
        logger().error("[sgtest] 更新清理记录失败：{}", message);
    } else {
        logger().info("[sgtest] 可清理/待重试记录 {} 格", mWritten.size());
    }
    mEntries.clear();
    mWritten.clear();
    mCursor = 0;
    mDone = mSkipped = mFailed = 0;
}

} // namespace sgprobe
