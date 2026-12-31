# 本机模板与数据说明

首次使用请准备自己有权处理的原始文件。不要下载陌生人的私有模板，也不要把原始文件、生成的模板、用户工作区或已启动过的安装目录上传到公开仓库。

## 直接读取原生资源

首次启动选择「选择游戏目录」，指定包含 abdata 的游戏根目录，旧 PMX 一栏留空。程序仅读取以下七个本地文件，不启动游戏，不需要 BepInEx 或导出插件。

~~~text
abdata/chara/bo_head_00.unity3d
abdata/list/customshape.unity3d
abdata/chara/mt_eyebrow_00.unity3d
abdata/chara/mt_eyeline_up_00.unity3d
abdata/chara/mt_eyeline_down_00.unity3d
abdata/chara/mt_nose_00.unity3d
abdata/chara/mt_eye_00.unity3d
~~~

也可用「导入 ZIP」，把上述七项放在 game/ 下，根目录附 SHA256SUMS.txt，格式见下节。纯原生包不含 pmx/。工作台只支持已验证的主脸拓扑、蒙皮、口型和纹理格式。采用固定的参考投影和默认材质组合，原生文件不包含某个玩家捏脸后的几何。默认头模与自定义角色可能有外观差异。

## 保留旧角色

在新解压的工作台首次选择「迁移旧模板」，指向本机可信的旧版 Head 程序目录。需要旧目录内的已生成模板和当前 Windows 用户的旧缓存，读取其中的游戏资源和六张贴图，无需旧 PMX 文件、导出 JSON 或运行旧程序。迁移不覆盖旧模板。旧缓存缺失时可继续使用原资源包或手动导入。

## 兼容旧版 ZIP

首次运行 Head.cmd，在导入模板页点击“选择 ZIP 并导入”。选择本人可信的完整私有资源包，无需解压。压缩包根目录需包含 game/abdata、pmx 和 SHA256SUMS.txt（每行 SHA-256、两个空格、相对路径，路径用正斜杠）。向导只解压指定输入并按清单校验，忽略内置模板备份，重新生成本机模板。清单无法证明来源。成功后可移走 ZIP。已有模板不会被覆盖，如需切换，请使用全新解压的程序目录。

## 旧版双目录导入

1. 游戏根目录应含 abdata/chara/bo_head_00.unity3d、abdata/chara/bo_head_50.unity3d 和 abdata/list/customshape.unity3d。
2. 同一次匹配的 PMX 导出应含 model.pmx、KK_BlendShapeInfo.json、KK_ChaFileCustomFace.json 和以下六张贴图。

~~~text
cf_m_mayuge_00_MT_CT.png
cf_m_eyeline_00_up_MT_CT.png
cf_m_eyeline_down_MT_CT.png
cf_m_noseline_00_MT_CT.png
cf_m_hitomi_00_cf_Ohitomi_L02_MT_CT.png
cf_m_hitomi_00_cf_Ohitomi_R02_MT_CT.png
~~~

3. 启动 Head.cmd，选择上述两个目录。程序本地读取模型、通道与骨骼数据，重建口型、基准网格、遮罩与标记，再逐项核对 SHA-256。请在可写的解压目录运行。生成过程不需要方舟或私有 ZIP。校验主脸拓扑、顶点和通道规格、蒙皮与口型映射。不同角色允许有不同坐标。新生成的数据使用本机独立摘要，工具源码仍按发行版清单验证。仅有游戏安装目录、任意 PMX 或不同的通道版本均不保证兼容。没有匹配的合法导出时无法运行完整制作。
4. 若提示不匹配，请检查模型、贴图和配置是否来自同一次受支持的导出。请勿修改摘要。只使用可信的本地文件。需要重新导入时请解压到新目录，先备份已有数据。

校验通过的十个模板文件写入程序下 runtime/custom_nodes/koiforge_kkm/engine 的 cache 和 resources。运行缓存中的九个文件另存于 %LOCALAPPDATA%/KoiForgeHeadPortableResources 下的 v1 或模板摘要/v1。首次生成使用临时目录，退出时清理。已设置 KOI_HEAD_TEMPLATE 时优先使用指定的兼容包；若要本地重建，请先取消该变量。资源的持有与再分发授权由使用者自行核实。

在线生图是单独的可选操作。使用自己的方舟账户，提交前请确认有权发送输入素材并了解服务费用。请勿将密钥、角色图片和日志上传到公开仓库。
