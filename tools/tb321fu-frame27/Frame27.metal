// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <metal_stdlib>
using namespace metal;

struct VideoVertex {
    float4 position [[position]];
};

vertex VideoVertex tb_video_vertex(uint i [[vertex_id]]) {
    VideoVertex v;
    v.position = float4(i == 1u ? 3.0f : -1.0f, i == 2u ? 3.0f : -1.0f, 0.0f, 1.0f);
    return v;
}

// Pixel centres are at n+0.5. Use integer texels without filtering,
// interpolation of UVs, colour-space conversion, or an extra flip.
fragment float4 tb_video_fragment(VideoVertex in [[stage_in]],
                                  texture2d<float, access::read> frame [[texture(0)]]) {
#if TB_FRAME_YUV_GPU
    // One 320 x 270 RGBA8Unorm upload. Rows 0..179 hold four Y values per
    // texel. Rows 180..269 hold U0 V0 U1 V1 for the same four output columns.
    uint2 p = uint2(in.position.xy);
    uint column = p.x >> 2;
    int4 y4 = int4(frame.read(uint2(column, p.y)) * 255.0f + 0.5f);
    int4 uv4 = int4(frame.read(uint2(column, 180u + (p.y >> 1))) * 255.0f + 0.5f);
    bool upper = (p.x & 2u) != 0u;
    int2 yy = upper ? y4.zw : y4.xy;
    int2 uv = upper ? uv4.zw : uv4.xy;
    int y = (p.x & 1u) ? yy.y : yy.x;
    int c = 298 * (y - 16), d = uv.x - 128, e = uv.y - 128;
    int3 rgb = int3(c + 459*e, c - 55*d - 136*e, c + 541*d);
    // Round and saturate before shifting to avoid right-shifting a negative value.
    rgb = clamp(rgb + 128, int3(0), int3(255 << 8)) >> 8;
    return float4(float3(rgb) * (1.0f / 255.0f), 1.0f);
#else
    return frame.read(uint2(in.position.xy));
#endif
}
