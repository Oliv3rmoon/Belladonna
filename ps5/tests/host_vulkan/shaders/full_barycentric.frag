#version 450
#extension GL_EXT_fragment_shader_barycentric : require
layout(location=0) in float data[32];
layout(location=0) out vec4 color;
void main() {
  float total = 0.0;
  total += data[0] * 1.000000000;
  total += data[1] * 0.500000000;
  total += data[2] * 0.333333333;
  total += data[3] * 0.250000000;
  total += data[4] * 0.200000000;
  total += data[5] * 0.166666667;
  total += data[6] * 0.142857143;
  total += data[7] * 0.125000000;
  total += data[8] * 0.111111111;
  total += data[9] * 0.100000000;
  total += data[10] * 0.090909091;
  total += data[11] * 0.083333333;
  total += data[12] * 0.076923077;
  total += data[13] * 0.071428571;
  total += data[14] * 0.066666667;
  total += data[15] * 0.062500000;
  total += data[16] * 0.058823529;
  total += data[17] * 0.055555556;
  total += data[18] * 0.052631579;
  total += data[19] * 0.050000000;
  total += data[20] * 0.047619048;
  total += data[21] * 0.045454545;
  total += data[22] * 0.043478261;
  total += data[23] * 0.041666667;
  total += data[24] * 0.040000000;
  total += data[25] * 0.038461538;
  total += data[26] * 0.037037037;
  total += data[27] * 0.035714286;
  total += data[28] * 0.034482759;
  total += data[29] * 0.033333333;
  total += data[30] * 0.032258065;
  total += data[31] * 0.031250000;
  color = vec4(vec3(total) * gl_BaryCoordEXT, 1.0);
}
