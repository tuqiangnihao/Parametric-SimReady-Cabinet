"""Run in Blender with the template open. Loading this module builds nothing."""
import runpy
from pathlib import Path

import bpy

SRC = Path(__file__).resolve().parents[1] / "src"
build = runpy.run_path(str(SRC / "build.py"))["build"]
jobs = runpy.run_path(str(SRC / "bake.py"))
apply = jobs["apply_collection_modifiers"]
bake = jobs["run"]
bake_now = jobs["bake_now"]
stop_batch = jobs["stop_batch"]


def demo():
    """Append the three reference layouts without removing existing cabinets."""
    rows = [
        build(0.80, 0.60, 1.80, x_off=0.0, purge=False),
        build(1.00, 0.60, 2.00, x_off=1.298788, purge=False),
        build(1.00, 0.60, 1.80, x_off=2.694471, purge=False, door_ratio=0.69),
    ]
    return [bpy.data.collections[row["collection"]] for row in rows]


def export_usdc(collections, path):
    """Export only the requested cabinet collections, in Object Mode."""
    path = Path(path).resolve()
    if path.suffix.lower() != ".usdc" or path.exists():
        raise ValueError("Choose a new .usdc file")
    objects = {obj for c in collections for obj in c.all_objects}
    if not objects or bpy.context.mode != "OBJECT":
        raise ValueError("Choose generated cabinets in Object Mode")
    if any(o.name not in bpy.context.view_layer.objects or not o.visible_get() for o in objects):
        raise ValueError("Show all cabinet parts in the active view layer before exporting")
    if any(o.modifiers for o in objects if o.type == "MESH"):
        raise ValueError("Apply modifiers first")
    old = list(bpy.context.selected_objects)
    try:
        bpy.ops.object.select_all(action="DESELECT")
        for obj in objects:
            obj.select_set(True)
        if set(bpy.context.selected_objects) != objects:
            raise RuntimeError("Check object selection restrictions")
        path.parent.mkdir(parents=True, exist_ok=True)
        status = bpy.ops.wm.usd_export(
            filepath=str(path), selected_objects_only=True, export_custom_properties=True,
            custom_properties_namespace="userProperties", root_prim_path="/root",
            merge_parent_xform=False, use_instancing=False, relative_paths=True,
            export_uvmaps=True, export_normals=True, export_materials=True,
            generate_preview_surface=True, export_textures_mode="NEW",
            export_animation=False, export_cameras=False, export_lights=False,
            convert_world_material=False, overwrite_textures=False)
        if "FINISHED" not in status:
            raise RuntimeError(str(status))
    finally:
        bpy.ops.object.select_all(action="DESELECT")
        for obj in old:
            obj.select_set(True)
    return str(path)
