"""Validate the released three-cabinet scene or a fresh export of the three examples."""
import argparse
from collections import Counter
import math
from pathlib import Path
from pxr import Usd, UsdGeom, UsdPhysics, UsdUtils


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(path, released=False):
    path = path.resolve(strict=True)
    stage = Usd.Stage.Open(str(path))
    require(stage and not stage.GetCompositionErrors(), "USD composition failed")
    layers, assets, missing = UsdUtils.ComputeAllDependencies(str(path))
    require(not missing, f"Missing dependencies: {missing}")
    require(len(layers) == 1, "Expected one USD layer")
    for asset in assets:
        file = Path(asset).resolve(strict=True)
        require(file.is_relative_to(path.parent), f"External asset: {file}")
    require(UsdGeom.GetStageUpAxis(stage) == 'Z' and UsdGeom.GetStageMetersPerUnit(stage) == 1,
            "Expected Z-up and metres")
    specs = {(0.8, 0.6, 1.8): (2, 4), (1.0, 0.6, 2.0): (4, 0), (1.0, 0.6, 1.8): (2, 4)}
    counts = Counter()
    for p in stage.Traverse():
        if p.HasAPI(UsdPhysics.ArticulationRootAPI):
            counts['articulations'] += 1
        if p.HasAPI(UsdPhysics.RigidBodyAPI):
            counts['bodies'] += 1
            mass = UsdPhysics.MassAPI(p).GetMassAttr().Get()
            require(mass and math.isfinite(mass) and mass > 0, f"Mass: {p.GetPath()}")
        if p.HasAPI(UsdPhysics.CollisionAPI) and UsdPhysics.CollisionAPI(p).GetCollisionEnabledAttr().Get():
            counts['colliders'] += 1
        if released:
            require(not p.HasAuthoredReferences() and not p.HasAuthoredPayloads(), str(p.GetPath()))
        for r in p.GetRelationships():
            for t in r.GetTargets():
                require(stage.GetObjectAtPath(t), f"Broken relationship: {r.GetPath()} -> {t}")
        dims = p.GetAttribute("userProperties:cabinet_dimensions_m").Get()
        if not dims:
            continue
        key = tuple(round(v, 4) for v in dims)
        expected = specs.pop(key, None)
        joints = Counter()
        for j in Usd.PrimRange(p):
            if not (j.IsA(UsdPhysics.RevoluteJoint) or j.IsA(UsdPhysics.PrismaticJoint)):
                continue
            joint = UsdPhysics.Joint(j)
            require(joint.GetJointEnabledAttr().Get(), f"Disabled joint: {j.GetPath()}")
            for link in (joint.GetBody0Rel(), joint.GetBody1Rel()):
                targets = link.GetTargets()
                require(len(targets) == 1 and targets[0].HasPrefix(p.GetPath())
                        and stage.GetPrimAtPath(targets[0]).HasAPI(UsdPhysics.RigidBodyAPI),
                        f"Joint target: {link.GetPath()}")
            lo, hi = (j.GetAttribute('physics:' + x + 'Limit').Get() for x in ('lower','upper'))
            require(math.isfinite(lo) and math.isfinite(hi) and lo < hi, f"Limits: {j.GetPath()}")
            joints[j.GetTypeName()] += 1
        actual = (joints['PhysicsRevoluteJoint'], joints['PhysicsPrismaticJoint'])
        require(actual == expected, f"{key}: expected {expected}, got {actual}")
        print(p.GetPath(), key, "hinges/slides", actual)
    require(not specs and counts['articulations'] == 3 and counts['bodies'] == 19,
            f"Missing sizes: {specs}. Physics: {counts}")
    require(counts['colliders'] >= 19, "Insufficient collision geometry")
    if released:
        ground = stage.GetPrimAtPath('/root/GroundPlane')
        require(ground and any(p.HasAPI(UsdPhysics.CollisionAPI) for p in Usd.PrimRange(ground)),
                "Missing ground collider")
        require(len(assets) == 36 and counts['colliders'] == 155, "Unexpected release contents")
    print("PASS", dict(counts), "assets", len(assets))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    parser.add_argument("--release", action="store_true", help="Also verify the bundled ground and texture counts")
    options = parser.parse_args()
    verify(options.scene, options.release)
