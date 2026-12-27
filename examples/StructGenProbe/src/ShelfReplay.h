#pragma once

#include <cstdint>
#include <optional>

class BlockPos;
class BlockSource;

namespace sgprobe {

std::optional<double> applyShelfMask(BlockSource& source, BlockPos const& pos, uint8_t mask);
std::optional<double> readShelfMask(BlockSource& source, BlockPos const& pos);

}
