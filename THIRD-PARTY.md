# 代码来源和依赖

- 可选蓝图画布改编自 Open AGI，来源为 [bfbb7db](https://github.com/plusdd234/openagi/tree/bfbb7db9604989368a30da3a496e8e98c03252f8)。[MIT 许可](apps/openagi/LICENSE-OpenAGI)及[前端声明](notices/frontend.txt)包含署名和改动说明。
- third_party/pymeshio 包含 [pymeshio 3.0.1](https://pypi.org/project/pymeshio/3.0.1/) 读取模块子集，见 [zlib 条款和摘要](notices/pymeshio.txt)。
- [依赖记录](DEPENDENCIES.csv)列示 RC1 审核的 Python 与前端组件。路径是候选程序或构建包内的证据位置。它不代表所有二进制均可单独再发布。Node.js 仅用于构建。Tcl/Tk 和其他声明在 notices 目录。
- Blender、本机游戏、PMX 导出、图像以及在线服务的授权分别适用，不随本仓库提供。

新版构建入口实际下载内容以 downloads.lock.json 为准，不包含仅供测试的 Playwright 及未使用的 GNU 版 Rollup 平台包。使用官方发行源不会自动转移第三方组件的分发许可。运行库、应用和适配层的授权范围须分别核对。

## K0.5

K05-Setup.cmd 在用户本机从 PyPI 安装 apps/head/backend/k05/requirements.txt 中的依赖。tpk-ar 从源码构建。依赖保留各自许可。游戏、人物卡及编译后的 Shader 资源不随源码分发。
