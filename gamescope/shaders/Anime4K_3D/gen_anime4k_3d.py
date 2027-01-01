#!/usr/bin/env python3
"""Generate Vulkan GLSL compute shaders from Magpie Anime4K_3D HLSL models.

Upstream sources (MIT, bloc97/Anime4K via Blinue/Magpie):
  - Anime4K_3D_Upscale_US.hlsl     -> US/cs_a4k3d_us_{in,conv1,out}{,_fp16}.comp
  - Anime4K_3D_AA_Upscale_US.hlsl  -> AA_US/cs_a4k3d_aa_us_{in,conv1,out}{,_fp16}.comp

Each model has 3 passes with 1 RGBA16F intermediate target (signed outputs):
  - in:    3x3 conv on s_samplers[0].rgb -> dst0 (rgba16f, no activation)
  - conv1: 3x3 conv on s_samplers[0] with CReLU (max(s,0), max(-s,0)) -> dst0 (rgba16f)
  - out:   3x3 conv on s_samplers[0] with ReLU (max(s,0)) -> 2x2 residual + bilinear INPUT

Usage: gen_anime4k_3d.py --model us|aa_us [--out DIR] [--fp16] <path/to/shader.hlsl>
"""

import argparse
import os
import re

HEADER = """// Generated from %s (bloc97/Anime4K via Blinue/Magpie).
// MIT upstream; do not edit by hand — regenerate with gen_anime4k_3d.py.
"""

PREAMBLE = """#version 450
#extension GL_EXT_scalar_block_layout : require

layout(local_size_x = 8, local_size_y = 8, local_size_z = 1) in;

layout(binding = 0, scalar) uniform layers_t {
    uvec2 u_inputSize;
    uvec2 u_outputSize;
};
"""

PREAMBLE_FP16 = """#version 460
#extension GL_EXT_shader_explicit_arithmetic_types_float16 : require
#extension GL_EXT_scalar_block_layout : require

layout(local_size_x = 8, local_size_y = 8, local_size_z = 1) in;

layout(binding = 0, scalar) uniform layers_t {
    uvec2 u_inputSize;
    uvec2 u_outputSize;
};
"""

RE_BIAS = re.compile(r"MF4\s+result\s*=\s*\{\s*([^}]+)\s*\};")
RE_MUL = re.compile(
    r"result\s*=\s*MulAdd\(\s*(.+?)\s*,\s*MF(3|4)x4\(([^)]+)\)\s*,\s*result\s*\);"
)

# Pass3 letter grid in Anime4K_3D_*.hlsl:
#   [ a, d, g ]   where a=(-1,-1), b=(-1,0), c=(-1,1),
#   [ b, e, h ]         d=( 0,-1), e=( 0,0), f=( 0,1),
#   [ c, f, i ]         g=( 1,-1), h=( 1,0), i=( 1,1).
PASS3_OFFSETS = {
    "a": (-1, -1), "b": (-1, 0), "c": (-1, 1),
    "d": (0, -1), "e": (0, 0), "f": (0, 1),
    "g": (1, -1), "h": (1, 0), "i": (1, 1),
}


def parse_src_offset(expr):
    """Return (dx, dy, kind) for Pass1/Pass2/Pass3 input expression."""
    expr = expr.strip()
    kind = "pos"
    m = re.fullmatch(r"max\(\s*(-?)(.+?)\s*,\s*0(?:\.0+)?\s*\)", expr)
    if m:
        kind = "neg_relu" if m.group(1) == "-" else "pos_relu"
        expr = m.group(2).strip()
    if expr in PASS3_OFFSETS:
        dx, dy = PASS3_OFFSETS[expr]
        return dx, dy, kind
    m = re.fullmatch(
        r"src\[i(?:\s*([+-])\s*(\d+))?\]\[j(?:\s*([+-])\s*(\d+))?\]", expr
    )
    if m:
        dx = 0 if not m.group(2) else (int(m.group(2)) if m.group(1) == "+" else -int(m.group(2)))
        dy = 0 if not m.group(4) else (int(m.group(4)) if m.group(3) == "+" else -int(m.group(4)))
        return dx, dy, kind
    raise SystemExit(f"unrecognized input expression: {expr!r}")


def split_passes(text):
    parts = re.split(r"(?m)^//!PASS\s+\d+.*$", text)
    if len(parts) != 4:
        raise SystemExit(f"expected 3 //!PASS blocks, got {len(parts) - 1}")
    return parts[1], parts[2], parts[3]


def parse_pass(block):
    mb = RE_BIAS.search(block)
    if not mb:
        raise SystemExit("missing MF4 result bias initializer")
    bias = [x.strip() for x in mb.group(1).split(",")]
    if len(bias) != 4:
        raise SystemExit(f"expected 4 bias values, got {len(bias)}")
    terms = []
    for m in RE_MUL.finditer(block):
        dx, dy, kind = parse_src_offset(m.group(1))
        rows = int(m.group(2))
        vals = [x.strip() for x in m.group(3).split(",")]
        if len(vals) != rows * 4:
            raise SystemExit(f"expected {rows * 4} weights, got {len(vals)}")
        terms.append((dx, dy, kind, rows, vals))
    if not terms:
        raise SystemExit("no MulAdd terms found in pass")
    return bias, terms


def emit_pass(bias, terms, header, mode, fp16=False):
    ft4 = "f16vec4" if fp16 else "vec4"
    ft3 = "f16vec3" if fp16 else "vec3"
    mt34 = "f16mat3x4" if fp16 else "mat3x4"
    mt4 = "f16mat4" if fp16 else "mat4"
    zero = "float16_t(0.0)" if fp16 else "0.0"

    lines = [header, PREAMBLE_FP16 if fp16 else PREAMBLE]
    if mode == "out":
        lines.append("layout(binding = 1, rgba8) writeonly uniform image2D dst;\n")
    else:
        lines.append("layout(binding = 1, rgba16f) writeonly uniform image2D dst0;\n")

    if mode == "in":
        lines.append(f"""
layout(binding = 3) uniform sampler2D s_samplers[16];

{ft3} fetchTex(ivec2 c, ivec2 o, ivec2 maxC) {{
    ivec2 p = clamp(c + o, ivec2(0), maxC);
    return {ft3}(texelFetch(s_samplers[0], p, 0).rgb);
}}
""")
    else:
        lines.append(f"""
layout(binding = 3) uniform sampler2D s_samplers[16];

{ft4} fetchTex(ivec2 c, ivec2 o, ivec2 maxC) {{
    ivec2 p = clamp(c + o, ivec2(0), maxC);
    return {ft4}(texelFetch(s_samplers[0], p, 0));
}}
""")

    lines.append("""void main() {
    ivec2 c = ivec2(gl_GlobalInvocationID.xy);
    if (c.x >= int(u_inputSize.x) || c.y >= int(u_inputSize.y)) return;
    ivec2 maxC = ivec2(u_inputSize) - 1;
""")
    lines.append(f"    {ft4} r = {ft4}({', '.join(bias)});\n")

    # Group terms by offset to avoid redundant texture fetches.
    order = []
    grouped = {}
    for dx, dy, kind, rows, vals in terms:
        key = (dx, dy)
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append((kind, rows, vals))

    s_type = ft3 if mode == "in" else ft4
    lines.append(f"    {s_type} s;\n")
    for dx, dy in order:
        lines.append(f"    s = fetchTex(c, ivec2({dx}, {dy}), maxC);\n")
        for kind, rows, vals in grouped[(dx, dy)]:
            mt = mt34 if rows == 3 else mt4
            if kind == "pos":
                inp = "s"
            elif kind == "pos_relu":
                inp = f"max(s, {ft4}({zero}))"
            elif kind == "neg_relu":
                inp = f"max(-s, {ft4}({zero}))"
            else:
                raise SystemExit(f"bad kind: {kind}")
            lines.append(f"    r += {mt}({', '.join(vals)}) * {inp};\n")

    if mode == "out":
        res_expr = "vec4(r)" if fp16 else "r"
        lines.append(f"""    vec4 res = {res_expr};
    for (int dy = 0; dy < 2; dy++) {{
        for (int dx = 0; dx < 2; dx++) {{
            ivec2 oc = c * 2 + ivec2(dx, dy);
            vec2 uv = (vec2(oc) + vec2(0.5)) / vec2(u_outputSize);
            vec3 orig = texture(s_samplers[1], uv).rgb;
            vec3 v = orig + vec3(res[dy * 2 + dx]);
            imageStore(dst, oc, vec4(clamp(v, 0.0, 1.0), 1.0));
        }}
    }}
}}
""")
    else:
        store_val = "vec4(r)" if fp16 else "r"
        lines.append(f"    imageStore(dst0, c, {store_val});\n}}\n")
    return "".join(lines)


def write_file(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, choices=("us", "aa_us"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--fp16", action="store_true")
    ap.add_argument("source")
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))
    subdir = "US" if args.model == "us" else "AA_US"
    outdir = args.out or os.path.join(here, subdir)
    os.makedirs(outdir, exist_ok=True)

    text = open(args.source, encoding="utf-8").read()
    p1, p2, p3 = split_passes(text)
    b1, t1 = parse_pass(p1)
    b2, t2 = parse_pass(p2)
    b3, t3 = parse_pass(p3)
    print(f"Anime4K_3D {args.model}: pass1={len(t1)} muls, pass2={len(t2)} muls, pass3={len(t3)} muls")
    if len(t1) != 9 or len(t2) != 18 or len(t3) != 9:
        raise SystemExit(f"unexpected mul counts: {(len(t1), len(t2), len(t3))}")

    header = HEADER % os.path.basename(args.source)
    prefix = f"cs_a4k3d_{args.model}_"
    variants = (False, True) if not args.fp16 else (True,)
    for fp16 in variants:
        sfx = "_fp16" if fp16 else ""
        write_file(os.path.join(outdir, f"{prefix}in{sfx}.comp"), emit_pass(b1, t1, header, "in", fp16))
        write_file(os.path.join(outdir, f"{prefix}conv1{sfx}.comp"), emit_pass(b2, t2, header, "conv1", fp16))
        write_file(os.path.join(outdir, f"{prefix}out{sfx}.comp"), emit_pass(b3, t3, header, "out", fp16))


if __name__ == "__main__":
    main()
