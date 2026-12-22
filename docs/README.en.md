# Parametric SimReady Cabinet

**Generate industrial cabinets from width, depth and height in Blender. Bake a PBR texture set per cabinet, then write door hinges, drawer slides and contact materials to OpenUSD. Choose any size within the supported ranges of 600–1,200 mm wide, 450–700 mm deep and 1,600–2,000 mm high. The generator includes 60 standard sizes. Three examples are listed below.**

<p align="center">
  <img width="720" alt="Generating 60 industrial cabinets in Blender"
       src="https://github.com/user-attachments/assets/63ef1800-113c-47db-a451-2eeed3afddba" />
</p>

[中文](../README.md) · [Three cabinets for Isaac Sim](https://github.com/tuqiangnihao/Parametric-SimReady-Cabinet/releases/download/v1.0.0/cabinet_3_merged.zip) · [Blender template](https://github.com/tuqiangnihao/Parametric-SimReady-Cabinet/releases/download/v1.0.0/cabinet_git.blend) · [Source ZIP](https://github.com/tuqiangnihao/Parametric-SimReady-Cabinet/archive/refs/tags/v1.0.0.zip)

*The animation above shows batch generation in Blender. The drawer interaction below shows a cabinet from the same series in Isaac Sim.*

## View the USDC in Isaac Sim

Extract the entire `cabinet_3_merged.zip` archive. Keep `textures/` and `SimpleBake_Bakes/` beside `cabinet_3_merged.usdc` with all subfolders intact. Open the USDC in Isaac Sim or usdview. The package contains a ground collider, three independent cabinets and their textures. Use Isaac Sim for the interaction checks below.

| Left to right | W × D × H in mm | Doors | Drawers | Hinges / slides |
|---|---|---|---|---|
| A | 800 × 600 × 1800 | Two solid upper doors | One column of four | 2 / 4 |
| B | 1000 × 600 × 2000 | Two glazed upper doors and two solid lower doors | None | 4 / 0 |
| C | 1000 × 600 × 1800 | Two glazed upper doors | Two columns of two | 2 / 4 |

1. Expand `/root` in the Stage tree. Select an `SM_Cab_Root*` and press **F** to frame it.
2. In the viewport display menu, enable **Physics** overlays for colliders and joints. Check that the hinges sit on the door edges and that the drawer cavities are open.
3. Press **Play** and check that the cabinets rest on the floor. Hold **Shift** and drag a door near its handle, then pull a drawer outward along its rails. The doors open in opposite directions through about 120°. The drawers have 0.49 m of travel. If the cabinet slides, reduce the drag force or generate a fixed base with `--base fixed` during post-processing.
4. Press **Stop** to reset. See the [NVIDIA PhysX viewport guide](https://docs.omniverse.nvidia.com/kit/docs/omni_physics/107.3/extensions/ux/source/omni.physx.ui/docs/dev_guide/viewport_overlays.html) for controls.

<p align="center">
  <img src="../assets/cabinet.gif" alt="Opening drawers in Isaac Sim">
</p>

## Build the three layouts

Extract the source ZIP and place `cabinet_git.blend` alongside `src/` and `examples/`. Open the template in **Blender 5.0 or later** (tested with 5.2.2 LTS) and save a working copy in the same folder. Keep the supplied parts and Geometry Nodes groups.

In Object Mode, press **Shift + F4** in the viewport. Enter the following lines in the Python Console to load the functions. Repeat after reopening the project.

```python
import bpy, runpy
cab = runpy.run_path(bpy.path.abspath("//examples/quickstart.py"))
build = cab["build"]
```

To append all three cabinets at once, run this line.

```python
cabs = cab["demo"]()
```

Alternatively, enter the calls individually. Choose one method to avoid duplicates.

```python
a = build(0.80, 0.60, 1.80, x_off=0.0, purge=False)
b = build(1.00, 0.60, 2.00, x_off=1.298788, purge=False)
c = build(1.00, 0.60, 1.80, x_off=2.694471, purge=False, door_ratio=0.69)
cabs = [bpy.data.collections[row["collection"]] for row in (a, b, c)]
```

- Dimensions in metres are width 0.60–1.20, depth 0.45–0.70 and height 1.60–2.00. `x_off` sets the X position in metres. Keep `purge=False` to preserve existing cabinets. The default removes previously generated cabinets.
- Cabinet C uses a door section ratio of 0.69 to reproduce the four-drawer example. The default of 0.55 gives eight drawers at these dimensions. The cabinet stores the override for part and mass calculations.

## Bake and export

Save a working copy before baking. Batch mode applies modifiers, links matching meshes, triangulates, writes physics tags, unwraps and packs UVs, then bakes each cabinet using Blender's native UV tools and Cycles. No additional add-ons are required.

```python
cab["bake"](collections=cabs, size=2048, samples=16)
```

- Check progress with `cab["jobs"]["batch_status"]()`. Call `cab["stop_batch"]()` to request a stop after the current channel. Keep the scene and view layer active.
- Defaults are 4096 pixels and 50 samples. Each cabinet writes 8-bit diffuse, metalness and roughness PNGs and a 16-bit normal PNG under `//SimpleBake_Bakes/`. Glass and some hardware keep their original materials.
- For a **single fresh cabinet**, use the following sequence instead of the batch call. Check UVs after the second line and return to Object Mode before running the third.

```python
cab["apply"](cabs[0])
cab["bake"](collections=[cabs[0]], size=2048, samples=16)
cab["bake_now"]()
```

Once the batch finishes, export to a fresh directory. For a single cabinet pass `[cabs[0]]`. The helper exports only the requested collections, preserves relative texture paths and custom properties, and keeps parent Xforms separate.

```python
cab["export_usdc"](cabs, bpy.path.abspath("//export/three.usdc"))
```

## Author physics and verify

Run these commands in **Windows PowerShell** at the repository root using a separate Python 3.12 environment.

```powershell
python -m pip install -r requirements.txt
python src/author_physics.py export/three.usdc
python examples/verify_scene.py export/three_physics.usdc
```

The post-processor reads `userProperties` to author rigid bodies, masses, collision shapes, contact materials, joints and limits. It can split handle colliders by contact region and add non-visual properties for recognized materials. Review unrecognized materials manually. Process the raw export once. The script preserves the input and refuses to overwrite an existing output. Use `-o export/other.usdc` to choose another name in the same directory.

**Add a ground plane before playing a fresh export in Isaac Sim.** The downloadable scene already includes its own ground and textures. Regeneration targets the mechanical layout. Meshes, texture names and texture counts may differ.

## Layout tests and bill of materials

```powershell
python examples/test_layout.py
python src/layout.py --w 0.80 --d 0.60 --h 1.80
python src/export_bom_xlsx.py
python examples/verify_scene.py path/to/cabinet_3_merged.usdc --release
```

- `src/layout_out/选型BOM.xlsx` covers the 60 standard presets. The custom ratio for C is outside this preset list.
- The release passed static checks for **3 articulations, 19 rigid bodies, 155 colliders, 8 revolute joints and 8 prismatic joints**, including dependency and joint target checks. Test the motion in Isaac Sim as described above.
- Mass, friction and resistance include estimates. Calibrate against measured equipment for robotics tasks. This project carries no NVIDIA certification.

## Credits

The author designed the assembly rules and tools, modeled the parts, prepared materials and reviewed results. AI assisted with Python development, batch debugging and validation workflows. See [catalog.py](../src/catalog.py) for part references. Third-party assets remain subject to their respective terms.
