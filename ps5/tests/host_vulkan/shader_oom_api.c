/* SPDX-License-Identifier: MIT
 * Public-API recovery test. The companion preload library fails only a
 * disassembly-verified allocation call in the exact recorded host ICD. */
#define _GNU_SOURCE
#include <vulkan/vulkan.h>
#include <assert.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

static VkResult create_device(VkPhysicalDevice physical, const VkDeviceCreateInfo *info,
                              const VkAllocationCallbacks *allocator, VkDevice *device)
{
   VkPhysicalDeviceShaderObjectFeaturesEXT supported = {
      .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SHADER_OBJECT_FEATURES_EXT};
   VkPhysicalDeviceFeatures2 features = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2,
                                         .pNext = &supported};
   vkGetPhysicalDeviceFeatures2(physical, &features);
   assert(supported.shaderObject);
   VkPhysicalDeviceDynamicRenderingFeatures rendering = {
      .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DYNAMIC_RENDERING_FEATURES,
      .pNext = (void *)info->pNext, .dynamicRendering = VK_TRUE};
   supported.pNext = &rendering;
   const char *extensions[16];
   assert(info->enabledExtensionCount < 16);
   for (unsigned i = 0; i < info->enabledExtensionCount; i++)
      extensions[i] = info->ppEnabledExtensionNames[i];
   extensions[info->enabledExtensionCount] = VK_EXT_SHADER_OBJECT_EXTENSION_NAME;
   VkDeviceCreateInfo copy = *info;
   copy.pNext = &supported;
   copy.enabledExtensionCount++;
   copy.ppEnabledExtensionNames = extensions;
   return vkCreateDevice(physical, &copy, allocator, device);
}
static unsigned exercised;
static const char *shader_directory;
static void exercise_compute(VkDevice device, VkPipelineLayout layout,
                             void (*arm)(unsigned), unsigned (*fired)(void));
static void exercise_objects(VkDevice device, void (*arm)(unsigned), unsigned (*fired)(void));
static VkResult checked_create(VkDevice device, VkPipelineCache cache, uint32_t count,
                               const VkGraphicsPipelineCreateInfo *infos,
                               const VkAllocationCallbacks *allocator, VkPipeline *pipelines)
{
   if (!exercised++) {
      void (*arm)(unsigned) = dlsym(RTLD_DEFAULT, "belladonna_oom_arm");
      unsigned (*fired)(void) = dlsym(RTLD_DEFAULT, "belladonna_oom_fired");
      assert(arm && fired && count == 1);
      exercise_objects(device, arm, fired);
      exercise_compute(device, infos[0].layout, arm, fired);
      for (unsigned cycle = 0; cycle < 8; cycle++) {
         for (unsigned fail_at = 1; fail_at <= 2; fail_at++) {
            VkPipelineCache private_cache = VK_NULL_HANDLE;
            VkPipelineCacheCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};
            assert(vkCreatePipelineCache(device, &ci, NULL, &private_cache) == VK_SUCCESS);
            VkPipeline pipeline = VK_NULL_HANDLE;
            arm(fail_at);
            VkResult result = vkCreateGraphicsPipelines(device, private_cache, 1, infos, NULL, &pipeline);
            assert(fired() == 1);
            assert(result == VK_ERROR_OUT_OF_DEVICE_MEMORY || result == VK_ERROR_OUT_OF_HOST_MEMORY);
            assert(pipeline == VK_NULL_HANDLE);
            arm(0);
            VkResult recovery = vkCreateGraphicsPipelines(device, private_cache, 1, infos, NULL, &pipeline);
            assert(recovery == VK_SUCCESS && pipeline != VK_NULL_HANDLE);
            vkDestroyPipeline(device, pipeline, NULL);
            vkDestroyPipelineCache(device, private_cache, NULL);
            printf("OOM cycle=%u shader=%u result=%d recovery=%d\n", cycle, fail_at, result, recovery);
         }
      }
   }
   return vkCreateGraphicsPipelines(device, cache, count, infos, allocator, pipelines);
}
#define vkCreateGraphicsPipelines checked_create
#define vkCreateDevice create_device
#define main integration_main
#include "pipeline_api.c"
#undef main
#undef vkCreateGraphicsPipelines
#undef vkCreateDevice
static void exercise_compute(VkDevice device, VkPipelineLayout layout,
                             void (*arm)(unsigned), unsigned (*fired)(void))
{
   VkShaderModule cs = module(device, shader_directory, "allocation", "comp");
   VkComputePipelineCreateInfo info = {
      .sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
      .stage = {.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
                .stage = VK_SHADER_STAGE_COMPUTE_BIT, .module = cs, .pName = "main"},
      .layout = layout,
   };
   for (unsigned cycle = 0; cycle < 8; cycle++) {
      VkPipelineCache cache = VK_NULL_HANDLE;
      VkPipelineCacheCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};
      assert(vkCreatePipelineCache(device, &ci, NULL, &cache) == VK_SUCCESS);
      VkPipeline pipeline = VK_NULL_HANDLE;
      arm(1);
      VkResult result = vkCreateComputePipelines(device, cache, 1, &info, NULL, &pipeline);
      assert(fired() == 1);
      assert(result == VK_ERROR_OUT_OF_DEVICE_MEMORY || result == VK_ERROR_OUT_OF_HOST_MEMORY);
      assert(pipeline == VK_NULL_HANDLE);
      arm(0);
      VkResult recovery = vkCreateComputePipelines(device, cache, 1, &info, NULL, &pipeline);
      assert(recovery == VK_SUCCESS && pipeline != VK_NULL_HANDLE);
      vkDestroyPipeline(device, pipeline, NULL);
      vkDestroyPipelineCache(device, cache, NULL);
      printf("OOM compute cycle=%u result=%d recovery=%d\n", cycle, result, recovery);
   }
   vkDestroyShaderModule(device, cs, NULL);
}
static void *read_spirv(const char *stage, size_t *size)
{
   char path[4096];
   int n = snprintf(path, sizeof(path), "%s/allocation.%s.spv", shader_directory, stage);
   assert(n > 0 && (size_t)n < sizeof(path));
   FILE *file = fopen(path, "rb");
   assert(file && fseek(file, 0, SEEK_END) == 0);
   long length = ftell(file);
   assert(length > 0 && length % 4 == 0);
   *size = (size_t)length;
   rewind(file);
   void *bytes = malloc(*size);
   assert(bytes && fread(bytes, 1, *size, file) == *size);
   fclose(file);
   return bytes;
}
static void exercise_objects(VkDevice device, void (*arm)(unsigned), unsigned (*fired)(void))
{
   PFN_vkCreateShadersEXT create = (PFN_vkCreateShadersEXT)vkGetDeviceProcAddr(device, "vkCreateShadersEXT");
   PFN_vkDestroyShaderEXT destroy = (PFN_vkDestroyShaderEXT)vkGetDeviceProcAddr(device, "vkDestroyShaderEXT");
   assert(create && destroy);
   VkShaderCreateInfoEXT infos[3] = {
      {.sType = VK_STRUCTURE_TYPE_SHADER_CREATE_INFO_EXT, .stage = VK_SHADER_STAGE_VERTEX_BIT,
       .nextStage = VK_SHADER_STAGE_FRAGMENT_BIT, .codeType = VK_SHADER_CODE_TYPE_SPIRV_EXT, .pName = "main"},
      {.sType = VK_STRUCTURE_TYPE_SHADER_CREATE_INFO_EXT, .stage = VK_SHADER_STAGE_FRAGMENT_BIT,
       .codeType = VK_SHADER_CODE_TYPE_SPIRV_EXT, .pName = "main"},
      {.sType = VK_STRUCTURE_TYPE_SHADER_CREATE_INFO_EXT, .stage = VK_SHADER_STAGE_COMPUTE_BIT,
       .codeType = VK_SHADER_CODE_TYPE_SPIRV_EXT, .pName = "main"},
   };
   const char *stages[] = {"vert", "frag", "comp"};
   for (unsigned i = 0; i < 3; i++) infos[i].pCode = read_spirv(stages[i], &infos[i].codeSize);
   for (unsigned scenario = 0; scenario < 4; scenario++) {
      unsigned count = scenario == 3 ? 2 : 1;
      if (scenario == 3) {
         infos[0].flags = infos[1].flags = VK_SHADER_CREATE_LINK_STAGE_BIT_EXT;
      }
      const VkShaderCreateInfoEXT *ci = scenario == 3 ? infos : &infos[scenario];
      for (unsigned fail_at = 1; fail_at <= count; fail_at++) {
         VkShaderEXT shaders[2] = {VK_NULL_HANDLE, VK_NULL_HANDLE};
         arm(fail_at);
         VkResult result = create(device, count, ci, NULL, shaders);
         assert(fired() == 1);
         assert(result == VK_ERROR_OUT_OF_DEVICE_MEMORY || result == VK_ERROR_OUT_OF_HOST_MEMORY);
         for (unsigned i = 0; i < count; i++) assert(shaders[i] == VK_NULL_HANDLE);
         arm(0);
         VkResult recovery = create(device, count, ci, NULL, shaders);
         assert(recovery == VK_SUCCESS);
         for (unsigned i = 0; i < count; i++) {
            assert(shaders[i] != VK_NULL_HANDLE);
            destroy(device, shaders[i], NULL);
         }
         printf("OOM shader-object scenario=%u ordinal=%u result=%d recovery=%d\n",
                scenario, fail_at, result, recovery);
      }
   }
   for (unsigned i = 0; i < 3; i++) free((void *)infos[i].pCode);
}
int main(int argc, char **argv)
{
   assert(argc >= 2);
   shader_directory = argv[1];
   int result = integration_main(argc, argv);
   assert(exercised);
   return result;
}
