# 本机制作与数据交换

工作台不分发 Blender。使用本机 Blender 5.2 的后台模式加载 blender-workers.txt 中的适配脚本。适配层处理网格、材质、形态键、姿态采样、UV 和渲染，其中也包含局部网格修整逻辑。其 GPL 授权覆盖脚本内的这些实现。核心程序使用独立的 Python 解释器，不加载 bpy。进程与文件分离本身不能决定作品的法律边界。

## 形变数据 v1

fit_kk_neutral.py 在拟合完成后调用 shape_arrays.export，将中性位置、变换矩阵与本机模板的表情通道转换为 shape_arrays_v1.npz。每个渲染器使用清单中的 prefix，_base 为 N×3 基础顶点，_deltas 为 K×N×3 形态键位移，_verify 指示是否复核变换后的键。顶点和通道顺序沿用匹配模板。Blender 脚本 build_kk_photo01_face.py 以 STB_PHOTO01_OUTPUT 指定的工作目录读取数据并创建模型，复核中性坐标和通道。首次运行请重新拟合，不可混用旧中间文件。

## 上睫毛间距修正 · RC2

适配脚本在 Blender 内对多个姿态采样并计算局部位移，检查位移预算、保存重载和姿态结果。无需启动工作台求解器。root_region.py 可通过 KK_BLENDER_TOOLS 指定配套 GPL 辅助脚本目录，默认按仓库相对路径定位。

工作台保留独立的MIT 许可工具 apps/head/backend/lash_region.py。它可另行处理 samples.npz 和 motion.npz，不属于适配代码。
