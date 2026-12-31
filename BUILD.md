# Windows 一键构建

## 首次构建

1. 在 Windows x64 上准备一个短的可写目录，例如 D:\KFH。请预留约 6 GB 临时空间。使用系统自带 Windows PowerShell、curl.exe（7.71 或更高版本）和 .NET ZIP 支持。无需预装 Python、Node.js、npm、Git 或编译器。若使用 Git 克隆而非源码 ZIP，会额外使用 Git 检查跟踪文件。
2. 使用配套的一键构建套件时，完整解压后直接执行第 3 步。单独取得主仓库时，请把 KoiForge-Head-Blender 目录、KoiForge-Head-Blender-RC2.zip、KoiForge-Head-Blender-main.zip 或 Blender-GPL-source.zip 放在主仓库旁。也支持将配套 ZIP 放在 Build.cmd 所在目录。无需从网上搜索未知的适配脚本。
3. 双击主目录的 Build.cmd。首次构建从官方源获取并校验依赖，在临时目录装配源码、编译前端、安装运行库和验证节点。请等待输出最终的 Output 路径。若下载中断，再次双击即可复用已完整校验的文件。
4. dist 下生成带时间戳的 Head-OnlineBuild 目录、对应的 .zip 和 .zip.sha256。可在文件所在目录运行 Get-FileHash -Algorithm SHA256 文件名，与 .sha256 比对。目录供本机检查，便携测试使用原始 ZIP。不要把已经导入资源的目录重新打包。

## 依赖策略

[下载锁文件](downloads.lock.json)列出所有官方文件。锁定 Python 3.12.10（界面及引导）、Python 3.14.11（原生计算）和 Node.js 26.13.1。两个 Python 使用 python.org Windows 安装管理器索引列出的完整 x64 ZIP，不改系统 Python。Node.js 使用 nodejs.org 官方 ZIP，同时比对 node.exe 摘要。Python 依赖取自 PyPI 的 files.pythonhosted.org，前端依赖取自 registry.npmjs.org。PyPI 与运行时使用 SHA-256，npm 使用 SHA-512。

仅导入选定的 Windows wheel 和纯 Python 模块。tpk_ar 从源码归档提取，保留许可及元数据。不运行 setup.py、npm 生命周期脚本或全局安装命令。不下载 Blender、游戏资源、用户模板或密钥。构建与制作是两个阶段。

下载缓存保存在 .head-cache，每次构建重新校验。缓存齐全后可断网重建，缓存缺失或损坏时需联网。原版 dependencies.json 仅记录原始离线发行快照。本入口对正式下载锁校验后，在临时目录重新生成依赖布局和文件清单，原始源码及用户的 vendor 不受影响。生成包的 notices/downloads.lock.json 记录本次实际依赖。压缩时间和构建路径可能影响产物摘要。

## 命令和故障定位

- Build.cmd --check 仅检查和装配两份源码，首次仍需获取引导解释器。
- Build.cmd --folder-only 构建本机目录，不输出便携 ZIP。
- 已有 Python 3.12 或更高版本时，可执行 python -B checks/test_bootstrap.py 运行离线负向测试，再执行 python -B checks/source_check.py 检查仓库。
- 若提示校验错误，请检查下载代理、源文件版本、磁盘空间及目录权限。不要修改摘要来接受未知文件。若缺少适配仓库，请检查是否多解压了一层。
- 已验证的源码基线按字节锁定。修改发行清单时须先核对来源、版本、目标架构和许可，再更新 checks 下的相关记录。升级引导解释器还需同时更新 Build.cmd 和 checks/bootstrap.py 中的固定摘要。
- 目标电脑启动时自动检测微软 Visual C++ v14 x64 和 Blender 5.2。缺失时下载官方文件，校验微软签名、产品及 Blender ZIP 的固定 SHA-256。离线机器请预先安装两者。参见 [本地资源说明](LOCAL-RESOURCES.md)。离线构建成功不等于取得整包再分发授权。
