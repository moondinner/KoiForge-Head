# KoiForge Head

Windows x64 单图头部制作工作台。输入正面头像，经过分区、头型拟合、贴图、耳朵和眼睑处理，生成可在 Blender 中检查的头部模型。无需全身参考图。完整制作还需要本机的兼容角色基础资源和 Blender 适配脚本。

**MIT · 工作台与 KKM 核心**

工作台及自研 KKM 核心采用 [MIT 许可证](LICENSE)，允许商用、修改、闭源集成和转售。分发软件副本或其实质性部分时，请保留版权声明和许可全文。Blender 适配器继续采用 [GPL-3.0-or-later](BLENDER-SCOPE.md)，第三方组件保留各自许可。软件许可不授予游戏资源、私有模板、模型、角色或用户作品的权利。

## 使用候选程序

1. Windows x64 下双击 Head.cmd 或 Setup.cmd。启动器先检查 VC++ v14 x64 和 Blender 5.2。缺少时联网下载[微软运行库](https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist)和 [Blender 5.2.2 便携版](https://www.blender.org/download/previous-versions/)。VC++ 安装可能需要管理员确认或重启。Blender 解压至当前用户的 %LOCALAPPDATA%\KoiForgeHeadPortableResources\tools。已有可用版本时无需下载。若组织策略禁止脚本，请联系管理员。
2. 如已取得候选程序，将 ZIP 解压到新的可写目录，运行 Head.cmd。若 Blender 未被自动识别，将环境变量 KOI_HEAD_BLENDER 设为可信 blender.exe 的完整路径。
3. 选择游戏根目录或原生资源 ZIP 即可生成标准头模，无需 KKBP Exporter、PMX 或启动游戏。若需保持旧角色外观，请先选择「迁移旧模板」或导入旧资源包。详见[本机资源](LOCAL-RESOURCES.md)。
4. 工作台使用本机 8768 端口。可跳过方舟配置，在线生图使用自己的账户并可能计费。完整离线制作需要预先准备好的五官及分区素材。

## K0.5 原生交付

基础拟合延续 K0.3。完整制作新增眼睑与眉睫烘焙、KK 主辅肤色校准、ZIPMOD 与配套人物卡。先完成基础向导，再按 [本机准备](apps/head/backend/k05/README.md) 配置 K05-Setup.cmd。需自备 KK、插件和本机 Shader，单独的头模资源包只能满足建模。

## K0.3 基础拟合

完整头部在眼睑烘焙时检查双眼。仅当原生网格、虹膜 UV 偏移、材质和默认闭眼量均匹配已验证的大虹膜样本时，才调整虹膜深度、取样范围、眉毛材质槽和默认闭眼量。其他眼型沿用原流程。可在眼睑输出目录的 uv_checks.json 查看 eye_alignment 中的处理结果或跳过原因。已有模型需重新制作才会应用。

角色工作台的「制作灰模」和「制作完整头部」统一使用 K0.3 实测下颌与上睫毛贴合流程。单头像素材和带融合参数的组合素材都使用这条路线。程序从原始分区生成去耳副本，检查配准后拟合下颌。完整制作继续处理贴图、上睫毛、耳朵和眼睑。分区校验失败时请修正原素材。原 K0 蓝图仍可在编辑器中手动使用。

要复现已有角色的脸型，请使用制作该角色时的基础头模模板。同一套素材换用不同模板时，配准和滑杆求解结果可能变化。成品保留 KK 原生头部的开放后缘，背面可能看见内部结构。请搭配目标发型和身体检查覆盖与颈口。

## 本地任务调度

头壳和素材任务在独立的 Python 工作进程中调度。Node.js 只在源码构建时编译前端，便携程序无需安装或启动 Node.js。新蓝图使用 koiforge/head@1，读取旧版 koiforge/openagi@1 时在内存中转换，原文件保留到用户主动保存。可选蓝图精调画布仍保留 MIT 署名及许可，见 THIRD-PARTY.md。

## 头部制作接口

工作台直接调用本地 Python 函数。操作清单、输入选项和输出类型由 apps/head/tasks 管理，不加载第三方节点插件。工作台可读取受支持的旧工作流文件，实际执行只使用内置操作。runtime/custom_nodes 目录名称为保留原引擎资源和 Blender 适配脚本路径而沿用。

## 仓库与构建

本仓库提供工作台和独立计算工具。另一个仓库 KoiForge-Head-Blender 按 GPL-3.0-or-later 提供 37 个适配脚本，见[文件清单](blender-workers.txt)。两部分适用不同许可。第三方代码保留原许可，见[来源说明](THIRD-PARTY.md)。

## 双击构建便携版

配套构建套件解压后双击 **Build.cmd**。单独下载主仓库时，将配套的 KoiForge-Head-Blender 目录或其 RC2 ZIP 放在主仓库旁。构建器自动识别适配源码，按 [downloads.lock.json](downloads.lock.json) 下载并校验官方依赖，输出到 dist。首次需联网，无需内部 vendor 目录或预装 Python 和 Node.js。

[构建、缓存与校验](BUILD.md) · [数据协议](PROTOCOL.md) · [常见问题](FAQ.md) · [版本记录](CHANGELOG.md)

源码套件分别提供 MIT 工作台和 GPL 适配器，分发时请保留两套许可、适配器对应源码及第三方声明。公开版本提供源码。本地构建的便携包包含额外依赖，未列入此次公开发行范围。

[参与开发](CONTRIBUTING.md) · [安全与隐私](SECURITY.md)
