# K0.5 完整头部与原生导出

工作台内置网格转交、形态校验、材质投影、眼睑与睫毛烘焙、原生封包、肤色反校准和人物卡回读。自研脚本位于本目录和 tools，校准数据取自已导入的本机头模资源。没有外部开发仓库路径。

## 本机准备

1. 完成工作台的基础资源向导。完整卡包还需本机 Windows 版 Koikatu、BepInEx、KKAPI、Sideloader、ExtendedSave、.NET Framework 4 编译器、Blender 以及带 py 启动器的 64 位 Python 3.14。只导入头模资源包不能运行游戏编辑器。
2. 准备有权使用的两个 Shader 文件。源码位于 tools/kk_head_transfer/assets。使用兼容游戏版本的 Unity 编辑器与内置渲染管线，在空项目把 FixedIrisGaze.shader 放入 Assets，BuildHeadShaders.cs 放入 Assets/Editor，再运行 Tools → KoiForge Head → Build Windows shaders。Built 目录须有 fixed_iris_gaze.bundle 和 opaque_shader.bundle。导入会检查各自的 Shader 和材质。不同 Unity 版本的内置 Shader 打包可能有差异，尚需在目标游戏验证。源码发行不附带编译后的资源。
3. 双击 K05-Setup.cmd 选择游戏、Blender 和本机 Shader。安装器从 PyPI 安装 requirements.txt 中固定版本的依赖，保存在工作台数据目录下的 k05-python。设置文件 k05-local.json 只保存游戏和 Blender 路径，Shader 在 resources/k05。已安装的环境可用 --offline 检查。自定义数据位置可传 --home 指向 workspace 的父目录。

## 制作

先关闭游戏与工作室。新建角色并上传单张正面头像，点击「制作完整头部」。需要方舟生成素材时先确认请求预算，保持页面打开直到建模开始。已确认素材可直接复用。灰模不会启动 KK。

工作台启动隐藏的角色编辑器，测量主辅肤色，保存卡片并回读。卡片沿用初始测试角色的身体和服装。完成后按哈希清理本次临时插件和模组。请在结果区打开卡包目录，配套使用 K05-Palette.zip 中的 mods 和 UserData。成品位于 exports 下的任务目录，日志为 delivery.log。

独立的 K05-Palette.cmd 只处理已经烘焙的五材质 ZIPMOD、原始头像与同尺寸 mask.png。它不会二次处理已经输出的双材质成品。
