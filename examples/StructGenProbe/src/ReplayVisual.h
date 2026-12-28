#pragma once

#include "JavaBlockActor.h"

#include <cstdint>
#include <optional>
#include <string_view>

class BlockSource;
class BlockPos;

namespace sgprobe {

// 只同步床色、头颅旋转和音符盒音高，不复制其它方块实体数据。
bool copyVisual(BlockSource& source, BlockPos const& from, BlockPos const& to, std::string_view family);
bool verifyVisual(BlockSource& source, BlockPos const& from, BlockPos const& to, std::string_view family);
// 音色由所在位置的环境决定，只对比，不改支撑方块。
bool sameNoteInstrument(BlockSource& source, BlockPos const& from, BlockPos const& to);

// Java 预览直接使用转换结果，不读取原位方块实体。
std::optional<uint8_t> readShulkerFacing(BlockSource const& source, BlockPos const& pos);
std::optional<uint8_t> applyShulkerFacing(BlockSource& source, BlockPos const& pos, uint8_t facing);

// 回读返回 Java 数值单位；头颅不四舍五入，避免把错误角度判断为一致。
std::optional<double> readJavaBlockActor(BlockSource& source, BlockPos const& pos, JavaBlockActor::Kind kind);
std::optional<double> applyJavaBlockActor(BlockSource& source, BlockPos const& pos, JavaBlockActor expected);

} // namespace sgprobe
