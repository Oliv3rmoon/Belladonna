#version 450
#extension GL_EXT_fragment_shader_barycentric : require
layout(location=30) pervertexEXT in vec4 data30[];
layout(location=31) pervertexEXT in vec4 data31[];
layout(location=0) out vec4 color;
void main() {
  color = data30[0] * gl_BaryCoordEXT.x + data30[1] * gl_BaryCoordEXT.y + data31[2] * gl_BaryCoordEXT.z;
}
