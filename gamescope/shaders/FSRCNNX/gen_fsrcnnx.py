#!/usr/bin/env python3
"""Generate Vulkan GLSL compute shaders from igv's FSRCNNX mpv GLSL shaders.

Upstream sources (igv/FSRCNN-TensorFlow v1.1):
  - FSRCNNX_x2_8-0-4-1.glsl   -> 8-0-4-1/cs_fsrcnnx_8_{in,map1..map4,res,out}{,_fp16}.comp
  - FSRCNNX_x2_16-0-4-1.glsl  -> 16-0-4-1/cs_fsrcnnx_16_{in,map1..map4,res,out}{,_fp16}.comp

Architecture (7 passes, RGBA16F intermediates, hasFeat=true, skipPass=5):
  - in:          5x5 conv on BT.601 luma from s_samplers[0].rgb -> dst0..dst{N-1} (rgba16f)
  - map1..map4:  3x3 conv on s_samplers[0..N-1] + PReLU -> dst0..dst{N-1} (rgba16f)
  - res:         1x1 conv on s_samplers[0..N-1] + skip s_samplers[N+k] + PReLU -> dst0..dst{N-1}
  - out:         3x3 subpixel conv on s_samplers[0..N-1] -> 2x2 luma (res[dx*2+dy]) + bilinear chroma

Usage: gen_fsrcnnx.py --model 8|16 [--out DIR] [--fp16] <path/to/FSRCNNX.glsl>
"""

import argparse
import os
import re

TARGET_BINDINGS = (1, 2, 7, 8, 9, 10, 11, 12)

HEADER = """// Generated from %s (igv/FSRCNN-TensorFlow v1.1).
// Do not edit by hand — regenerate with gen_fsrcnnx.py.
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

RE_BIAS = re.compile(r"vec4\s+res\s*=\s*vec4\(([^)]+)\);")
RE_LUMA_TERM = re.compile(
    r"res\s*\+=\s*vec4\(([^)]+)\)\s*\*\s*float\(LUMA_texOff\((?:vec2\(([^)]+)\)|0)\)\);"
)
RE_MAT_TERM = re.compile(
    r"res\s*\+=\s*mat4(?:x4)?\(([^)]+)\)\s*\*\s*(\w+)_texOff\((?:vec2\(([^)]+)\)|0)\);"
)
RE_PRELU = re.compile(
    r"res\s*=\s*max\(res,\s*vec4\(0\.0\)\)\s*\+\s*vec4\(([^)]+)\)\s*\*\s*min\(res,\s*vec4\(0\.0\)\);"
)


def parse_offset(text):
    if not text:
        return 0, 0
    parts = [p.strip() for p in text.split(",")]
    return int(round(float(parts[0]))), int(round(float(parts[1])))


def parse_blocks(text):
    blocks = {}
    parts = re.split(r"(?m)(?=^//!HOOK\s+)", text)
    for part in parts:
        m_desc = re.search(r"(?m)^//!DESC\s+(.+)$", part)
        if not m_desc:
            continue
        desc = m_desc.group(1).strip()
        binds = re.findall(r"(?m)^//!BIND\s+(\S+)", part)
        mb = RE_BIAS.search(part)
        bias = [x.strip() for x in mb.group(1).split(",")] if mb else None
        mp = RE_PRELU.search(part)
        prelu = [x.strip() for x in mp.group(1).split(",")] if mp else None
        luma_terms = []
        for m in RE_LUMA_TERM.finditer(part):
            vals = [x.strip() for x in m.group(1).split(",")]
            dx, dy = parse_offset(m.group(2))
            luma_terms.append((dx, dy, vals))
        mat_terms = []
        for m in RE_MAT_TERM.finditer(part):
            vals = [x.strip() for x in m.group(1).split(",")]
            src = m.group(2)
            dx, dy = parse_offset(m.group(3))
            mat_terms.append((src, dx, dy, vals))
        blocks[desc] = {
            "desc": desc,
            "binds": binds,
            "bias": bias,
            "prelu": prelu,
            "luma_terms": luma_terms,
            "mat_terms": mat_terms,
        }
    return blocks


def target_decls(slots, fmt="rgba16f"):
    return [
        f"layout(binding = {TARGET_BINDINGS[k]}, {fmt}) writeonly uniform image2D dst{k};\n"
        for k in range(slots)
    ]


def emit_in(blocks, slots, header, fp16=False):
    ft4 = "f16vec4" if fp16 else "vec4"
    ft = "float16_t" if fp16 else "float"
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
        b = blocks[f"feature map {k + 1}"]
        lines.append(f"    {ft4} r{k} = {ft4}({', '.join(b['bias'])});\n")

    # Group by (dx, dy) across all output targets to reuse luma fetch.
    by_off = {}
    order = []
    for k in range(slots):
        b = blocks[f"feature map {k + 1}"]
        for dx, dy, vals in b["luma_terms"]:
            key = (dx, dy)
            if key not in by_off:
                by_off[key] = []
                order.append(key)
            by_off[key].append((k, vals))

    lines.append(f"    {ft} s;\n")
    for dx, dy in order:
        lines.append(f"    s = fetchLuma(c, ivec2({dx}, {dy}), maxC);\n")
        for k, vals in by_off[(dx, dy)]:
            lines.append(f"    r{k} += {ft4}({', '.join(vals)}) * s;\n")
    for k in range(slots):
        val = f"vec4(r{k})" if fp16 else f"r{k}"
        lines.append(f"    imageStore(dst{k}, c, {val});\n")
    lines.append("}\n")
    return "".join(lines)


def emit_conv_pass(blocks, desc_prefix, src_names, slots, header, skip_add=False, fp16=False):
    ft4 = "f16vec4" if fp16 else "vec4"
    mt4 = "f16mat4" if fp16 else "mat4"
    zero = "float16_t(0.0)" if fp16 else "0.0"
    src_map = {name: i for i, name in enumerate(src_names)}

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
        b = blocks[f"{desc_prefix} {k + 1}" if skip_add else f"{desc_prefix}_{k + 1}"]
        lines.append(f"    {ft4} r{k} = {ft4}({', '.join(b['bias'])});\n")

    by_key = {}
    order = []
    for k in range(slots):
        b = blocks[f"{desc_prefix} {k + 1}" if skip_add else f"{desc_prefix}_{k + 1}"]
        for src, dx, dy, vals in b["mat_terms"]:
            if src not in src_map:
                raise SystemExit(f"unexpected source texture {src!r} in {b['desc']!r}")
            key = (src_map[src], dx, dy)
            if key not in by_key:
                by_key[key] = []
                order.append(key)
            by_key[key].append((k, vals))

    lines.append(f"    {ft4} s;\n")
    for idx, dx, dy in order:
        lines.append(f"    s = fetchTex({idx}, c, ivec2({dx}, {dy}), maxC);\n")
        for k, vals in by_key[(idx, dx, dy)]:
            lines.append(f"    r{k} += {mt4}({', '.join(vals)}) * s;\n")

    for k in range(slots):
        b = blocks[f"{desc_prefix} {k + 1}" if skip_add else f"{desc_prefix}_{k + 1}"]
        if skip_add:
            lines.append(f"    r{k} += fetchTex({slots + k}, c, ivec2(0, 0), maxC);\n")
        if b["prelu"]:
            lines.append(
                f"    r{k} = max(r{k}, {ft4}({zero})) + {ft4}({', '.join(b['prelu'])}) * min(r{k}, {ft4}({zero}));\n"
            )
        val = f"vec4(r{k})" if fp16 else f"r{k}"
        lines.append(f"    imageStore(dst{k}, c, {val});\n")
    lines.append("}\n")
    return "".join(lines)


def emit_out(blocks, src_names, slots, header, fp16=False):
    ft4 = "f16vec4" if fp16 else "vec4"
    mt4 = "f16mat4" if fp16 else "mat4"
    src_map = {name: i for i, name in enumerate(src_names)}
    b = blocks["sub-pixel convolution 1"]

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
    lines.append(f"    {ft4} r = {ft4}({', '.join(b['bias'])});\n")
    lines.append(f"    {ft4} s;\n")
    by_key = {}
    order = []
    for src, dx, dy, vals in b["mat_terms"]:
        if src not in src_map:
            raise SystemExit(f"unexpected source texture {src!r} in sub-pixel conv")
        key = (src_map[src], dx, dy)
        if key not in by_key:
            by_key[key] = []
            order.append(key)
        by_key[key].append(vals)
    for idx, dx, dy in order:
        lines.append(f"    s = fetchTex({idx}, c, ivec2({dx}, {dy}), maxC);\n")
        for vals in by_key[(idx, dx, dy)]:
            lines.append(f"    r += {mt4}({', '.join(vals)}) * s;\n")

    res_expr = "vec4(r)" if fp16 else "r"
    # Note: FSRCNNX aggregation pass indexes res[dx * 2 + dy] (column-major).
    lines.append(f"""    vec4 res = {res_expr};
    for (int dy = 0; dy < 2; dy++) {{
        for (int dx = 0; dx < 2; dx++) {{
            ivec2 oc = c * 2 + ivec2(dx, dy);
            vec2 uv = (vec2(oc) + vec2(0.5)) / vec2(u_outputSize);
            vec3 orig = texture(s_samplers[{slots}], uv).rgb;
            float origY = dot(vec3(0.299, 0.587, 0.114), orig);
            float newY = res[dx * 2 + dy];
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, choices=("8", "16"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--fp16", action="store_true")
    ap.add_argument("source")
    args = ap.parse_args()

    slots = 2 if args.model == "8" else 4
    here = os.path.dirname(os.path.abspath(__file__))
    subdir = "8-0-4-1" if args.model == "8" else "16-0-4-1"
    outdir = args.out or os.path.join(here, subdir)
    os.makedirs(outdir, exist_ok=True)

    text = open(args.source, encoding="utf-8").read()
    blocks = parse_blocks(text)
    print(f"FSRCNNX {args.model}: {len(blocks)} upstream hook blocks, {slots} targets")

    feat = [f"FEATURE{i + 1}" for i in range(slots)]
    m2 = [f"MODEL2{i + 1}" for i in range(slots)]
    m1 = [f"MODEL{i + 1}" for i in range(slots)]
    res = [f"RES{i + 1}" for i in range(slots)]

    header = HEADER % os.path.basename(args.source)
    prefix = f"cs_fsrcnnx_{args.model}_"
    variants = (False, True) if not args.fp16 else (True,)
    for fp16 in variants:
        sfx = "_fp16" if fp16 else ""
        write_file(os.path.join(outdir, f"{prefix}in{sfx}.comp"), emit_in(blocks, slots, header, fp16))
        write_file(os.path.join(outdir, f"{prefix}map1{sfx}.comp"), emit_conv_pass(blocks, "mapping 1", feat, slots, header, fp16=fp16))
        write_file(os.path.join(outdir, f"{prefix}map2{sfx}.comp"), emit_conv_pass(blocks, "mapping 2", m2, slots, header, fp16=fp16))
        write_file(os.path.join(outdir, f"{prefix}map3{sfx}.comp"), emit_conv_pass(blocks, "mapping 3", m1, slots, header, fp16=fp16))
        write_file(os.path.join(outdir, f"{prefix}map4{sfx}.comp"), emit_conv_pass(blocks, "mapping 4", m2, slots, header, fp16=fp16))
        write_file(os.path.join(outdir, f"{prefix}res{sfx}.comp"), emit_conv_pass(blocks, "sub-band residuals", m1, slots, header, skip_add=True, fp16=fp16))
        write_file(os.path.join(outdir, f"{prefix}out{sfx}.comp"), emit_out(blocks, res, slots, header, fp16))


if __name__ == "__main__":
    main()
