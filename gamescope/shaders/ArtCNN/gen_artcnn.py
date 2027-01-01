#!/usr/bin/env python3
"""Generate Vulkan GLSL compute shaders from Artoriuz/ArtCNN mpv GLSL shaders.

Upstream sources (MIT, Artoriuz/ArtCNN):
  - ArtCNN_C4F16.glsl     -> C4F16/cs_artcnn_c4f16_{in,conv1..conv5,out}{,_fp16}.comp
  - ArtCNN_C4F16_DS.glsl  -> C4F16_DS/cs_artcnn_c4f16_ds_{in,conv1..conv5,out}{,_fp16}.comp
  - ArtCNN_C4F32_DS.glsl  -> C4F32_DS/cs_artcnn_c4f32_ds_{in,conv1..conv5,out}{,_fp16}.comp

Architecture (7 passes, RGBA16F intermediates, hasFeat=true, skipPass=5):
  - in:           3x3 conv on BT.601 luma from s_samplers[0].rgb -> dst0..dst{N-1} (rgba16f, cunnyFeat)
  - conv1..conv4: 3x3 conv on s_samplers[0..N-1] with ReLU -> dst0..dst{N-1} (rgba16f)
  - conv5:        3x3 conv on s_samplers[0..N-1] + skip s_samplers[N+k] (no ReLU) -> dst0..dst{N-1}
  - out:          3x3 conv on s_samplers[0..N-1] -> 2x2 luma (res[dy*2+dx]) + bilinear chroma

Usage: gen_artcnn.py --model c4f16|c4f16_ds|c4f32_ds [--out DIR] [--fp16] <path/to/ArtCNN.glsl>
"""

import argparse
import os
import re

TARGET_BINDINGS = (1, 2, 7, 8, 9, 10, 11, 12)

HEADER = """// Generated from %s (MIT, Artoriuz/ArtCNN).
// Do not edit by hand — regenerate with gen_artcnn.py.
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

RE_BIAS = re.compile(r"V4\s+result(\d+)\s*=\s*V4\(([^)]+)\);")
RE_VEC_TERM = re.compile(r"result(\d+)\s*\+=\s*V4\(([^)]+)\)\s*\*\s*inp_(\d+)_(\d+)_(\d+);")
RE_MAT_TERM = re.compile(r"result(\d+)\s*\+=\s*M4\(([^)]+)\)\s*\*\s*inp_(\d+)_(\d+)_(\d+);")


def split_passes(text):
    parts = re.split(r"(?m)(?=^//!DESC\s+)", text)
    passes = []
    for part in parts:
        m = re.match(r"//!DESC\s+(.+)", part)
        if m:
            passes.append((m.group(1).strip(), part))
    return passes


def parse_pass(desc, block):
    biases = {}
    for m in RE_BIAS.finditer(block):
        biases[int(m.group(1))] = [x.strip() for x in m.group(2).split(",")]
    vec_terms = []
    for m in RE_VEC_TERM.finditer(block):
        g = int(m.group(1))
        vals = [x.strip() for x in m.group(2).split(",")]
        src, col, row = int(m.group(3)), int(m.group(4)), int(m.group(5))
        vec_terms.append((g, src, col - 1, row - 1, vals))
    mat_terms = []
    for m in RE_MAT_TERM.finditer(block):
        g = int(m.group(1))
        vals = [x.strip() for x in m.group(2).split(",")]
        src, col, row = int(m.group(3)), int(m.group(4)), int(m.group(5))
        mat_terms.append((g, src, col - 1, row - 1, vals))
    has_relu = "max(result0, V4(0.0))" in block
    return {"desc": desc, "biases": biases, "vec_terms": vec_terms, "mat_terms": mat_terms, "relu": has_relu}


def target_decls(slots, fmt="rgba16f"):
    return [
        f"layout(binding = {TARGET_BINDINGS[k]}, {fmt}) writeonly uniform image2D dst{k};\n"
        for k in range(slots)
    ]


def emit_in(p, slots, header, fp16=False):
    ft4 = "f16vec4" if fp16 else "vec4"
    ft = "float16_t" if fp16 else "float"
    if sorted(p["biases"]) != list(range(slots)):
        raise SystemExit(f"expected {slots} bias groups in {p['desc']}, got {sorted(p['biases'])}")
    lines = [header, PREAMBLE_FP16 if fp16 else PREAMBLE]
    lines.extend(target_decls(slots))
    lines.append(f"""
layout(binding = 3) uniform sampler2D s_samplers[16];

{ft} fetchLuma(ivec2 c, ivec2 o, ivec2 maxC) {{
    ivec2 p = clamp(c + o, ivec2(0), maxC);
    return {ft}(dot(vec3(0.299, 0.587, 0.114), texelFetch(s_samplers[0], p, 0).rgb));
}}

void main() {{
    ivec2 c = ivec2(gl_GlobalInvocationID.xy);
    if (c.x >= int(u_inputSize.x) || c.y >= int(u_inputSize.y)) return;
    ivec2 maxC = ivec2(u_inputSize) - 1;
""")
    for k in range(slots):
        lines.append(f"    {ft4} r{k} = {ft4}({', '.join(p['biases'][k])});\n")

    by_off = {}
    order = []
    for g, src, dx, dy, vals in p["vec_terms"]:
        if src != 0:
            raise SystemExit(f"unexpected src index {src} in Conv2D")
        key = (dx, dy)
        if key not in by_off:
            by_off[key] = []
            order.append(key)
        by_off[key].append((g, vals))

    lines.append(f"    {ft} s;\n")
    for dx, dy in order:
        lines.append(f"    s = fetchLuma(c, ivec2({dx}, {dy}), maxC);\n")
        for g, vals in by_off[(dx, dy)]:
            lines.append(f"    r{g} += {ft4}({', '.join(vals)}) * s;\n")

    for k in range(slots):
        val = f"vec4(r{k})" if fp16 else f"r{k}"
        lines.append(f"    imageStore(dst{k}, c, {val});\n")
    lines.append("}\n")
    return "".join(lines)


def emit_conv(p, slots, header, skip_add=False, fp16=False):
    ft4 = "f16vec4" if fp16 else "vec4"
    mt4 = "f16mat4" if fp16 else "mat4"
    zero = "float16_t(0.0)" if fp16 else "0.0"
    if sorted(p["biases"]) != list(range(slots)):
        raise SystemExit(f"expected {slots} bias groups in {p['desc']}, got {sorted(p['biases'])}")
    lines = [header, PREAMBLE_FP16 if fp16 else PREAMBLE]
    lines.extend(target_decls(slots))
    lines.append(f"""
layout(binding = 3) uniform sampler2D s_samplers[16];

{ft4} fetchTex(int i, ivec2 c, ivec2 o, ivec2 maxC) {{
    ivec2 p = clamp(c + o, ivec2(0), maxC);
    return {ft4}(texelFetch(s_samplers[i], p, 0));
}}

void main() {{
    ivec2 c = ivec2(gl_GlobalInvocationID.xy);
    if (c.x >= int(u_inputSize.x) || c.y >= int(u_inputSize.y)) return;
    ivec2 maxC = ivec2(u_inputSize) - 1;
""")
    for k in range(slots):
        lines.append(f"    {ft4} r{k} = {ft4}({', '.join(p['biases'][k])});\n")

    by_key = {}
    order = []
    for g, src, dx, dy, vals in p["mat_terms"]:
        key = (src, dx, dy)
        if key not in by_key:
            by_key[key] = []
            order.append(key)
        by_key[key].append((g, vals))

    lines.append(f"    {ft4} s;\n")
    for src, dx, dy in order:
        lines.append(f"    s = fetchTex({src}, c, ivec2({dx}, {dy}), maxC);\n")
        for g, vals in by_key[(src, dx, dy)]:
            lines.append(f"    r{g} += {mt4}({', '.join(vals)}) * s;\n")

    for k in range(slots):
        if skip_add:
            lines.append(f"    r{k} += fetchTex({slots + k}, c, ivec2(0, 0), maxC);\n")
        elif p["relu"]:
            lines.append(f"    r{k} = max(r{k}, {ft4}({zero}));\n")
        val = f"vec4(r{k})" if fp16 else f"r{k}"
        lines.append(f"    imageStore(dst{k}, c, {val});\n")
    lines.append("}\n")
    return "".join(lines)


def emit_out(p, slots, header, fp16=False):
    ft4 = "f16vec4" if fp16 else "vec4"
    mt4 = "f16mat4" if fp16 else "mat4"
    if sorted(p["biases"]) != [0]:
        raise SystemExit(f"expected single bias group 0 in {p['desc']}, got {sorted(p['biases'])}")
    lines = [header, PREAMBLE_FP16 if fp16 else PREAMBLE]
    lines.append("layout(binding = 1, rgba8) writeonly uniform image2D dst;\n")
    lines.append(f"""
layout(binding = 3) uniform sampler2D s_samplers[16];

{ft4} fetchTex(int i, ivec2 c, ivec2 o, ivec2 maxC) {{
    ivec2 p = clamp(c + o, ivec2(0), maxC);
    return {ft4}(texelFetch(s_samplers[i], p, 0));
}}

void main() {{
    ivec2 c = ivec2(gl_GlobalInvocationID.xy);
    if (c.x >= int(u_inputSize.x) || c.y >= int(u_inputSize.y)) return;
    ivec2 maxC = ivec2(u_inputSize) - 1;
""")
    lines.append(f"    {ft4} r = {ft4}({', '.join(p['biases'][0])});\n")

    by_key = {}
    order = []
    for g, src, dx, dy, vals in p["mat_terms"]:
        if g != 0:
            raise SystemExit(f"unexpected group {g} in Conv2D-6")
        key = (src, dx, dy)
        if key not in by_key:
            by_key[key] = []
            order.append(key)
        by_key[key].append(vals)

    lines.append(f"    {ft4} s;\n")
    for src, dx, dy in order:
        lines.append(f"    s = fetchTex({src}, c, ivec2({dx}, {dy}), maxC);\n")
        for vals in by_key[(src, dx, dy)]:
            lines.append(f"    r += {mt4}({', '.join(vals)}) * s;\n")

    res_expr = "vec4(r)" if fp16 else "r"
    # Note: ArtCNN Depth-To-Space indexes res[dy * 2 + dx] (row-major).
    lines.append(f"""    vec4 res = {res_expr};
    for (int dy = 0; dy < 2; dy++) {{
        for (int dx = 0; dx < 2; dx++) {{
            ivec2 oc = c * 2 + ivec2(dx, dy);
            vec2 uv = (vec2(oc) + vec2(0.5)) / vec2(u_outputSize);
            vec3 orig = texture(s_samplers[{slots}], uv).rgb;
            float origY = dot(vec3(0.299, 0.587, 0.114), orig);
            float newY = res[dy * 2 + dx];
            vec3 v = orig + vec3(newY - origY);
            imageStore(dst, oc, vec4(clamp(v, 0.0, 1.0), 1.0));
        }}
    }}
}}
""")
    return "".join(lines)


def write_file(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {path}")


MODEL_META = {
    "c4f16": (4, "C4F16"),
    "c4f16_ds": (4, "C4F16_DS"),
    "c4f32_ds": (8, "C4F32_DS"),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, choices=tuple(MODEL_META))
    ap.add_argument("--out", default=None)
    ap.add_argument("--fp16", action="store_true")
    ap.add_argument("source")
    args = ap.parse_args()

    slots, subdir = MODEL_META[args.model]
    here = os.path.dirname(os.path.abspath(__file__))
    outdir = args.out or os.path.join(here, subdir)
    os.makedirs(outdir, exist_ok=True)

    text = open(args.source, encoding="utf-8").read()
    raw_passes = split_passes(text)
    if len(raw_passes) != 8:
        raise SystemExit(f"expected 8 passes (Conv2D..Conv2D-6 + Depth-To-Space), got {len(raw_passes)}")
    parsed = [parse_pass(desc, blk) for desc, blk in raw_passes]
    print(
        f"ArtCNN {args.model}: {slots} targets, muls="
        f"{[len(p['vec_terms']) + len(p['mat_terms']) for p in parsed[:7]]}"
    )

    header = HEADER % os.path.basename(args.source)
    prefix = f"cs_artcnn_{args.model}_"
    variants = (False, True) if not args.fp16 else (True,)
    for fp16 in variants:
        sfx = "_fp16" if fp16 else ""
        write_file(os.path.join(outdir, f"{prefix}in{sfx}.comp"), emit_in(parsed[0], slots, header, fp16))
        for i in range(1, 5):
            write_file(os.path.join(outdir, f"{prefix}conv{i}{sfx}.comp"), emit_conv(parsed[i], slots, header, fp16=fp16))
        write_file(os.path.join(outdir, f"{prefix}conv5{sfx}.comp"), emit_conv(parsed[5], slots, header, skip_add=True, fp16=fp16))
        write_file(os.path.join(outdir, f"{prefix}out{sfx}.comp"), emit_out(parsed[6], slots, header, fp16))


if __name__ == "__main__":
    main()
