# Parametric SimReady Cabinet

**从宽、深、高生成工业柜体，批量烘焙 PBR 贴图，再把门铰链、抽屉滑轨和接触材质写入 OpenUSD。
在尺寸范围内,尺寸不受限制: 宽W600-1200mm 深D450-700mm 高H1600-2000mm
有60个主要规格。下面列出的是三个参考案例**
<p align="center">
  <img width="720" alt="60Cabinets"
  src="https://github.com/user-attachments/assets/63ef1800-113c-47db-a451-2eeed3afddba" />
</p>


[English](docs/README.en.md) · [下载三柜场景](https://github.com/tuqiangnihao/Parametric-SimReady-Cabinet/releases/download/v1.0.0/cabinet_3_merged.zip) · [下载 Blender 模板](https://github.com/tuqiangnihao/Parametric-SimReady-Cabinet/releases/download/v1.0.0/cabinet_git.blend) · [源代码 ZIP](https://github.com/tuqiangnihao/Parametric-SimReady-Cabinet/archive/refs/tags/v1.0.0.zip)



*上图来自同系列柜体的 Isaac Sim 交互演示.*

## 直接在isaacsim中查看USDC文件

解压整个 `cabinet_3_merged.zip`。让 `textures/`、`SimpleBake_Bakes/` 和 `cabinet_3_merged.usdc` 保持同级，保留子目录。在 Isaac Sim 或USDView 中打开 打开 USDC。这个包包含一块碰撞地面、三个独立的柜体和贴图。

| 从左到右 | 宽 × 深 × 高（mm） | 门板 | 抽屉 | 旋转 / 滑动关节 |
|---|---|---|---|---|
| A | 800 × 600 × 1800 | 上部双开实门 | 单列四层 | 2 / 4 |
| B | 1000 × 600 × 2000 | 上下双开，仅上门开窗 | 无 | 4 / 0 |
| C | 1000 × 600 × 1800 | 上部双开窗门 | 两列两层 | 2 / 4 |

1. 在 Stage 树展开 `/root`，选中一台 `SM_Cab_Root*`，按 **F** 聚焦。按位置和尺寸辨认柜子，名称后缀会随生成顺序变化。
2. 打开视口眼睛菜单下的 **Physics**，显示碰撞形状和关节。检查抽屉内腔没有被整块凸包封死、门轴落在合页侧。
3. 点 **Play**，确认柜体落在地面上。按住 **Shift** 用鼠标抓取门把手附近向外拖，再沿滑轨拉动抽屉。样例门的开合范围约 120°，抽屉行程 0.49 m，左右门转向相反。若整柜滑动，可减小拖动力或在重新后处理时使用 `--base fixed`。
4. 点 **Stop** 复位。鼠标交互和覆盖层详见 [NVIDIA PhysX 视口说明](https://docs.omniverse.nvidia.com/kit/docs/omni_physics/107.3/extensions/ux/source/omni.physx.ui/docs/dev_guide/viewport_overlays.html)。

<p align="center">
  <img src="assets/cabinet.gif" alt="Isaac Sim 中的抽屉交互演示">
</p>


## 在 Blender 里生成三种规格

用 **Blender_5.0** 以上版本 打开模板。下载并解压源代码，把 `cabinet_git.blend` 放到与 `src/`、`examples/` 同级的目录。建议先在此目录另存一份工作副本，保留原有零件集合和几何节点。模板和脚本需要配套使用。

切到**物体模式**，在 3D 视口按 **Shift + F4**进入工作台，逐行输入。前两行只加载函数。

```python
import bpy, runpy
cab = runpy.run_path(bpy.path.abspath("//examples/quickstart.py"))
build = cab["build"]
```

**一次生成三台**，运行下面这一行即可。

```python
cabs = cab["demo"]()
```

**逐台输入**时可用下面的等价命令。两种方法任选其一，重复执行会增加柜子。参数顺序是宽、深、高，单位为米。`x_off` 指定柜体中心的 X 坐标。`purge=False` 保留已有柜子，直接调用 `build` 时省略它会替换已有生成柜体。

```python
a = build(0.80, 0.60, 1.80, x_off=0.0, purge=False)
b = build(1.00, 0.60, 2.00, x_off=1.298788, purge=False)
c = build(1.00, 0.60, 1.80, x_off=2.694471, purge=False, door_ratio=0.69)
cabs = [bpy.data.collections[row["collection"]] for row in (a, b, c)]
```

C 柜采用示例专用的门区占比 `0.69`。省略时，默认比例 `0.55` 会生成两列四层、共八个抽屉。比例随柜体保存，应用修改器时计算物料和质量也会读取同一数值。尺寸范围为宽 0.60–1.20 m、深 0.45–0.70 m、高 1.60–2.00 m，支持范围内的非标尺寸。更换工程或重启 Blender 后需要重新加载函数。

## 应用修改器、烘焙和导出

在新生成的三台柜子上运行下列命令。批量模式会逐台应用修改器、关联同类网格、三角化、写物理标签、共形展开 UV、打包并烘焙。先保存工作副本，烘焙会改变网格和材质。使用 Blender 内置 UV 工具与 Cycles，无需其他插件。

```python
cab["bake"](collections=cabs, size=2048, samples=16)
```

- 用 `cab["jobs"]["batch_status"]()` 查询进度。`cab["stop_batch"]()` 会请求在当前通道结束后停止。运行时保持当前场景和视图层。
- 默认分辨率 4096、采样数 50。每个柜体集合输出一套 Diffuse、Metalness、Roughness、Normal PNG 到 `//SimpleBake_Bakes/`。法线为 16 位，其余为 8 位。玻璃与部分五金沿用原材质。
- **单柜手动检查**时，在新柜上单独运行下列三行，不要再对已烘焙的柜子执行批处理。第二行完成后先检查 UV，再回到物体模式执行第三行。

```python
cab["apply"](cabs[0])
cab["bake"](collections=[cabs[0]], size=2048, samples=16)
cab["bake_now"]()
```

批量烘焙提示全部完成后，在 Blender 控制台导出到新的空目录。单柜导出时把第一个参数换成 `[cabs[0]]`。导出函数只选取目标柜体，保留自定义属性、材质与相对路径，关闭合并父级 Xform。

```python
cab["export_usdc"](cabs, bpy.path.abspath("//export/three.usdc"))
```

## 从标签生成物理属性

在**系统终端Windows_PowerShell**进入仓库根目录。以下命令使用独立 Python 3.12 环境，依赖只需在该环境安装一次。

```bash
python -m pip install -r requirements.txt
python src/author_physics.py export/three.usdc
python examples/verify_scene.py export/three_physics.usdc
```

后处理读取 `userProperties` 下的标签，创建刚体、质量、碰撞形状、物理材质、关节与限位，并为已识别的材质添加非视觉属性。门把手等混合材质零件可按接触区域拆分碰撞形状。未识别的非视觉材质需人工复核。已有物理配置的成品无需再次处理。脚本保留输入，输出重名时会停止，可用 `-o export/other.usdc` 指定同目录新文件。

**重新导出的三个柜体不含地面**，在 Isaac Sim 中先添加 Ground Plane 再运行。发布的成品含原始地面和原始贴图，重建场景的贴图数量和文件名可能不同。第三台的示例参数复现机械布局，材质和原始网格不保证逐字节一致。

## 检查与物料清单

```bash
python examples/test_layout.py
python src/layout.py --w 0.80 --d 0.60 --h 1.80
python src/export_bom_xlsx.py
python examples/verify_scene.py path/to/cabinet_3_merged.usdc --release
```

- `rules.py`、`catalog.py`、`layout.py` 负责尺寸规则、标准件选型和布局。Excel 位于 `src/layout_out/选型BOM.xlsx`，覆盖 60 个默认档位组合，不含 C 柜的自定义比例。
- 发布包通过静态检查，包含 **3 个关节系统、19 个刚体、155 个碰撞形状、8 个旋转关节和 8 个滑动关节**。脚本也检查材质依赖与关节连接。实际运动请按上方步骤在 Isaac Sim 中检查。
- 质量、摩擦和阻力含估算值，适合制作流程演示。用于特定机器人任务前，应按实物标定。项目名称不代表 NVIDIA 官方认证。

## 制作与协作

作者负责装配规则、零部件和材质制作、工具设计与结果检查。AI 辅助编写 Python 脚本、排查批处理问题和整理验证流程。标准件型号和参考链接见 [catalog.py](src/catalog.py)。第三方素材的使用与再分发以各自授权为准。
