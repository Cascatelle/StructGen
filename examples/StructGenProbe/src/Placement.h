// 放置/清理任务：逐 tick 批量写方块（不阻塞 tick），并在放置前把"计划"落盘，清理时可跨重启。
#pragma once

#include "JavaBlockActor.h"

#include "mc/world/level/Level.h"

#include <array>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <vector>

namespace sgprobe {

class ProbeData;

class Placement {
public:
    static Placement& getInstance();

    // 开始放置：把 data 的体素都放到它们的世界坐标上（ProbeData 已含 +offsetY）。
    // 已有未清理的放置记录时拒绝（message 说明先 clean）。
    bool startPlace(ProbeData const& data, std::string& message, bool javaPreview = false);

    // 开始清理：读 placed.json，把仍然是"我们摆的那个方块"的格子还原成空气。
    bool startClean(std::string& message);

    // 由 tick 监听器每 tick 调用；一次处理 kBatch 个方块。
    void tick(::Level& level);

    bool active() const { return mKind != Kind::None; }
    std::string status() const;

    std::filesystem::path recordPath() const;

private:
    enum class Kind { None, Place, Verify, Clean };

    struct Entry {
        int32_t     x = 0;
        int32_t     y = 0;
        int32_t     z = 0;
        std::string name;   // 完整状态；旧记录只有名字
        std::string extra;  // 新记录的附加层状态（含水等）
        bool attempted = false;
        std::string stage;
        std::string actual;
        std::string actualExtra;
        std::optional<uint8_t> shulkerFacing;
        std::optional<uint8_t> immediateFacing;
        std::optional<uint8_t> delayedFacing;
        std::optional<JavaBlockActor> javaBlockActor;
        std::optional<double> immediateActor;
        std::optional<double> delayedActor;
        std::string immediateNeighbors;
        std::string delayedNeighbors;
    };
    bool applyJavaVisual(BlockSource& source, BlockPos const& pos, Entry& entry, bool blocksMatch);
    bool verifyJavaVisual(BlockSource& source, BlockPos const& pos, Entry& entry);

    bool loadRecord(std::vector<Entry>& entries, std::string& source, std::string& message) const;
    bool writeRecord(std::vector<Entry> const& entries, std::string const& source, std::string& message) const;
    void finish();
    void writeReplayReport() const;
    void placeOne(BlockSource& source, Entry& entry);
    void cleanOne(BlockSource& source, Entry const& entry);
    void verifyOne(BlockSource& source, Entry& entry);
    struct FamilyCounts {
        uint64_t sourceMismatch = 0;
        uint64_t recovered = 0;
        uint64_t writeMismatch = 0;
        uint64_t verified = 0;
        uint64_t delayedMismatch = 0;
    };
    void recordWrite(Entry& entry, FamilyCounts* counts, bool blocksMatch, bool visualMatches, bool nonempty);
    std::array<FamilyCounts, 6> mFamilies{};
    uint64_t mNoteInstrumentMismatch = 0;
    uint64_t mStable = 0;
    uint64_t mDrift = 0;
    uint64_t mVerifyUnavailable = 0;
    uint64_t mOccupied = 0;
    uint64_t mUnloaded = 0;

    Kind                        mKind = Kind::None;
    std::vector<Entry>          mEntries;
    std::vector<Entry>          mWritten;
    int                         mOffsetY = 3;
    bool                        mJavaPreview = false;
    size_t                      mCursor = 0;
    uint64_t                    mDone = 0;
    uint64_t                    mSkipped = 0;
    uint64_t                    mFailed = 0;
    std::string                 mSource;
};

} // namespace sgprobe
