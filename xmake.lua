-- StructGen：Rupina 的结构系统（原 mods/Rupina/src/structures/ 整目录搬出）独立静态库项目。
--
-- 两种用法：
--   ① 独立构建（在 StructGen 目录里）：
--        cd mods/StructGen && XMAKE_STATS=false xmake f -y && XMAKE_STATS=false xmake build -y
--        → build/windows/x64/release/StructGen.lib
--   ② 被 Rupina 引用：mods/Rupina/xmake.lua 里 `includes("../StructGen")` + 各 target 的 add_deps。
--        Rupina 不再编译 src/structures/**，只链接这个静态库。
--
-- 为什么有两个库目标（同一份源码，两种编译口径）：
--   StructGen     生产变体。Diag 走 Rupina/src/Diag.h（真实日志：fmt + Config），Rupina.dll 链接它。
--   StructGenTest 探针变体。Diag 走 Rupina/tests/fill_harness/stub/Diag.h（日志计数替身）。
--       perf_detail_probe / structure_scale_probe 直接读 rupina::stublog 的计数器，
--       结构层必须按替身编译，否则"日志行数"判据失效。两个变体都是 58 个文件全量编，
--       保证探针拿到的目标码与搬家前"每个探针各编一遍"逐字节等价（同样的 include 顺序、同样的宏）。
--
-- 依赖边界（AGENTS §3.3：structures/ 层不许 include mc/ 或 ll/）：
--   源码里只出现这 4 类外部头：
--     "Diag.h"           ← Rupina/src（生产）或 tests/fill_harness/stub（探针）
--     "kernel/Noise.h"   ← Rupina/src/kernel
--     "miniz.h"          ← Rupina/third_party/miniz（只要声明；miniz.c 由链接方编译）
--     <nlohmann/json.hpp>← xmake 包
--   注意：`add_includedirs(rupinaSrc)` 只是让 `#include "kernel/Noise.h"` 能解析（include 拼写带
--   kernel/ 前缀，根目录只能是 src）。白名单在 tools/check_layering.py 里，手工跑：
--     python tools/check_layering.py
--   （不做成 before_build 钩子：xmake 的钩子沙箱没有 io 库，读不了文件。）

local here      = os.scriptdir()                                   -- mods/StructGen
local rupinaDir = path.join(here, "..", "Rupina")                  -- mods/Rupina
local rupinaSrc = path.join(rupinaDir, "src")
local stubDir   = path.join(rupinaDir, "tests", "fill_harness", "stub")
local minizDir  = path.join(rupinaDir, "third_party", "miniz")

-- 独立构建时才自己声明工具链/仓库/依赖；被 Rupina includes() 时这些已由 Rupina 顶层设好
-- （重复 add_repositories / add_requires 会打架）。判据：只有独立构建时 projectdir == scriptdir。
local standalone = (os.projectdir() == os.scriptdir())

if standalone then
    add_rules("mode.debug", "mode.release")
    set_toolchains("clang-cl")
    set_runtimes("MD")
    set_languages("c++20")

    -- 结构层不碰任何 LL API，生产变体只需要 fmt 的头（Diag.h → <fmt/format.h>）。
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
    -- （Rupina/），不是本脚本目录。这里一律用 os.scriptdir() 拼绝对路径，独立构建与
    -- 被 Rupina includes() 两种情形才对得上。
    -- 源码仍按 `structures/X.h` 拼 include → 根目录 = StructGen/src
    add_includedirs(path.join(here, "src"), { public = true })
    add_headerfiles(path.join(here, "src", "structures", "*.h"))
    add_files(path.join(here, "src", "structures", "*.cpp"))
    add_includedirs(minizDir)          -- #include "miniz.h"（只有声明；miniz.c 不在这里编）
    add_defines("_CRT_SECURE_NO_WARNINGS")
    add_cxflags("/W3", "/utf-8", { force = true })
end

-- 生产变体：Rupina.dll 链接这个。编译选项对齐 Rupina target（原来 structures 就是按这套编的）。
target("StructGen")
    set_default(true)
    structgenCommon()
    if standalone then
        add_packages("fmt", "nlohmann_json")
    else
        add_packages("levilamina", "nlohmann_json")   -- levilamina 在这里只用来提供 fmt 头
    end
    add_includedirs(rupinaSrc)
    -- 与 Rupina target 完全相同的宏/异常/告警策略：结构层的目标码必须和搬家前一致
    add_defines("NOMINMAX", "UNICODE", "LL_PLAT_S", "RUPINA_BUILD")
    add_cxflags("/EHa", "/wd4100", "/wd4244", "/wd4267", { force = true })
    set_symbols("debug")               -- Rupina.pdb 里仍要有结构层的行号
target_end()

-- 探针变体：所有探针/基准 target 链接这个。Diag 用测试替身（必须排在 rupinaSrc 前面）。
target("StructGenTest")
    set_default(false)
    structgenCommon()
    add_packages("nlohmann_json")
    add_includedirs(stubDir)           -- 替身 Diag.h（顺序敏感：先于 rupinaSrc）
    add_includedirs(rupinaSrc)
target_end()
