/* SPDX-License-Identifier: MIT
 * Production NIR tag validation tests, linked with Mesa's native NIR library.
 * test_vertex_tags.py prepends production helper definitions to this source.
 */
static nir_shader *
shader(mesa_shader_stage stage)
{
   /* IO options used by GFX10.1 RADV (ac_nir_set_options plus RADV additions).
    * Only IO/linking is tested; this does not model backend machine compilation. */
   static const nir_shader_compiler_options options = {
      .io_options = nir_io_has_flexible_input_interpolation_except_flat | nir_io_16bit_input_output_support |
                    nir_io_prefer_scalar_fs_inputs | nir_io_mix_convergent_flat_with_interpolated |
                    nir_io_vectorizer_ignores_types | nir_io_compaction_rotates_color_channels |
                    nir_io_assign_color_input_bases_after_all_other_inputs | nir_io_use_frag_result_dual_src_blend |
                    nir_io_compact_to_higher_16 | nir_io_mediump_is_32bit | nir_io_radv_intrinsic_component_workaround,
   };
   nir_builder b = nir_builder_init_simple_shader(stage, &options, "vertex tag boundary test");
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

static void
test_relocated_pair(mesa_shader_stage producer_stage, bool optimize)
{
   nir_shader *producer = shader(producer_stage);
   nir_shader *fs = shader(MESA_SHADER_FRAGMENT);
   nir_variable *out = varying(producer, nir_var_shader_out, glsl_uvec4_type(), 31, false);
   nir_variable *in = varying(fs, nir_var_shader_in, glsl_array_type(glsl_uvec4_type(), 3, 0), 31, true);
   /* Asymmetric occupancy must prevent choosing either stage's occupied 0/1. */
   varying(producer, nir_var_shader_out, glsl_vec4_type(), 0, false);
   varying(fs, nir_var_shader_in, glsl_float_type(), 1, false)->data.location_frac = 3;
   nir_variable *position = nir_variable_create(producer, nir_var_shader_out, glsl_vec4_type(), "gl_Position");
   position->data.location = VARYING_SLOT_POS;
   const struct glsl_type *attr_type = producer_stage == MESA_SHADER_VERTEX ? glsl_vec4_type() :
                                      glsl_array_type(glsl_vec4_type(), 3, 0);
   nir_variable *attr = nir_variable_create(producer, nir_var_shader_in, attr_type, "position_input");
   attr->data.location = producer_stage == MESA_SHADER_VERTEX ? VERT_ATTRIB_GENERIC0 : VARYING_SLOT_VAR0;
   nir_builder b = nir_builder_at(nir_after_impl(nir_shader_get_entrypoint(producer)));
   nir_def *value = producer_stage == MESA_SHADER_VERTEX ? nir_load_var(&b, attr) :
                    nir_load_deref(&b, nir_build_deref_array_imm(&b, nir_build_deref_var(&b, attr), 0));
   nir_store_var(&b, out, value, 0xf);
   nir_store_var(&b, position, value, 0xf);
   b = nir_builder_at(nir_after_impl(nir_shader_get_entrypoint(fs)));
   nir_def *input = nir_load_deref(&b, nir_build_deref_array_imm(&b, nir_build_deref_var(&b, in), 1));
   nir_variable *color = nir_variable_create(fs, nir_var_shader_out, glsl_vec4_type(), "color");
   color->data.location = FRAG_RESULT_DATA0;
   nir_def *coords = nir_load_barycentric_coord_pixel(&b, 32, .interp_mode = INTERP_MODE_SMOOTH);
   nir_def *coords4 = nir_vec4(&b, nir_channel(&b, coords, 0), nir_channel(&b, coords, 1),
                              nir_channel(&b, coords, 2), nir_imm_float(&b, 0));
   nir_store_var(&b, color, nir_fadd(&b, input, coords4), 0xf);

   struct radv_nir_vertex_tags tags;
   /* Baseline/fixed-ABI policy rejects this exact legal location-31 pair. */
   assert(radv_graphics_select_vertex_tags(fs, producer, false, &tags) == VK_ERROR_UNKNOWN);
   assert(radv_graphics_select_vertex_tags(fs, producer, true, &tags) == VK_SUCCESS);
   assert(tags.flat_location == VARYING_SLOT_VAR0 + 2);
   assert(tags.vertex_location == VARYING_SLOT_VAR0 + 3);
   assert(radv_nir_lower_fs_vertex_order(fs, 3, &tags));
   const struct radv_graphics_state_key gfx_state = {.ms.rasterization_samples = 1};
   assert(radv_nir_lower_fs_barycentric(fs, &gfx_state, 3, &tags));
   assert(!uses_barycentric_coord(fs));
   assert(radv_nir_export_vertex_tags(producer, false, &tags));
   assert(out->data.location == VARYING_SLOT_VAR31 && in->data.location == VARYING_SLOT_VAR31);
   assert(out->type == glsl_uvec4_type() && in->data.per_vertex);
   assert(find_variable(producer, nir_var_shader_out, tags.flat_location) != out);
   assert(find_variable(fs, nir_var_shader_in, tags.vertex_location) != in);
   assert(find_variable(fs, nir_var_shader_in, tags.flat_location)->data.interpolation == INTERP_MODE_FLAT);
   assert(find_variable(fs, nir_var_shader_in, tags.vertex_location)->data.per_vertex);
   nir_validate_shader(producer, "after relocated producer tag export");
   nir_validate_shader(fs, "after relocated fragment vertex-order lowering");

   radv_nir_lower_io(producer);
   radv_nir_lower_io(fs);
   bool flat_read = false, tag_read = false, app_read = false;
   nir_foreach_function_impl (impl, fs) {
      nir_foreach_block (block, impl) {
         nir_foreach_instr (instr, block) {
            if (instr->type != nir_instr_type_intrinsic)
               continue;
            nir_intrinsic_instr *intrin = nir_instr_as_intrinsic(instr);
            if (intrin->intrinsic == nir_intrinsic_load_input)
               flat_read |= nir_intrinsic_io_semantics(intrin).location == tags.flat_location;
            if (intrin->intrinsic == nir_intrinsic_load_input_vertex) {
               tag_read |= nir_intrinsic_io_semantics(intrin).location == tags.vertex_location;
               app_read |= nir_intrinsic_io_semantics(intrin).location == VARYING_SLOT_VAR31;
            }
         }
      }
   }
   assert(flat_read && tag_read && app_read);
   if (optimize) {
      nir_lower_io_to_scalar(producer, nir_var_shader_in | nir_var_shader_out, NULL, NULL);
      nir_lower_io_to_scalar(fs, nir_var_shader_in | nir_var_shader_out, NULL, NULL);
      nir_opt_copy_prop(producer);
      nir_opt_copy_prop(fs);
      nir_opt_constant_folding(producer);
      nir_opt_constant_folding(fs);
      nir_opt_undef(producer);
      nir_opt_undef(fs);
      nir_opt_varyings(producer, fs, true, 0, 0, false);
   }
   nir_validate_shader(producer, "after paired IO lowering/linking");
   nir_validate_shader(fs, "after paired IO lowering/linking");
   ralloc_free(producer);
   ralloc_free(fs);
}

static void
test_allocation(void)
{
   struct radv_nir_vertex_tags tags = RADV_NIR_VERTEX_TAGS_DEFAULT;
   for (unsigned library = 0; library < 2; library++)
      for (unsigned imported = 0; imported < 2; imported++)
         for (unsigned fast = 0; fast < 2; fast++)
            assert(radv_graphics_can_relocate_vertex_tags(library, imported, fast) == (!library && !imported && !fast));

   nir_shader *fs = shader(MESA_SHADER_FRAGMENT);
   nir_shader *vs = shader(MESA_SHADER_VERTEX);
   assert(radv_graphics_select_vertex_tags(fs, vs, true, &tags) == VK_SUCCESS);
   assert(tags.flat_location == PS5_TAG_FLAT_LOCATION && tags.vertex_location == PS5_TAG_VERTEX_LOCATION);
   /* Both masks are needed: nested FS array spans 27..30, double VS vector
    * spans 25..26, matrix VS output spans 22..24. Only 20 and 21 remain. */
   for (unsigned i = 0; i < 20; i++)
      varying(fs, nir_var_shader_in, glsl_float_type(), i, false)->data.location_frac = i % 4;
   varying(vs, nir_var_shader_out, glsl_matrix_type(GLSL_TYPE_FLOAT, 4, 3), 22, false);
   varying(vs, nir_var_shader_out, glsl_dvec_type(3), 25, false);
   const struct glsl_type *inner = glsl_array_type(glsl_vec4_type(), 4, 0);
   varying(fs, nir_var_shader_in, glsl_array_type(inner, 3, 0), 27, true);
   varying(vs, nir_var_shader_out, glsl_vec4_type(), 31, false);
   assert(radv_nir_allocate_vertex_tags(fs, vs, &tags));
   assert(tags.flat_location == VARYING_SLOT_VAR0 + 20 && tags.vertex_location == VARYING_SLOT_VAR0 + 21);
   /* A lone stage cannot independently select holes, even with permission. */
   assert(radv_graphics_select_vertex_tags(fs, NULL, true, &tags) == VK_ERROR_UNKNOWN);
   assert(radv_graphics_select_vertex_tags(NULL, vs, true, &tags) == VK_ERROR_UNKNOWN);
   varying(vs, nir_var_shader_out, glsl_float_type(), 20, false);
   tags.flat_location = 123;
   tags.vertex_location = 124;
   assert(!radv_nir_allocate_vertex_tags(fs, vs, &tags));
   assert(tags.flat_location == 123 && tags.vertex_location == 124);
   assert(radv_graphics_select_vertex_tags(fs, vs, true, &tags) == VK_ERROR_UNKNOWN);
   varying(fs, nir_var_shader_in, glsl_float_type(), 21, false);
   assert(!radv_nir_allocate_vertex_tags(fs, vs, &tags));
   ralloc_free(fs);
   ralloc_free(vs);
   for (unsigned optimize = 0; optimize < 2; optimize++) {
      test_relocated_pair(MESA_SHADER_VERTEX, optimize);
      test_relocated_pair(MESA_SHADER_TESS_EVAL, optimize);
   }
}

int main(void)
{
   glsl_type_singleton_init_or_ref();
   const struct radv_nir_vertex_tags fixed = RADV_NIR_VERTEX_TAGS_DEFAULT;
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
   vs = shader(MESA_SHADER_VERTEX);
   for (unsigned i = 0; i < 32; i++) {
      varying(fs, nir_var_shader_in, glsl_vec4_type(), i, false);
      varying(vs, nir_var_shader_out, glsl_vec4_type(), i, false);
   }
   assert(!radv_nir_fs_needs_vertex_tags(fs));
   const bool needed = radv_graphics_needs_vertex_tags(fs, MESA_SHADER_VERTEX, true, &tag_stage);
   assert(!needed && tag_stage == MESA_SHADER_NONE);
   struct radv_nir_vertex_tags unused;
   assert(radv_graphics_select_vertex_tags(needed ? fs : NULL,
             tag_stage != MESA_SHADER_NONE ? vs : NULL, true, &unused) == VK_SUCCESS);
   assert(!find_variable(fs, nir_var_shader_in, PS5_TAG_FLAT_LOCATION)->data.per_vertex);
   ralloc_free(fs);
   ralloc_free(vs);

   fs = shader(MESA_SHADER_FRAGMENT);
   nir_builder b = nir_builder_at(nir_after_impl(nir_shader_get_entrypoint(fs)));
   nir_load_barycentric_coord_pixel(&b, 32, .interp_mode = INTERP_MODE_SMOOTH);
   assert(radv_nir_fs_needs_vertex_tags(fs));
   assert(radv_graphics_validate_vertex_tags(fs, NULL) == VK_SUCCESS);
   ralloc_free(fs);
   /* A required producer must have an exportable final position. */
   vs = shader(MESA_SHADER_VERTEX);
   assert(!radv_nir_export_vertex_tags(vs, false, &fixed));
   nir_variable *position = nir_variable_create(vs, nir_var_shader_out, glsl_vec4_type(), "gl_Position");
   position->data.location = VARYING_SLOT_POS;
   assert(!radv_nir_export_vertex_tags(vs, false, &fixed));
   b = nir_builder_at(nir_after_impl(nir_shader_get_entrypoint(vs)));
   nir_store_var(&b, position, nir_imm_vec4(&b, 1, 2, 3, 1), 0xf);
   assert(radv_nir_export_vertex_tags(vs, false, &fixed));
   assert(find_variable(vs, nir_var_shader_out, PS5_TAG_FLAT_LOCATION));
   assert(find_variable(vs, nir_var_shader_out, PS5_TAG_VERTEX_LOCATION));
   ralloc_free(vs);

   test_allocation();
   glsl_type_singleton_decref();
   puts("PASS: real NIR fixed/relocated tags, union spans, VS/TES paired lowering/linking, no-space errors, independent ABI");
   return 0;
}
