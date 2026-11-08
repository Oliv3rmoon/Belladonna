/* SPDX-License-Identifier: MIT
 * Production NIR tag validation tests, linked with Mesa's native NIR library.
 * test_vertex_tags.py prepends production helper definitions to this source.
 */
static nir_shader *
shader(mesa_shader_stage stage)
{
   nir_builder b = nir_builder_init_simple_shader(stage, NULL, "vertex tag boundary test");
   return b.shader;
}

static nir_variable *
varying(nir_shader *s, nir_variable_mode mode, const struct glsl_type *type, unsigned location, bool per_vertex)
{
   nir_variable *v = nir_variable_create(s, mode, type, "application_varying");
   v->data.location = VARYING_SLOT_VAR0 + location;
   v->data.per_vertex = per_vertex;
   return v;
}

int main(void)
{
   glsl_type_singleton_init_or_ref();
   mesa_shader_stage tag_stage;
   nir_shader *fs = shader(MESA_SHADER_FRAGMENT);
   varying(fs, nir_var_shader_in, glsl_vec4_type(), 30, false);
   assert(!radv_nir_fs_needs_vertex_tags(fs));
   assert(!radv_graphics_needs_vertex_tags(fs, MESA_SHADER_VERTEX, true, &tag_stage));
   assert(tag_stage == MESA_SHADER_NONE);
   /* An ordinary shader must not be passed to interface validation. */
   assert(radv_graphics_validate_vertex_tags(NULL, NULL) == VK_SUCCESS);
   assert(radv_graphics_validate_vertex_tags(fs, NULL) == VK_ERROR_UNKNOWN);
   ralloc_free(fs);

   fs = shader(MESA_SHADER_FRAGMENT);
   varying(fs, nir_var_shader_in, glsl_array_type(glsl_vec4_type(), 3, 0), 31, true);
   assert(radv_nir_fs_needs_vertex_tags(fs));
   assert(radv_graphics_needs_vertex_tags(fs, MESA_SHADER_NONE, true, &tag_stage));
   assert(tag_stage == MESA_SHADER_NONE);
   assert(radv_graphics_needs_vertex_tags(fs, MESA_SHADER_TESS_EVAL, true, &tag_stage));
   assert(tag_stage == MESA_SHADER_TESS_EVAL);
   assert(!radv_graphics_needs_vertex_tags(fs, MESA_SHADER_NONE, false, &tag_stage));
   assert(radv_graphics_validate_vertex_tags(fs, NULL) == VK_ERROR_UNKNOWN);
   ralloc_free(fs);

   /* The outer per-vertex array is not three varying locations. */
   fs = shader(MESA_SHADER_FRAGMENT);
   varying(fs, nir_var_shader_in, glsl_array_type(glsl_vec4_type(), 3, 0), 29, true);
   assert(radv_nir_fs_needs_vertex_tags(fs));
   assert(radv_graphics_validate_vertex_tags(fs, NULL) == VK_SUCCESS);
   ralloc_free(fs);

   /* An actual array inside that vertex dimension still consumes locations. */
   fs = shader(MESA_SHADER_FRAGMENT);
   const struct glsl_type *array = glsl_array_type(glsl_vec4_type(), 2, 0);
   varying(fs, nir_var_shader_in, glsl_array_type(array, 3, 0), 29, true);
   assert(radv_nir_vertex_tags_overlap(fs, nir_var_shader_in) == 30);
   ralloc_free(fs);

   fs = shader(MESA_SHADER_FRAGMENT);
   varying(fs, nir_var_shader_in, glsl_array_type(glsl_vec4_type(), 4, 0), 28, false);
   assert(radv_nir_vertex_tags_overlap(fs, nir_var_shader_in) == 30);
   ralloc_free(fs);

   nir_shader *vs = shader(MESA_SHADER_VERTEX);
   nir_variable *v = varying(vs, nir_var_shader_out, glsl_float_type(), 31, false);
   v->data.location_frac = 3;
   assert(!radv_graphics_needs_vertex_tags(NULL, MESA_SHADER_VERTEX, true, &tag_stage));
   assert(tag_stage == MESA_SHADER_VERTEX);
   assert(radv_graphics_validate_vertex_tags(NULL, vs) == VK_ERROR_UNKNOWN);
   assert(!radv_graphics_needs_vertex_tags(NULL, MESA_SHADER_VERTEX, false, &tag_stage));
   assert(tag_stage == MESA_SHADER_NONE);
   ralloc_free(vs);

   vs = shader(MESA_SHADER_VERTEX);
   varying(vs, nir_var_shader_out, glsl_dvec_type(3), 29, false);
   assert(radv_nir_vertex_tags_overlap(vs, nir_var_shader_out) == 30);
   ralloc_free(vs);

   nir_shader *tes = shader(MESA_SHADER_TESS_EVAL);
   varying(tes, nir_var_shader_out, glsl_matrix_type(GLSL_TYPE_FLOAT, 4, 3), 28, false);
   assert(radv_graphics_validate_vertex_tags(NULL, tes) == VK_ERROR_UNKNOWN);
   ralloc_free(tes);

   /* Inputs of a producer do not consume its output interface. */
   vs = shader(MESA_SHADER_VERTEX);
   varying(vs, nir_var_shader_in, glsl_vec4_type(), 30, false);
   varying(vs, nir_var_shader_out, glsl_vec4_type(), 29, false);
   assert(radv_graphics_validate_vertex_tags(NULL, vs) == VK_SUCCESS);
   ralloc_free(vs);

   fs = shader(MESA_SHADER_FRAGMENT);
   for (unsigned i = 0; i < 32; i++)
      varying(fs, nir_var_shader_in, glsl_vec4_type(), i, false);
   assert(!radv_nir_fs_needs_vertex_tags(fs));
   ralloc_free(fs);

   fs = shader(MESA_SHADER_FRAGMENT);
   nir_builder b = nir_builder_at(nir_after_impl(nir_shader_get_entrypoint(fs)));
   nir_load_barycentric_coord_pixel(&b, 32, .interp_mode = INTERP_MODE_SMOOTH);
   assert(radv_nir_fs_needs_vertex_tags(fs));
   assert(radv_graphics_validate_vertex_tags(fs, NULL) == VK_SUCCESS);
   ralloc_free(fs);
   /* A required producer must have an exportable final position. */
   vs = shader(MESA_SHADER_VERTEX);
   assert(!radv_nir_export_vertex_tags(vs, false));
   nir_variable *position = nir_variable_create(vs, nir_var_shader_out, glsl_vec4_type(), "gl_Position");
   position->data.location = VARYING_SLOT_POS;
   assert(!radv_nir_export_vertex_tags(vs, false));
   b = nir_builder_at(nir_after_impl(nir_shader_get_entrypoint(vs)));
   nir_store_var(&b, position, nir_imm_vec4(&b, 1, 2, 3, 1), 0xf);
   assert(radv_nir_export_vertex_tags(vs, false));
   assert(find_variable(vs, nir_var_shader_out, PS5_TAG_FLAT_LOCATION));
   assert(find_variable(vs, nir_var_shader_out, PS5_TAG_VERTEX_LOCATION));
   ralloc_free(vs);

   glsl_type_singleton_decref();
   puts("PASS: real NIR tag overlap checks, component/array/matrix/64-bit spans, independent stages, ordinary interfaces");
   return 0;
}
