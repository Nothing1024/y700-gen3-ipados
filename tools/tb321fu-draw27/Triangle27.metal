#include <metal_stdlib>
using namespace metal;
struct VertexOut { float4 position [[position]]; };
vertex VertexOut tb_vertex(uint i [[vertex_id]]) {
  VertexOut v;
  v.position = float4(i == 1u ? 3.0f : -1.0f, i == 2u ? 3.0f : -1.0f, 0.0f, 1.0f);
  return v;
}
fragment float4 tb_fragment() { return float4(0.0f, 1.0f, 0.0f, 1.0f); }
