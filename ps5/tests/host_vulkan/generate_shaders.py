#!/usr/bin/env python3
"""Generate live Vulkan graphics interfaces; every declared varying is read."""
from pathlib import Path
p = Path(__file__).resolve().parent / 'shaders'
p.mkdir(exist_ok=True)
header = '#version 450\n'
bary = '#extension GL_EXT_fragment_shader_barycentric : require\n'
position = '  gl_Position = vec4(float((gl_VertexIndex & 1) * 2 - 1), float((gl_VertexIndex & 2) - 1), 0.0, 1.0);\n'
full_vs = header + 'layout(location=0) out float data[32];\nvoid main() {\n' + position
for i in range(32):
    full_vs += f'  data[{i}] = float(gl_VertexIndex * {i+1} + {i});\n'
full_vs += '}\n'
for name in ('ordinary32', 'full_barycentric'):
    (p / (name + '.vert')).write_text(full_vs)
    fs = header + (bary if name == 'full_barycentric' else '')
    fs += 'layout(location=0) in float data[32];\nlayout(location=0) out vec4 color;\nvoid main() {\n  float total = 0.0;\n'
    for i in range(32):
        fs += f'  total += data[{i}] * {1.0/(i+1):.9f};\n'
    if name == 'full_barycentric':
        fs += '  color = vec4(vec3(total) * gl_BaryCoordEXT, 1.0);\n'
    else:
        fs += '  color = vec4(total);\n'
    fs += '}\n'
    (p / (name + '.frag')).write_text(fs)
vs = header + 'layout(location=30) out vec4 data30;\nlayout(location=31) out vec4 data31;\nvoid main() {\n' + position
vs += '  data30 = vec4(float(gl_VertexIndex), 0.25, 0.5, 1.0);\n  data31 = vec4(0.75, float(gl_VertexIndex), 0.5, 1.0);\n}\n'
fs = header + bary + 'layout(location=30) pervertexEXT in vec4 data30[];\nlayout(location=31) pervertexEXT in vec4 data31[];\nlayout(location=0) out vec4 color;\nvoid main() {\n'
fs += '  color = data30[0] * gl_BaryCoordEXT.x + data30[1] * gl_BaryCoordEXT.y + data31[2] * gl_BaryCoordEXT.z;\n}\n'
(p / 'relocate3031.vert').write_text(vs)
(p / 'relocate3031.frag').write_text(fs)
print(p)
