#version 450
layout(location=30) out vec4 data30;
layout(location=31) out vec4 data31;
void main() {
  gl_Position = vec4(float((gl_VertexIndex & 1) * 2 - 1), float((gl_VertexIndex & 2) - 1), 0.0, 1.0);
  data30 = vec4(float(gl_VertexIndex), 0.25, 0.5, 1.0);
  data31 = vec4(0.75, float(gl_VertexIndex), 0.5, 1.0);
}
