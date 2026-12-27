// 读取 BDS 当前方块的完整持久化状态，用于与模板逐项对账。
#pragma once

#include "mc/world/level/block/Block.h"

#include <string>

namespace sgprobe {

std::string serializedState(Block const& block);
// 在注册表中查找完整模板排列；不依赖原位方块，也不回退默认态。
Block const* resolveExact(std::string const& expected);
Block const* airBlock();

} // namespace sgprobe
