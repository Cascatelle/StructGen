#include "Placement.h"

#include "ll/api/mod/NativeMod.h"

#include <fmt/format.h>

#include <fstream>
#include <iomanip>
#include <limits>

namespace sgprobe {

void Placement::recordWrite(Entry& entry, FamilyCounts* counts, bool blocksMatch, bool visualMatches, bool nonempty) {
    if (blocksMatch && visualMatches) {
        entry.stage = "write_match";
        mWritten.push_back(entry);
        ++mDone;
        return;
    }
    entry.stage = "write_mismatch";
    ++mFailed;
    if (counts) ++counts->writeMismatch;
    if ((counts && counts->writeMismatch <= 4) || mFailed <= 12) {
        ll::mod::NativeMod::current()->getLogger().warn(
            "[sgtest] 落块不符 ({},{},{}) | 方块实体同步 {} | 期望 {} + {} | 实际 {} + {}",
            entry.x, entry.y, entry.z, visualMatches, entry.name, entry.extra, entry.actual, entry.actualExtra);
    }
    if (nonempty) mWritten.push_back({entry.x, entry.y, entry.z, entry.actual, entry.actualExtra});
}

void Placement::writeReplayReport() const {
    auto const path = recordPath().parent_path() / (mJavaPreview ? "java-runtime.tsv" : "bedrock-runtime.tsv");
    std::ofstream stream(path, std::ios::binary | std::ios::trunc);
    stream << "x\ty\tz\tstage\tbedrock_expected\textra_expected\tbedrock_actual\textra_actual";
    if (mJavaPreview) {
        stream << "\tshulker_facing_expected\tshulker_facing_immediate\tshulker_facing_delayed"
                  "\tblock_actor_kind\tblock_actor_expected\tblock_actor_immediate\tblock_actor_delayed"
                  "\tneighbors_immediate\tneighbors_delayed";
    }
    stream << '\n';
    for (auto const& entry : mEntries) {
        stream << entry.x << '\t' << entry.y << '\t' << entry.z << '\t'
               << (entry.stage.empty() ? "not_attempted" : entry.stage) << '\t'
               << entry.name << '\t' << entry.extra << '\t' << entry.actual << '\t' << entry.actualExtra;
        if (mJavaPreview) {
            for (auto const face : {entry.shulkerFacing, entry.immediateFacing, entry.delayedFacing}) {
                stream << '\t';
                if (face) stream << static_cast<int>(*face);
            }
            if (entry.javaBlockActor) {
                stream << '\t' << actorKindName(entry.javaBlockActor->kind)
                       << '\t' << static_cast<int>(entry.javaBlockActor->value);
            } else {
                stream << "\t\t";
            }
            for (auto const actorValue : {entry.immediateActor, entry.delayedActor}) {
                stream << '\t';
                if (actorValue) stream << std::setprecision(std::numeric_limits<double>::max_digits10) << *actorValue;
            }
            stream << '\t' << entry.immediateNeighbors << '\t' << entry.delayedNeighbors;
        }
        stream << '\n';
    }
    stream.close();
    auto& log = ll::mod::NativeMod::current()->getLogger();
    if (stream) log.info("[sgtest] 逐格报告：{} | {} 格", path.generic_string(), mEntries.size());
    else log.error("[sgtest] 逐格报告写入失败：{}", path.generic_string());
}

std::string Placement::status() const {
    if (mKind == Kind::None) return "空闲";
    auto const phase = mKind == Kind::Clean ? "clean" : (mKind == Kind::Verify ? "verify" : "place");
    return fmt::format("{} 进行中 {}/{}（成功 {} / 跳过 {} / 失败 {}）", phase,
                       mCursor, mEntries.size(), mDone, mSkipped, mFailed);
}

} // namespace sgprobe
