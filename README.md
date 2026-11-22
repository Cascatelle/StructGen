# StructGen

Minecraft 基岩版服务端的**结构数据层**。

## 它做什么

输入是数据文件，输出是纯数据的结构计划，用于Rupina的结构生成

```
输入                                      输出
─────────────────────────────────────    ─────────────────────────
Java 数据包（worldgen/structure_set …）     StructurePlan
Bedrock 行为包（worldgen/structures …）      · 一条条方块记录（坐标 + 方块种类 + 状态）
原版 worldgen.json + .bin 模板              · 覆盖的区块范围
                                            · 待挂的战利品表（坐标 + 表名 + 种子）
```

## 为何存在

这个库是从Rupina里抽出来的，用于降低维护成本

## 数据格式

模板是一个自定义的二进制格式，不是 NBT。

原因：原版 `.nbt` 是 Java 的大端 NBT，服务端每次读都要解一遍，而且结构模板里大量是 `structure_void`（体积占位）和 `jigsaw`（装配标记）——这两类在落块时都不需要。

所以转换器（不在本仓库）会把 `.nbt` 转成 `.bin`：只留真正要摆的方块、压掉占位方块，并把 jigsaw 连接器单独存一段（装配要用，但不摆进世界）。

格式细节见 `src/structures/NbtPack.cpp` 的注释。

## 目录

```
src/structures/
  StructureCatalog.h       结构目录的类型声明
  StructureDef.h           统一的结构定义（Java / Bedrock / 内置 三路都折成它）
  StructureVanilla.*       原版 worldgen.json → 结构集 / 模板池 / 处理器
  StructurePackLoader*     Java 数据包 / Bedrock 行为包扫描与解析
  StructureTemplate*       模板索引、读取、摆放、缺失降级
  Nbt*  BlockMap.*         NBT 解析 + 方块名映射
  StructurePlanner.*       候选网格 → 计划
  StructureJigsaw*         拼图：池、连接器、递归装配、碰撞、战利品收集
  StructureSlicer.h        计划 → 按区块切片
  StructureCache.*         计划缓存
  StructureBuilders.*      内置 C++ 生成器（少数几个手写结构用）
tools/check_layering.py    分层检查
```

## 许可

LGPL-3.0-or-later。完整文本见 `LICENSE`（LGPLv3），它引用的 GPLv3 全文见 `LICENSE.GPL`。

商用、闭源链接都可以，但修改本库本身时需要把改动也按 LGPLv3 公开。
