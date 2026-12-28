// StructGenProbe：StructGen 静态库的接入测试插件。
//
// 它**不链接 Rupina**，只依赖 mods/StructGen（includes + add_deps），用来证明：
//   ① 任意插件可以编译/链接 StructGen（自包含静态库）；
//   ② StructGen 工具产出的结构数据能落进真实世界：/sgtest place 把每个方块放到原位上方 3 格，
//      /sgtest clean 清理；两者都是逐 tick 批量，不卡 tick。
//
// 命令（需要 OP）：
//   /sgtest info     数据/任务状态
//   /sgtest reload   重新读 data/structures（改完结构数据不用重启）
//   /sgtest place    放置（已有未清理记录时拒绝）
//   /sgtest clean    清理（只清"仍然是我们摆的那个方块"）
#include "Placement.h"
#include "ReplayFreeze.h"
#include "ProbeData.h"

#include "ll/api/command/CommandHandle.h"
#include "ll/api/command/CommandRegistrar.h"
#include "ll/api/command/runtime/RuntimeCommand.h"
#include "ll/api/command/runtime/RuntimeOverload.h"
#include "ll/api/event/EventBus.h"
#include "ll/api/event/world/ServerLevelTickEvent.h"
#include "ll/api/mod/NativeMod.h"
#include "ll/api/mod/RegisterHelper.h"

#include "mc/server/commands/CommandOrigin.h"
#include "mc/server/commands/CommandOutput.h"
#include "mc/server/commands/CommandPermissionLevel.h"

#include <fmt/format.h>

#include <filesystem>
#include <string>

namespace sgprobe {

class ProbeMod {
public:
    static ProbeMod& getInstance() {
        static ProbeMod instance;
        return instance;
    }

    ProbeMod() : mSelf(*ll::mod::NativeMod::current()) {}

    [[nodiscard]] ll::mod::NativeMod& getSelf() const { return mSelf; }

    bool load() {
        mDataDir = defaultDataDir().parent_path() / "java-preview";
        return true;
    }

    bool enable() {
        registerCommands();
        mTickListener =
            ll::event::EventBus::getInstance().emplaceListener<ll::event::world::ServerLevelTickEvent>(
                [](ll::event::world::ServerLevelTickEvent& event) { Placement::getInstance().tick(event.level()); }
            );
        getSelf().getLogger().info("[sgtest] 就绪 | Java NBT 转换数据 {} | /sgtest place = Java 对照；/sgtest clean = 清理",
                                   mDataDir.generic_string());
        return true;
    }

    bool disable() {
        stopFreeze();
        if (mTickListener) {
            ll::event::EventBus::getInstance().removeListener<ll::event::world::ServerLevelTickEvent>(mTickListener);
            mTickListener = nullptr;
        }
        return true;
    }

    ProbeData&       data() { return mData; }
    std::filesystem::path const& dataDir() const { return mDataDir; }

private:
    void registerCommands() {
        auto& command = ll::command::CommandRegistrar::getServerInstance().getOrCreateCommand(
            "sgtest",
            "StructGen 接入测试：结构数据逐 tick 放置/清理",
            CommandPermissionLevel::GameDirectors
        );

        command.runtimeOverload().text("info").execute(
            [this](CommandOrigin const&, CommandOutput& out, ll::command::RuntimeCommand const&) {
                out.success(fmt::format("数据目录：{}", mDataDir.generic_string()));
                if (mData.loaded()) {
                    out.success(fmt::format(
                        "已加载：模板 {} | 体素 {} | 状态串 {} | Y 偏移 {} | 来源 {}",
                        mData.sections(),
                        mData.voxelCount(),
                        mData.paletteCount(),
                        mData.offsetY(),
                        mData.source()
                    ));
                } else {
                    out.success("尚未加载数据（/sgtest reload 加载）");
                }
                out.success("任务：" + Placement::getInstance().status());
                out.success("放置记录：" + Placement::getInstance().recordPath().generic_string());
            }
        );

        command.runtimeOverload().text("reload").execute(
            [this](CommandOrigin const&, CommandOutput& out, ll::command::RuntimeCommand const&) {
                if (Placement::getInstance().active()) {
                    out.error("任务进行中，先等它完成");
                    return;
                }
                std::string message;
                if (!mData.load(mDataDir, message, true)) {
                    out.error("加载失败：" + message);
                    return;
                }
                out.success(fmt::format(
                    "加载完成：模板 {} | 体素 {} | 状态串 {} | Y 偏移 {}",
                    mData.sections(),
                    mData.voxelCount(),
                    mData.paletteCount(),
                    mData.offsetY()
                ));
                getSelf().getLogger().info("[sgtest] 数据已加载 | 模板 {} | 体素 {} | 状态串 {} | 来源 {}",
                                           mData.sections(), mData.voxelCount(), mData.paletteCount(),
                                           mData.source());
            }
        );

        command.runtimeOverload().text("place").execute(
            [this](CommandOrigin const&, CommandOutput& out, ll::command::RuntimeCommand const&) {
                if (!mData.loaded()) {
                    std::string message;
                    if (!mData.load(mDataDir, message, true)) {
                        out.error("数据没加载且自动加载失败：" + message);
                        return;
                    }
                    out.success(fmt::format("自动加载：模板 {} | 体素 {}", mData.sections(), mData.voxelCount()));
                }
                std::string message;
                if (!Placement::getInstance().startPlace(mData, message, true)) {
                    out.error("place 失败：" + message);
                    return;
                }
                out.success(fmt::format("place 已开始：待核对 {} 格，仅处理当前加载的区块", mData.voxelCount()));
            }
        );

        command.runtimeOverload().text("clean").execute(
            [](CommandOrigin const&, CommandOutput& out, ll::command::RuntimeCommand const&) {
                std::string message;
                if (!Placement::getInstance().startClean(message)) {
                    out.error("clean 失败：" + message);
                    return;
                }
                out.success("clean 已开始（逐 tick 清理，完成后删放置记录）");
            }
        );
    }

    ll::mod::NativeMod&          mSelf;
    ll::event::ListenerPtr       mTickListener;
    std::filesystem::path        mDataDir;
    ProbeData                    mData;
};

} // namespace sgprobe

LL_REGISTER_MOD(sgprobe::ProbeMod, sgprobe::ProbeMod::getInstance());
