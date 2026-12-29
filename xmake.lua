-- StructGen：结构数据层（Java/Bedrock 结构 → 纯数据的 StructurePlan），**可被任意插件链接的静态库**。
--
-- 三种用法：
--   ① 独立构建（在 StructGen 目录里）：
--        cd mods/StructGen && XMAKE_STATS=false xmake f -y && XMAKE_STATS=false xmake build -y
--        → build/windows/x64/release/StructGen.lib
--   ② 被任意插件引用：宿主 xmake 里 `includes("<路径>/StructGen")` + target 的 `add_deps("StructGen")`，
--        然后用 `#include "structures/...h"`（公共 include 根 = StructGen/src）或伞头 `#include "structgen.h"`。
--        接入说明见 docs/INTEGRATION.md。
--   ③ 被 Rupina 引用：同 ②（Rupina/xmake.lua 的 `includes("../StructGen")`）。
--
-- 本库**不依赖任何上位项目**：
--   · 日志：自带 `structures/Log.h`（`setLogSink` 函数指针；默认静默），不再 include Rupina 的 Diag.h；
--   · 哈希：自带 `structures/Hash.h`（与 Rupina kernel/Noise.h 逐位相同，由 nbt_probe 对拍）；
--   · 解压：vendored miniz（third_party/miniz，MIT）**在本库内编译**，宿主编译单元不必再带 miniz.c；
--   · 第三方：只需要 fmt（日志格式化）与 nlohmann_json（读表）。两者都是 header-only/常见包。
--
-- 两个库目标（同一份源码，两种编译口径）：
--   StructGen     生产变体：日志走 `setLogSink`。Rupina.dll / 任何插件链接它。
--   StructGenTest 探针变体：`STRUCTGEN_TEST_LOGGING` 把日志转发给 Rupina 的测试替身
--                 （tests/fill_harness/stub/Diag.h），保持探针的"日志行数 / 首参字面量"口径不变。
--                 这是**测试专用**耦合（替身目录由 Rupina 提供），生产变体没有任何 Rupina 依赖。
--
-- 依赖边界（AGENTS §3.3：structures/ 层不许 include mc/ 或 ll/）：
--   源码里只出现这几类头：
--     "structures/Hash.h"  "structures/Log.h"   本库
--     "miniz.h"                                  本库 third_party/miniz
--     <nlohmann/json.hpp> <fmt/...>              xmake 包
--   白名单在 tools/check_layering.py 里，手工跑：
--     python tools/check_layering.py
--   （不做成 before_build 钩子：xmake 的钩子沙箱没有 io 库，读不了文件。）

local here      = os.scriptdir()                                   -- mods/StructGen
local rupinaDir = path.join(here, "..", "Rupina")                  -- mods/Rupina
local stubDir   = path.join(rupinaDir, "tests", "fill_harness", "stub")
local minizDir  = path.join(here, "third_party", "miniz")

-- 独立构建时才自己声明工具链/仓库/依赖；被宿主 includes() 时这些已由宿主顶层设好
-- （重复 add_repositories / add_requires 会打架）。判据：只有独立构建时 projectdir == scriptdir。
local standalone = (os.projectdir() == os.scriptdir())

if standalone then
    add_rules("mode.debug", "mode.release")
    set_toolchains("clang-cl")
    set_runtimes("MD")
    set_languages("c++20")

    -- 结构层不碰任何 LL API，只需要 fmt 与 nlohmann_json。
    -- 这里刻意**不要** levilamina 包：它的包配置一旦与已安装副本的 buildhash 不一致，
    -- xmake 会从源码重装，而 26.60.5 的 ll/api/io/Logger.cpp 在 clang-cl + 现行
    -- parallel-hashmap 下编不过（与本库无关的既有问题）。被 Rupina includes() 时
    -- levilamina 已由 Rupina 顶层 require，直接复用（见下面 target 里的分支）。
    add_requires("fmt 11.2.0")
    add_requires("nlohmann_json v3.12.0")
end

local function structgenCommon()
    set_kind("static")
    set_languages("c++20")
    -- 注意：add_files/add_includedirs 的相对路径基准是**被 includes 进来的主项目目录**
    -- （宿主/），不是本脚本目录。这里一律用 os.scriptdir() 拼绝对路径，独立构建与被 includes() 两种情形才对得上。
    -- 源码仍按 `structures/X.h` 拼 include → 公共 include 根 = StructGen/src
    add_includedirs(path.join(here, "src"), { public = true })
    add_headerfiles(path.join(here, "src", "structures", "*.h"), path.join(here, "src", "*.h"))
    add_files(path.join(here, "src", "structures", "*.cpp"))
    add_files(path.join(here, "src", "internal", "MinizWrapper.c"))
    -- miniz：vendored（MIT）。只留 tinfl（解压），与迁移前宿主 target 的宏一致。
    add_includedirs(minizDir)
    add_defines("MINIZ_NO_ARCHIVE_APIS", "MINIZ_NO_STDIO", "MINIZ_NO_TIME", "MINIZ_NO_DEFLATE_APIS")
    add_defines("_CRT_SECURE_NO_WARNINGS")
    add_cxflags("/W3", "/utf-8", { force = true })
end

-- 生产变体：Rupina.dll / 任意插件链接这个。
target("StructGen")
    set_default(true)
    structgenCommon()
    if standalone then
        add_packages("fmt", "nlohmann_json")
    else
        add_packages("levilamina", "nlohmann_json")   -- levilamina 在这里只用来提供 fmt 头
    end
    -- 与宿主一致的异常/告警策略：结构层的目标码必须和搬家前一致
    add_defines("NOMINMAX", "UNICODE")
    add_cxflags("/EHa", "/wd4100", "/wd4244", "/wd4267", { force = true })
    set_symbols("debug")               -- Rupina.pdb 里仍要有结构层的行号
target_end()

-- 探针变体：Rupina 的探针/基准 target 链接这个。日志转发给测试替身（测试专用耦合）。
-- 这里需要 Rupina 的 src（替身 Diag.h 会 include 那边的 DiagThrottle.h）；生产变体不需要。
target("StructGenTest")
    set_default(false)
    structgenCommon()
    add_packages("nlohmann_json")
    add_defines("STRUCTGEN_TEST_LOGGING")
    add_includedirs(stubDir)           -- 替身 Diag.h（只被 structures/Log.h 的测试分支 include）
    add_includedirs(rupinaDir .. "/src")
target_end()

-- 独立离线校验工具，宿主 includes 本库时不增加构建目标。
if standalone then
    target("sg_release_test")
        set_default(false)
        set_kind("binary")
        add_deps("StructGen")
        add_packages("nlohmann_json", "fmt")
        add_syslinks("psapi")
        add_cxflags("/utf-8", "/EHsc")
        add_defines("NOMINMAX")
        add_files("tests/release_map.cpp", "tests/release_map_bench.cpp")
    target_end()
end
