// 原版结构定义（S3）的实现：worldgen.json → StructureDef。
//
// 原版定义来自 worldgen.json 而不是 packs/datapacks/：原版数据在用户自己的 jar 里，
// tools/nbt2pack.py 把它转存成 worldgen.json（与 1202 个 .bin 模板同源、同一份 sha256，
// 见 packs/structures/SOURCE.md）；用户数据包那条线走 StructurePackLoader，两者产出同一个
// StructureDef —— 本文件只管**原版**那一份。
//
// 维度过滤用显式表：Java 的"这个结构集属于哪个维度"是**隐含**在 biomes 标签里的
//   （#minecraft:has_structure/xxx → 群系 → 维度）。我们不解析群系标签，也就不猜：
//   表里只列 Overworld 的结构集，下界/末地三族整体排除。
#include "structures/StructureVanilla.h"

#include "Diag.h"
#include "structures/StartHeightJson.h"   // start_height 的三种写法（worldgen.json 与数据包共用）
#include "structures/StructurePlan.h"     // kChunkEdge
#include "structures/StructureTemplate.h"

#include <nlohmann/json.hpp>

#include <algorithm>
#include <fstream>
#include <map>
#include <sstream>
#include <string_view>
#include <utility>

namespace rupina::structures {
namespace {

using Json = nlohmann::json;

struct FamilyRule {
    char const* type;
    char const* prefix;   // 模板族前缀（末尾带 '/'）
    char const* tail;     // 族内唯一变体；nullptr = 整族都是完整结构
};

constexpr FamilyRule kFamilyRules[] = {
    {"minecraft:igloo",      "igloo/",           "top"},
    {"minecraft:shipwreck",  "shipwreck/",       nullptr},
    {"minecraft:ruined_portal", "ruined_portal/", nullptr},
    {"minecraft:ocean_ruin", "underwater_ruin/", nullptr},
};

// —— 主世界结构集白名单 ——（worldgen.json 的 20 个结构集里有 3 个不属于主世界）
constexpr char const* kOverworldOnly[] = {"nether_complexes", "nether_fossils", "end_cities"};

constexpr int kRaritySpacingCommon    = 20;   // ≤20 → common
constexpr int kRaritySpacingUncommon  = 26;   // ≤26 → uncommon
constexpr int kRaritySpacingRare      = 34;   // ≤34 → rare，其余 very_rare

StructRarity rarityFromSpacing(int spacing) {
    if (spacing <= kRaritySpacingCommon) return StructRarity::Common;
    if (spacing <= kRaritySpacingUncommon) return StructRarity::Uncommon;
    if (spacing <= kRaritySpacingRare) return StructRarity::Rare;
    return StructRarity::VeryRare;
}

bool readText(std::filesystem::path const& path, std::string& out) {
    std::ifstream in(path, std::ios::binary);
    if (!in) return false;
    std::ostringstream buffer;
    buffer << in.rdbuf();
    out = buffer.str();
    return true;
}

// 去命名空间（"minecraft:igloo" → "igloo"）；没有前缀时原样返回
std::string_view withoutNamespace(std::string_view id) {
    auto const cut = id.find(':');
    return cut == std::string_view::npos ? id : id.substr(cut + 1);
}

// 一条 structure_set：placement 的 spacing/separation/salt + 引用表
bool parseSet(Json const& root, std::string const& id, VanillaSet& out, std::string& why) {
    auto const placement = root.find("placement");
    if (placement == root.end() || !placement->is_object()) {
        why = "缺 placement 对象";
        return false;
    }
    auto integer = [&placement](char const* key, int& value) {
        auto const it = placement->find(key);
        if (it == placement->end() || !it->is_number_integer()) return false;
        value = it->get<int>();
        return true;
    };
    if (!integer("spacing", out.spacing)) {
        why = "placement.spacing 缺失或不是整数";
        return false;
    }
    if (!integer("separation", out.separation)) {
        why = "placement.separation 缺失或不是整数";
        return false;
    }
    (void)integer("salt", out.salt);
    auto const items = root.find("structures");
    if (items == root.end() || !items->is_array()) {
        why = "缺 structures 引用数组";
        return false;
    }
    for (auto const& item : *items) {
        auto const ref = item.find("structure");
        if (ref == item.end() || !ref->is_string()) continue;
        int weight = 1;
        auto const w = item.find("weight");
        if (w != item.end() && w->is_number_integer()) weight = w->get<int>();
        out.items.emplace_back(ref->get<std::string>(), weight);
    }
    if (out.items.empty()) {
        why = "structures 引用数组为空";
        return false;
    }
    out.id = id;
    return true;
}

// 一条 structure：只留本插件消费的字段（type / start_pool / size / 起始高度）
bool parseStructure(Json const& root, std::string const& id, VanillaStructure& out) {
    auto const type = root.find("type");
    if (type == root.end() || !type->is_string()) return false;
    out.id   = id;
    out.type = type->get<std::string>();
    auto const pool = root.find("start_pool");
    if (pool != root.end() && pool->is_string()) out.startPool = pool->get<std::string>();
    auto const size = root.find("size");
    if (size != root.end() && size->is_number_integer()) out.size = size->get<int>();
    auto const hack = root.find("use_expansion_hack");
    if (hack != root.end() && hack->is_boolean()) out.useExpansionHack = hack->get<bool>();
    // max_distance_from_center：本版数据是整数；Java 26.x 也允许 {horizontal, vertical} 对象，
    // 只取 horizontal（vertical 默认 4064，等于不限；本插件的结构高度远小于它）
    auto const maxDistance = root.find("max_distance_from_center");
    if (maxDistance != root.end() && maxDistance->is_number_integer())
        out.maxDistanceFromCenter = maxDistance->get<int>();
    else if (maxDistance != root.end() && maxDistance->is_object()) {
        auto const horizontal = maxDistance->find("horizontal");
        if (horizontal != maxDistance->end() && horizontal->is_number_integer())
            out.maxDistanceFromCenter = horizontal->get<int>();
    }

    auto const projection = root.find("project_start_to_heightmap");
    if (projection != root.end() && projection->is_string())
        (void)parseHeightmapProjection(projection->get<std::string>(), out.projection);

// 认不出就保持 hasStartHeight=false（落位沿用"地表"），绝不猜一个高度。
    auto const startHeight = root.find("start_height");
    if (startHeight == root.end() || !startHeight->is_object()) return true;
    StartHeightRange range;
    if (readStartHeightProvider(*startHeight, range)) {
        out.startHeight    = range;
        out.hasStartHeight = true;
    }
    return true;
}

bool isOverworldSet(std::string_view id) {
    std::string_view const name = withoutNamespace(id);
    for (char const* excluded : kOverworldOnly)
        if (name == excluded) return false;
    return true;
}

// 拼图结构的声明跨度：根片摆在跨度盒**中心**，最远一片离根片 maxDistance 格，半宽必须 > maxDistance
// → 区块数 = maxDistance/8 + 1（村庄 80 → 11，古城 116 → 15）。
// 上限 kMaxSpan=16（validateStructureDef 同口径）。0 = 原版没写 → 不设距离门 → 1。
int32_t jigsawSpanFor(int32_t maxDistance) {
    if (maxDistance <= 0) return 1;
    return std::clamp(maxDistance / 8 + 1, 1, 16);
}

// 模板族的足迹 → 覆盖区块数。旋转会交换长宽，所以两个轴都取两者的最大值（保守但不越界）。
void fillSpan(StructureDef& def) {
    int maxX = 0;
    int maxZ = 0;
    if (!templateFamilyFootprint(def.templatePath, maxX, maxZ)) {
        def.spanX = 1;
        def.spanZ = 1;
        return;
    }
    int const chunks = (std::max(maxX, maxZ) + kChunkEdge - 1) / kChunkEdge;
    def.spanX        = std::clamp(chunks, 1, 8);
    def.spanZ        = def.spanX;
}

// jigsaw 的结构类型（Java 22w11a 起 village/pillager_outpost/bastion 合并成 jigsaw）
constexpr char const* kJigsawType = "minecraft:jigsaw";

enum class DefKind : uint8_t { Unsupported = 0, SingleTemplate = 1, Jigsaw = 2 };

// 结构集 × 结构 → StructureDef（公共字段 + 两条装配分支）。返回归类。
DefKind describeStructure(VanillaSet const& set, VanillaStructure const& structure, std::string const& ref,
                             StructureDef& def) {
    def.id           = ref;   // 用结构 id（不是结构集 id）：一条 set 可能引用多个结构
    def.name         = ref;
    def.spacing      = set.spacing;
    def.separation   = set.separation;
    def.rarity       = rarityFromSpacing(set.spacing);
    def.minY         = -64;   // 维度安全范围（D4：主世界 [-64,512)）；真正的落位判定在 server 层
    def.maxY         = 511;
    def.allowOnWater = ref.find("shipwreck") != std::string::npos ||
                       ref.find("ocean_ruin") != std::string::npos;
    def.startHeight  = structure.startHeight;
    def.hasStartHeight = structure.hasStartHeight;
    def.projection   = structure.projection;
    def.sourcePack   = "worldgen.json";
    def.sourceFormat = "java";
    def.idSalt       = structIdSalt(def.id);

    if (char const* family = vanillaTemplateFamily(structure.type)) {
        def.kind = TemplateKind::PackTemplate;
        // 族前缀 + 变体（"igloo/top"）；family 末尾自带 '/'，tail 为空时就是整族
        def.templatePath = std::string(family);
        for (FamilyRule const& rule : kFamilyRules)
            if (structure.type == rule.type && rule.tail) def.templatePath += rule.tail;
        fillSpan(def);
        return DefKind::SingleTemplate;
    }
    if (structure.type != kJigsawType || structure.startPool.empty()) return DefKind::Unsupported;
    // 拼图（S4-⑤）：装配参数全部来自原版 structure 定义，一个都不猜
    def.kind                  = TemplateKind::None;
    def.jigsawPool            = structure.startPool;
    def.jigsawDepth           = structure.size;
    def.useExpansionHack      = structure.useExpansionHack;
    def.maxDistanceFromCenter = structure.maxDistanceFromCenter;
    int32_t const span        = jigsawSpanFor(structure.maxDistanceFromCenter);
    def.spanX                 = span;
    def.spanZ                 = span;
    return DefKind::Jigsaw;
}

} // namespace

char const* vanillaTemplateFamily(std::string_view type) {
    for (FamilyRule const& rule : kFamilyRules)
        if (type == rule.type) return rule.prefix;
    return nullptr;
}

// 结构与结构集两段解析（从 loadVanillaWorldgen 抽出，R413 单函数 ≤60 行）。
// 顺序：先结构（结构集要引用它们），再结构集；各自逐条降级，不因为一条坏了就放弃整份数据。
void collectDefs(Json const& root, VanillaWorldgen& out) {
    auto const sets       = root.find("structure_set");
    auto const structures = root.find("structure");
    for (auto const& item : structures->items()) {
        VanillaStructure parsed;
        if (!parseStructure(item.value(), item.key(), parsed)) {
            ++out.issues;
            logInfo("[struct] 原版结构定义跳过 | {} 缺 type（期望字符串），实际 {}", item.key(),
                    item.value().dump().substr(0, 40));
            continue;
        }
        out.structures.push_back(std::move(parsed));
    }
    for (auto const& item : sets->items()) {
        VanillaSet parsed;
        std::string why;
        if (!parseSet(item.value(), item.key(), parsed, why)) {
            ++out.skippedSets;
            ++out.issues;
            logInfo("[struct] 原版结构集跳过 | {} 原因={}", item.key(), why);
            continue;
        }
        out.sets.push_back(std::move(parsed));
    }
    out.setsSeen = int(sets->size());   // 先记"读到多少个"：放不进网格的也算读到了
}

VanillaWorldgen loadVanillaWorldgen(std::filesystem::path const& path) {
    VanillaWorldgen out;
    if (path.empty()) {
        out.message = "未找到 worldgen.json";
        return out;
    }
    out.source = path.generic_string();
    std::string text;
    if (!readText(path, text)) {
        out.message = out.source + " 读不出来";
        return out;
    }
    Json root;
    try {
        root = Json::parse(text);
    } catch (std::exception const& e) {
        out.message = out.source + " JSON 解析失败：" + e.what();
        return out;
    }
    auto const sets       = root.find("structure_set");
    auto const structures = root.find("structure");
    if (sets == root.end() || !sets->is_object() || structures == root.end() || !structures->is_object()) {
        out.message = out.source + " 缺 structure_set/structure 对象";
        return out;
    }

    // 三段顺序：先结构（set 要引用它们），再结构集，最后统计模板池/处理器（S4/S5 用）
    collectDefs(root, out);
    auto const pools = root.find("template_pool");
    if (pools != root.end() && pools->is_object()) out.templatePools = int(pools->size());
    auto const proc = root.find("processor_list");
    if (proc != root.end() && proc->is_object()) out.processors = int(proc->size());

    out.loaded  = true;
    out.message = "结构集=" + std::to_string(out.sets.size()) + "/" + std::to_string(out.setsSeen) +
                  " 结构=" + std::to_string(out.structures.size()) +
                  " 模板池=" + std::to_string(out.templatePools) + " 处理器=" + std::to_string(out.processors) +
                  " 跳过集=" + std::to_string(out.skippedSets);
    return out;
}

std::string findVanillaWorldgenPath() {
    constexpr char const* kCandidates[] = {"mods/Rupina/packs/structures/worldgen.json",
                                           "packs/structures/worldgen.json"};
    std::error_code ec;
    for (char const* candidate : kCandidates)
        if (std::filesystem::is_regular_file(std::filesystem::path(candidate), ec)) return candidate;
    return {};
}

std::vector<StructureDef> buildVanillaStructureDefs(VanillaWorldgen const& worldgen) {
    std::vector<StructureDef> out;
    if (!worldgen.loaded) return out;

    // 结构 id 的两套写法必须归一：worldgen.json 的键是 "igloo"，而 structure_set 里引用写
    // "minecraft:igloo"。两边都去命名空间再查表（保留第一段，重复的 id 以先出现的为准）。
    std::map<std::string_view, VanillaStructure const*> byId;   // std::map：遍历顺序确定
    for (VanillaStructure const& structure : worldgen.structures)
        byId.emplace(withoutNamespace(structure.id), &structure);

    for (VanillaSet const& set : worldgen.sets) {
        if (!isOverworldSet(set.id)) continue;   // 下界/末地的结构集整体排除（见文件头）
        // 一个格子只接管一条拼图结构（原版 random_spread 也是按权重挑一条）。
        // 村庄集里有 5 种群系村庄，本插件不做群系过滤 → 只取第一条（JSON 顺序，确定性）；
        // 想全要就写进 catalog.json 显式覆盖。
        bool jigsawTaken = false;
        for (auto const& [ref, weight] : set.items) {
            (void)weight;   // 权重是"同格子挑哪一条"的概率，我们的网格每格只建一条 → 不用
            auto const it = byId.find(withoutNamespace(ref));
            if (it == byId.end()) continue;

            StructureDef def;
            auto const   kind = describeStructure(set, *it->second, ref, def);
            if (kind == DefKind::Unsupported) continue;
            if (kind == DefKind::Jigsaw) {
                if (jigsawTaken) continue;
                jigsawTaken = true;
            }
            if (char const* invalid = validateStructureDef(def)) {
                logInfo("[struct] 原版结构定义非法 | {} 原因={}", def.id, invalid);
                continue;
            }
            out.push_back(std::move(def));
        }
    }
    return out;
}

} // namespace rupina::structures
