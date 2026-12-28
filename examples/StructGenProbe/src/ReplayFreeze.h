#pragma once

class Block;
class BlockPos;
class BlockSource;

namespace sgprobe {

bool startFreeze();
void stopFreeze();
void writeReplayLayers(BlockSource& source, BlockPos const& pos, Block const& desired, Block const* extra,
                       Block const* air, int flags);
void freezeCell(BlockSource& source, BlockPos const& pos);
void thawCell(BlockSource& source, BlockPos const& pos);
// 只修正已由正常放置建立的同名方块排列，保留方块实体。
void restorePermutation(BlockSource& source, BlockPos const& pos, Block const& desired);

} // namespace sgprobe
