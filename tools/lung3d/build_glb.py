"""Build the 3D lung GLB used by the viewer (app/static/viewer).

Three sources of the base lung shape, same output:

  procedural  a simple synthetic lung pair made in code (default; no download,
              no licence question; good enough for development and the demo)
  masks       lung masks from a real public CT, e.g. TotalSegmentator output
              (lung_upper_lobe_left.nii.gz, ...). Run TotalSegmentator on a
              GPU notebook (see tools/lung3d/README.md), then build here.
  obj         an existing mesh, e.g. the BodyParts3D right/left lung OBJ
              (CC BY 4.0, credit required).

The script then adds three ILLUSTRATIVE morph targets (stage_mild,
stage_moderate, stage_severe). Each target is an increment on the previous one,
so the viewer sets weight_i = clamp(s - i, 0, 1) for a stage s in [0, 3]
(app/visual/lung_stage.py).

What the morph targets do (artistic choices loosely based on textbook signs of
emphysema; they are NOT measurements and NOT a prediction):
  * over-inflation: the lung grows a little, mostly downwards and forwards;
  * flatter diaphragm: the concave base is pushed down and flattened;
  * bulges in the upper part of the lung (smoking-related centrilobular
    emphysema is usually worse in the upper zones).

Axes of the output (glTF is Y-up, metres):
  +X = patient's left, +Y = up (superior), +Z = front (anterior).
  From NIfTI RAS+ (x right, y anterior, z superior): (x, y, z) -> (-x, z, y).

Usage:
  python -m tools.lung3d.build_glb --out app/static/viewer/models/lungs.glb
  python -m tools.lung3d.build_glb --source masks --masks-dir seg/ --out lungs_ct.glb
  python -m tools.lung3d.build_glb --source obj --obj right.obj left.obj --out lungs_bp3d.glb
"""
from __future__ import annotations

import argparse
import json
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MORPH_NAMES = ("stage_mild", "stage_moderate", "stage_severe")
SEED = 2026


# ----------------------------------------------------------------------------- meshes
@dataclass
class Part:
    name: str
    vertices: np.ndarray  # (n, 3) float, metres, output axes
    faces: np.ndarray     # (m, 3) int
    morph: bool = True    # lungs get morph targets, airways do not


def _smooth_trimesh(verts: np.ndarray, faces: np.ndarray, iterations: int = 15):
    import trimesh
    m = trimesh.Trimesh(verts, faces, process=True)
    trimesh.smoothing.filter_taubin(m, lamb=0.5, nu=-0.53, iterations=iterations)
    # keep the biggest connected piece (marching cubes can leave crumbs)
    parts = m.split(only_watertight=False)
    if len(parts) > 1:
        m = max(parts, key=lambda p: len(p.faces))
    return np.asarray(m.vertices, dtype=np.float64), np.asarray(m.faces, dtype=np.int64)


def _mc(volume: np.ndarray, spacing: tuple[float, float, float], origin: np.ndarray,
        level: float = 0.0):
    from skimage.measure import marching_cubes
    v, f, _, _ = marching_cubes(volume, level=level, spacing=spacing)
    return v + origin, f


def procedural_parts(step_mm: float = 4.0) -> list[Part]:
    """Synthetic lungs from implicit shapes (mm), then marching cubes."""
    xs = np.arange(-170, 170 + step_mm, step_mm)   # left-right (+ = patient left)
    ys = np.arange(-140, 210 + step_mm, step_mm)   # up
    zs = np.arange(-110, 110 + step_mm, step_mm)   # front
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")

    def lung(side: int) -> np.ndarray:
        """Signed field, > 0 inside. side=-1 right lung (X<0), +1 left lung."""
        cx = 78.0 * side
        base, apex = -115.0, 120.0
        h = np.clip((Y - base) / (apex - base), 0.0, 1.0)
        # horizontal radii shrink towards the apex (rounded cone)
        a = 62.0 * np.sqrt(np.clip(1.0 - h ** 2.2, 0.0, 1.0)) + 4.0   # left-right
        b = 88.0 * np.sqrt(np.clip(1.0 - h ** 2.6, 0.0, 1.0)) + 4.0   # front-back
        # flatter medial side (mediastinum): shift the centre outwards near the middle
        dx = (X - cx) / a
        dz = (Z + 8.0) / b
        inside = 1.0 - (dx ** 2 + dz ** 2)
        # diaphragm dome pushes up into the base
        dome = base + 38.0 * np.exp(-(((X - cx) / 55.0) ** 2 + ((Z + 5.0) / 70.0) ** 2))
        inside = np.minimum(inside, (Y - dome) / 25.0)
        inside = np.minimum(inside, (apex - Y) / 25.0)
        # mediastinum: nothing within 22 mm of the midline
        inside = np.minimum(inside, (np.abs(X) - 22.0) / 20.0)
        # heart: one ellipsoid left of the midline; it carves the cardiac notch of the
        # left lung and a shallow hollow in the right lung
        heart = ((X - 18.0) / 72.0) ** 2 + ((Y + 72.0) / 70.0) ** 2 + ((Z - 30.0) / 72.0) ** 2
        inside = np.minimum(inside, (heart - 1.0) * 1.5)
        return inside

    origin = np.array([xs[0], ys[0], zs[0]])
    parts = []
    from scipy.ndimage import binary_opening, gaussian_filter, generate_binary_structure, iterate_structure
    ball = iterate_structure(generate_binary_structure(3, 1), max(1, round(10.0 / step_mm)))
    for side, name in ((-1, "right_lung"), (1, "left_lung")):
        # opening removes thin flaps left where the heart and mediastinum cuts meet
        solid = binary_opening(lung(side) > 0, structure=ball)
        field = gaussian_filter(solid.astype(np.float32), 1.0)
        v, f = _mc(field, (step_mm,) * 3, origin, level=0.5)
        v, f = _smooth_trimesh(v, f, iterations=25)
        parts.append(Part(name, v / 1000.0, f, morph=True))
    parts.append(_airways())
    return parts


def _airways() -> Part:
    """Trachea and the two main bronchi as simple tubes (no morph targets)."""
    import trimesh
    segs = [((0, 215, 0), (0, 95, 0), 9.0),        # trachea
            ((0, 95, 0), (-48, 55, -6), 7.0),      # right main bronchus (steeper, shorter)
            ((0, 95, 0), (52, 48, -6), 6.0)]       # left main bronchus
    meshes = []
    for a, b, r in segs:
        a, b = np.array(a, float), np.array(b, float)
        cyl = trimesh.creation.cylinder(radius=r, segment=np.stack([a, b]), sections=24)
        meshes.append(cyl)
        meshes.append(trimesh.creation.icosphere(subdivisions=2, radius=r).apply_translation(b))
    m = trimesh.util.concatenate(meshes)
    return Part("airways", np.asarray(m.vertices) / 1000.0, np.asarray(m.faces), morph=False)


def mask_parts(masks_dir: Path, step: int = 2) -> list[Part]:
    """Lungs from NIfTI masks (e.g. TotalSegmentator). One mesh per side."""
    import nibabel as nib
    groups = {
        "right_lung": ["lung_upper_lobe_right", "lung_middle_lobe_right", "lung_lower_lobe_right"],
        "left_lung": ["lung_upper_lobe_left", "lung_lower_lobe_left"],
    }
    parts = []
    for name, files in groups.items():
        vol, aff = None, None
        for stem in files:
            p = masks_dir / f"{stem}.nii.gz"
            if not p.exists():
                raise FileNotFoundError(f"missing mask {p}")
            img = nib.as_closest_canonical(nib.load(str(p)))   # RAS+
            data = np.asarray(img.dataobj) > 0
            vol = data if vol is None else (vol | data)
            aff = img.affine
        vol = vol[::step, ::step, ::step].astype(np.float32)
        vol = np.pad(vol, 1)
        from scipy.ndimage import gaussian_filter
        vol = gaussian_filter(vol, 1.0)
        from skimage.measure import marching_cubes
        v, f, _, _ = marching_cubes(vol, level=0.5)
        v = (v - 1) * step
        ras = (aff[:3, :3] @ v.T).T + aff[:3, 3]           # mm, RAS+
        out = np.stack([-ras[:, 0], ras[:, 2], ras[:, 1]], axis=1)
        v2, f2 = _smooth_trimesh(out, f, iterations=10)
        parts.append(Part(name, v2 / 1000.0, f2))
    _center(parts)
    return parts


def obj_parts(paths: list[Path], scale_to_m: float = 0.001) -> list[Part]:
    """Lungs from OBJ files (one per lung). Assumes mm units and Y-up; check visually."""
    import trimesh
    parts = []
    for i, p in enumerate(paths):
        m = trimesh.load(str(p), force="mesh")
        parts.append(Part(p.stem or f"lung_{i}", np.asarray(m.vertices) * scale_to_m,
                          np.asarray(m.faces)))
    _center(parts)
    return parts


def _center(parts: list[Part]) -> None:
    allv = np.concatenate([p.vertices for p in parts if p.morph])
    c = (allv.min(0) + allv.max(0)) / 2
    for p in parts:
        p.vertices = p.vertices - c


# ----------------------------------------------------------------------------- morphs
def vertex_normals(v: np.ndarray, f: np.ndarray) -> np.ndarray:
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n = np.zeros_like(v)
    for k in range(3):
        np.add.at(n, f[:, k], fn)
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    return n / np.where(ln == 0, 1, ln)


def stage_shape(v: np.ndarray, n: np.ndarray, level: float, rng_centres: np.ndarray) -> np.ndarray:
    """Absolute vertex positions for an illustrative stage level in [0, 3]."""
    if level == 0:
        return v.copy()
    lo, hi = v.min(0), v.max(0)
    size = hi - lo
    h = (v[:, 1] - lo[1]) / size[1]            # 0 at the base, 1 at the apex
    out = v.copy()
    k = level / 3.0
    # 1) over-inflation: grow front-back and downwards (barrel shape)
    centre = (lo + hi) / 2
    out[:, 2] = centre[2] + (v[:, 2] - centre[2]) * (1 + 0.10 * k)
    out[:, 0] = centre[0] + (v[:, 0] - centre[0]) * (1 + 0.04 * k)
    # 2) flatter, lower diaphragm: the lower 35 % moves down, most at the dome
    base_w = np.clip((0.35 - h) / 0.35, 0, 1) ** 1.5
    out[:, 1] -= base_w * 0.10 * size[1] * k
    # pull the base towards one flat level (flattening of the dome)
    flat_y = lo[1] - 0.10 * size[1] * k
    out[:, 1] = out[:, 1] + (flat_y - out[:, 1]) * base_w * 0.45 * k
    # 3) bulges, mostly upper zone
    upper_w = np.clip((h - 0.35) / 0.65, 0, 1)
    bump = np.zeros(len(v))
    rad = 0.075 * size.max()
    for c in rng_centres:
        d2 = np.sum((v - c) ** 2, axis=1)
        bump += np.exp(-d2 / (2 * rad ** 2))
    bump = np.clip(bump, 0, 1.5)
    out += n * (bump * upper_w * 0.022 * size.max() * k)[:, None]
    return out


def add_morphs(p: Part) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """Return incremental position and normal deltas for the 3 targets."""
    rng = np.random.default_rng(SEED + len(p.vertices))
    n0 = vertex_normals(p.vertices, p.faces)
    lo, hi = p.vertices.min(0), p.vertices.max(0)
    upper = p.vertices[(p.vertices[:, 1] - lo[1]) / (hi - lo)[1] > 0.45]
    centres = upper[rng.choice(len(upper), size=min(14, len(upper)), replace=False)]
    shapes = [p.vertices] + [stage_shape(p.vertices, n0, lv, centres) for lv in (1, 2, 3)]
    normals = [n0] + [vertex_normals(s, p.faces) for s in shapes[1:]]
    dpos = [(shapes[i + 1] - shapes[i]) for i in range(3)]
    dnor = [(normals[i + 1] - normals[i]) for i in range(3)]
    return dpos, dnor


# ----------------------------------------------------------------------------- GLB writer
def write_glb(parts: list[Part], out: Path, extras: dict) -> dict:
    """Minimal glTF 2.0 binary writer: one node + mesh per part, morph targets with
    extras.targetNames (read by three.js GLTFLoader for morphTargetDictionary)."""
    blob = bytearray()
    views, accessors, meshes, nodes = [], [], [], []

    def add(arr: np.ndarray, target: int | None, ctype: int, typ: str, minmax: bool = False) -> int:
        while len(blob) % 4:
            blob.append(0)
        data = arr.tobytes()
        view = {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)}
        if target is not None:
            view["target"] = target
        blob.extend(data)
        views.append(view)
        acc = {"bufferView": len(views) - 1, "componentType": ctype, "count": int(arr.shape[0]),
               "type": typ}
        if minmax:
            acc["min"] = arr.min(0).astype(float).tolist()
            acc["max"] = arr.max(0).astype(float).tolist()
        accessors.append(acc)
        return len(accessors) - 1

    stats = {}
    for i, p in enumerate(parts):
        v = p.vertices.astype(np.float32)
        f = p.faces.astype(np.uint32).reshape(-1)
        n = vertex_normals(p.vertices, p.faces).astype(np.float32)
        prim = {"attributes": {"POSITION": add(v, 34962, 5126, "VEC3", True),
                               "NORMAL": add(n, 34962, 5126, "VEC3")},
                "indices": add(f, 34963, 5125, "SCALAR"), "mode": 4, "material": 0 if p.morph else 1}
        mesh = {"name": p.name, "primitives": [prim]}
        if p.morph:
            dpos, dnor = add_morphs(p)
            prim["targets"] = [{"POSITION": add(dp.astype(np.float32), 34962, 5126, "VEC3", True),
                                "NORMAL": add(dn.astype(np.float32), 34962, 5126, "VEC3")}
                               for dp, dn in zip(dpos, dnor)]
            mesh["weights"] = [0.0, 0.0, 0.0]
            mesh["extras"] = {"targetNames": list(MORPH_NAMES)}
        meshes.append(mesh)
        nodes.append({"name": p.name, "mesh": i})
        stats[p.name] = {"vertices": int(len(v)), "triangles": int(len(p.faces)),
                         "morph_targets": len(MORPH_NAMES) if p.morph else 0}
    gltf = {
        "asset": {"version": "2.0", "generator": "lung-quit-coach tools/lung3d/build_glb.py",
                  "extras": extras},
        "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": nodes, "meshes": meshes,
        "materials": [
            {"name": "lung", "pbrMetallicRoughness": {"baseColorFactor": [0.93, 0.62, 0.62, 1.0],
                                                     "metallicFactor": 0.0, "roughnessFactor": 0.65}},
            {"name": "airway", "pbrMetallicRoughness": {"baseColorFactor": [0.92, 0.9, 0.86, 1.0],
                                                       "metallicFactor": 0.0, "roughnessFactor": 0.5}},
        ],
        "accessors": accessors, "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    while len(blob) % 4:
        blob.append(0)
    total = 12 + 8 + len(js) + 8 + len(blob)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, total))
        fh.write(struct.pack("<I4s", len(js), b"JSON"))
        fh.write(js)
        fh.write(struct.pack("<I4s", len(blob), b"BIN\x00"))
        fh.write(bytes(blob))
    return {"file": str(out), "bytes": total, "parts": stats}


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=("procedural", "masks", "obj"), default="procedural")
    ap.add_argument("--masks-dir", type=Path)
    ap.add_argument("--obj", type=Path, nargs="*")
    ap.add_argument("--step-mm", type=float, default=4.0, help="procedural grid step")
    ap.add_argument("--credit", default="", help="attribution text stored in the GLB")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.source == "procedural":
        parts = procedural_parts(a.step_mm)
        credit = a.credit or "Procedural lung shape made in code (lung-quit-coach). Artistic, not anatomical data."
    elif a.source == "masks":
        if not a.masks_dir:
            ap.error("--masks-dir is required for --source masks")
        parts = mask_parts(a.masks_dir)
        credit = a.credit or "Lung shape from a public CT segmentation; add the dataset credit with --credit."
    else:
        if not a.obj:
            ap.error("--obj is required for --source obj")
        parts = obj_parts(a.obj)
        credit = a.credit or ("BodyParts3D, (c) The Database Center for Life Science licensed under "
                              "CC Attribution 4.0 International. Modified: illustrative shape keys added.")
    info = write_glb(parts, a.out, {"credit": credit, "label": "ILLUSTRATION - NOT A PREDICTION",
                                    "morph_targets": list(MORPH_NAMES), "source": a.source})
    print(json.dumps(info, indent=2))
    return info


if __name__ == "__main__":
    main()
