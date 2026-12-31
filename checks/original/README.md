# KoiForge Head 独立构建版

## 软件许可

工作台及自研 KKM 核心采用 [MIT 许可证](LICENSE)，允许商用、修改、闭源集成和转售。分发软件副本或其实质性部分时，请保留版权声明和许可全文。Blender 适配器继续采用 [GPL-3.0-or-later](BLENDER-SCOPE.md)，第三方组件保留各自许可。软件许可不授予游戏资源、私有模板、模型、角色或用户作品的权利。

## 完整头部制作版

将 MIT-source.zip 和 Blender-GPL-source.zip 解压至同一父目录，合并 HeadBuild。请保留两套许可。接口与运行要求见 [数据交换说明](PROTOCOL.md)。

先安装 [微软 Visual C++ v14 x64 运行库](https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist)。分发 ZIP 不含微软 VC 运行库 DLL，首次启动在两个 NumPy 私有目录使用系统已安装的 msvcp140.dll 创建本机副本，保留 NumPy 要求的文件名。不会修改系统目录。构建依赖和构建时生成的程序目录仅供本机使用，不得上传。

本机安装 Blender 5.2，已测试版本为 5.2.2。自动检测 Program Files 下 Blender Foundation/Blender 5.2/blender.exe。其他路径可在启动前设置环境变量 KOI_HEAD_BLENDER 为可信 blender.exe 的绝对路径。临时指定可在程序目录运行以下 PowerShell 命令。

~~~powershell
$env:KOI_HEAD_BLENDER = 'D:\Tools\Blender\blender.exe'
.\Head.cmd
~~~

Windows x64，建议将完整离线包解压到短路径，例如用户主目录下的 HeadBuild。不要直接在压缩软件中运行。

## 双击构建

1. 确认本目录同时包含 Build.cmd、build.py、sources.txt、dependencies.json 和 vendor 目录。只有源码时，请将配套离线依赖解压至此。
2. 双击 Build.cmd。构建会检查离线依赖、编译 TypeScript 和前端资源、组装 Python、Blender 适配器和 KKM，并在本机做离线检查。请保留至少 10 GB 可用磁盘空间。
3. 构建成功后，dist 中会出现带时间戳的便携程序目录和对应 ZIP。每次使用新名字，保留旧版本。
4. 双击成品目录中的 Head.cmd。首次启动选择游戏根目录和含有 KK_BlendShapeInfo.json 的 PMX 导出目录。向导使用本机文件生成并验证十个模板文件，无需下载私有模板包。仅支持满足当前网格和通道规格的导出，详见 [本机模板与数据说明](LOCAL-RESOURCES.md)。可跳过方舟配置，在线生成需另外配置自己的密钥，可能产生费用。关闭服务后双击 Setup.cmd 可重开向导。

组装过程不需要游戏安装、PMX、方舟账号、工作台安装、ComfyUI 或网络。首次运行完整制作仍需合法的模板资源。与便携版共用本机便携工作区和模板缓存，请勿同时启动两个实例。发布测试请另用独立的 Windows 用户。

## 修改与测试

- apps/head/frontend 存放 React 前端，构建时从源码重新编译。apps/head/backend 存放头壳服务、单图适配及 KKM 节点，apps/launcher/backend 中为本项目收录的公共模块。
- apps/head/tasks 提供 Python 调度，可选编辑器位于 apps/head/frontend/studio。runtime/custom_nodes 保留与现有模板和 Blender 脚本相容的文件布局。integrations/head 包含素材与方舟服务。
- sources.txt 为构建文件清单。编辑已列出的代码后可以直接重新构建。添加文件时请登记相对路径。KKM 底层工具按 origin.json 锁定，修改此部分需同步核对版本和模板兼容性。
- vendor 包含编译用解释器、运行依赖及离线压缩包。dependencies.json 仅固定依赖文件，不会锁死可编辑源码。更新运行库或前端依赖时需重新准备对应离线包并更新摘要。
- 调试时可运行 Build.cmd --folder-only，跳过成品压缩。构建过程不会执行方舟请求或读取真实密钥。

在源码目录中可运行以下测试。桌面测试使用模拟凭据。

~~~powershell
.\vendor\python\python.exe -B -X utf8 -m unittest test_wizard test_resources test_template
.\vendor\python\python.exe -B -X utf8 -m unittest discover -s tests/launcher
~~~

## 分发边界

使用 python -B community_export.py 导出两套源码。此命令仅打包清单内文件，不打包已运行的程序目录。vendor 和成品仍含需审查的第三方软件。实际运行时会将校验通过的模板写入程序目录。仅评估构建时输出的原始 ZIP，不要将已运行的程序目录重新压缩分享。不要把它们提交到公开仓库。源码与离线依赖分开保存，未包含个人角色库、游戏资源包、PMX 原件、凭据和任务输出。第三方组件仍需完成分发审查。

## 来源与许可状态

可选蓝图画布基于 Open AGI  bfbb7db9604989368a30da3a496e8e98c03252f8，改动说明和 MIT 许可见 notices/frontend.txt。third_party/pymeshio 为 3.0.1 原版读取模块子集，遵守 notices/pymeshio.txt 中的 zlib 许可。所有第三方代码沿用原有条款。

项目方于 2026-12-30 确认 KKM 核心算法由团队从零开发。此声明不代表对游戏数据、衍生模板或第三方软件的授权。本次为本地发布候选版，尚未对外发布。

本版移除 FMOD 音频组件和 OpenCV 的视频插件。UnityPy 元数据仍声明 fmod_toolkit 依赖，音频导出不在本版功能范围内。Blender 自带的多媒体功能未移除。前端和 Node.js 声明在 notices 下。Node.js v26.13.1 声明取自 https://github.com/nodejs/node/blob/v26.13.1/LICENSE 。Open AGI 声明位于 apps/openagi/LICENSE-OpenAGI 。

已导入的本机模板文件不会被覆盖。需换版时请使用新的解压目录。自动化本机验证可用环境变量 KOI_HEAD_TEMPLATE 指定匹配的私有 ZIP。模板导入校验不会替代所有权证明。生成数据和本机摘要不进入分发包。不同角色请使用独立解压目录。

