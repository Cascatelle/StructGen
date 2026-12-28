#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

class BlockPos;
class BlockSource;

namespace sgprobe {

// 参数为基岩版排列中的 facing_direction；非法值返回空串，不回退默认态。
std::string pistonArmPermutation(bool sticky, uint8_t facingDirection);

// 仅在调用方确认该格属于本次回放、两层排列均已精确写入后调用。
// 不生成相邻活塞头、不触发原版推进；拒绝不匹配或正在移动的实体。
// 返回立即回读；nullopt 表示缺失、排列不符或未达到一致的终态。
std::optional<bool> applyPistonExtended(BlockSource& source, BlockPos const& pos,
                                        std::string_view expectedBase, bool extended);
std::optional<bool> readPistonExtended(BlockSource const& source, BlockPos const& pos,
                                       std::string_view expectedBase);

} // namespace sgprobe
