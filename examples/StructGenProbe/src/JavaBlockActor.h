#pragma once

#include <cstdint>
#include <string_view>

namespace sgprobe {

struct JavaBlockActor {
    enum class Kind : uint8_t { Bed, Skull, Note, Bookshelf, Piston, Banner };
    Kind kind;
    uint8_t value;
};

constexpr int kJavaDyeMax = 15;           // Java 染料编号：白到黑。
constexpr int kJavaSkullRotationMax = 15; // Java 头颅水平旋转的最后一格。
constexpr int kJavaNoteMax = 24;          // 音符盒从 0 起算的两个八度。
constexpr int kJavaBookshelfMaskMax = (1 << 6) - 1; // 六个雕纹书架槽的占位掩码。

constexpr std::string_view actorKindName(JavaBlockActor::Kind kind) {
    switch (kind) {
    case JavaBlockActor::Kind::Bed: return "bed";
    case JavaBlockActor::Kind::Skull: return "skull";
    case JavaBlockActor::Kind::Note: return "note";
    case JavaBlockActor::Kind::Bookshelf: return "bookshelf";
    case JavaBlockActor::Kind::Piston: return "piston";
    case JavaBlockActor::Kind::Banner: return "banner";
    }
    return {};
}

} // namespace sgprobe
