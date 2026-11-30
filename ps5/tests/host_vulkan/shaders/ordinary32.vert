#version 450
layout(location=0) out float data[32];
void main() {
  gl_Position = vec4(float((gl_VertexIndex & 1) * 2 - 1), float((gl_VertexIndex & 2) - 1), 0.0, 1.0);
  data[0] = float(gl_VertexIndex * 1 + 0);
  data[1] = float(gl_VertexIndex * 2 + 1);
  data[2] = float(gl_VertexIndex * 3 + 2);
  data[3] = float(gl_VertexIndex * 4 + 3);
  data[4] = float(gl_VertexIndex * 5 + 4);
  data[5] = float(gl_VertexIndex * 6 + 5);
  data[6] = float(gl_VertexIndex * 7 + 6);
  data[7] = float(gl_VertexIndex * 8 + 7);
  data[8] = float(gl_VertexIndex * 9 + 8);
  data[9] = float(gl_VertexIndex * 10 + 9);
  data[10] = float(gl_VertexIndex * 11 + 10);
  data[11] = float(gl_VertexIndex * 12 + 11);
  data[12] = float(gl_VertexIndex * 13 + 12);
  data[13] = float(gl_VertexIndex * 14 + 13);
  data[14] = float(gl_VertexIndex * 15 + 14);
  data[15] = float(gl_VertexIndex * 16 + 15);
  data[16] = float(gl_VertexIndex * 17 + 16);
  data[17] = float(gl_VertexIndex * 18 + 17);
  data[18] = float(gl_VertexIndex * 19 + 18);
  data[19] = float(gl_VertexIndex * 20 + 19);
  data[20] = float(gl_VertexIndex * 21 + 20);
  data[21] = float(gl_VertexIndex * 22 + 21);
  data[22] = float(gl_VertexIndex * 23 + 22);
  data[23] = float(gl_VertexIndex * 24 + 23);
  data[24] = float(gl_VertexIndex * 25 + 24);
  data[25] = float(gl_VertexIndex * 26 + 25);
  data[26] = float(gl_VertexIndex * 27 + 26);
  data[27] = float(gl_VertexIndex * 28 + 27);
  data[28] = float(gl_VertexIndex * 29 + 28);
  data[29] = float(gl_VertexIndex * 30 + 29);
  data[30] = float(gl_VertexIndex * 31 + 30);
  data[31] = float(gl_VertexIndex * 32 + 31);
}
