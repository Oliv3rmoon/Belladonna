/* SPDX-License-Identifier: MIT
 * Exercise diagnostic statistics allocation failures through valid public APIs.
 * No command buffers or GPU work are submitted. */
#define _GNU_SOURCE
#include <vulkan/vulkan.h>
#include <assert.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

static VkResult create_debug_device(VkPhysicalDevice physical, const VkDeviceCreateInfo *info,
                                    const VkAllocationCallbacks *allocator, VkDevice *device)
{
   VkPhysicalDevicePipelineExecutablePropertiesFeaturesKHR executable = {
      .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PIPELINE_EXECUTABLE_PROPERTIES_FEATURES_KHR};
   VkPhysicalDeviceFeatures2 features = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2,
                                         .pNext = &executable};
   vkGetPhysicalDeviceFeatures2(physical, &features);
   assert(executable.pipelineExecutableInfo);
   executable.pNext = (void *)info->pNext;
   const char *extensions[16];
   assert(info->enabledExtensionCount < 16);
   for (unsigned i = 0; i < info->enabledExtensionCount; i++)
      extensions[i] = info->ppEnabledExtensionNames[i];
   extensions[info->enabledExtensionCount] = VK_KHR_PIPELINE_EXECUTABLE_PROPERTIES_EXTENSION_NAME;
   VkDeviceCreateInfo copy = *info;
   copy.pNext = &executable;
   copy.enabledExtensionCount++;
   copy.ppEnabledExtensionNames = extensions;
   return vkCreateDevice(physical, &copy, allocator, device);
}
static void check_statistics(VkDevice device, VkPipeline pipeline)
{
   PFN_vkGetPipelineExecutablePropertiesKHR properties =
      (PFN_vkGetPipelineExecutablePropertiesKHR)vkGetDeviceProcAddr(device, "vkGetPipelineExecutablePropertiesKHR");
   PFN_vkGetPipelineExecutableStatisticsKHR statistics =
      (PFN_vkGetPipelineExecutableStatisticsKHR)vkGetDeviceProcAddr(device, "vkGetPipelineExecutableStatisticsKHR");
   assert(properties && statistics);
   VkPipelineInfoKHR info = {.sType = VK_STRUCTURE_TYPE_PIPELINE_INFO_KHR, .pipeline = pipeline};
   uint32_t count = 0;
   assert(properties(device, &info, &count, NULL) == VK_SUCCESS && count);
   for (unsigned i = 0; i < count; i++) {
      VkPipelineExecutableInfoKHR executable = {.sType = VK_STRUCTURE_TYPE_PIPELINE_EXECUTABLE_INFO_KHR,
                                                 .pipeline = pipeline, .executableIndex = i};
      uint32_t n = 0;
      assert(statistics(device, &executable, &n, NULL) == VK_SUCCESS && n);
      VkPipelineExecutableStatisticKHR *values = calloc(n, sizeof(*values));
      assert(values);
      for (unsigned j = 0; j < n; j++) values[j].sType = VK_STRUCTURE_TYPE_PIPELINE_EXECUTABLE_STATISTIC_KHR;
      assert(statistics(device, &executable, &n, values) == VK_SUCCESS && n);
      free(values);
   }
}
static unsigned exercised;
static const char *shader_directory;
static void exercise_debug_compute(VkDevice device, VkPipelineLayout layout,
                                   void (*arm)(unsigned), unsigned (*fired)(void));
static VkResult checked_debug_create(VkDevice device, VkPipelineCache cache, uint32_t count,
                                     const VkGraphicsPipelineCreateInfo *infos,
                                     const VkAllocationCallbacks *allocator, VkPipeline *pipelines)
{
   if (!exercised++) {
      void (*arm)(unsigned) = dlsym(RTLD_DEFAULT, "belladonna_oom_arm");
      unsigned (*fired)(void) = dlsym(RTLD_DEFAULT, "belladonna_oom_fired");
      assert(arm && fired && count == 1);
      exercise_debug_compute(device, infos[0].layout, arm, fired);
      VkGraphicsPipelineCreateInfo capture = infos[0];
      capture.flags |= VK_PIPELINE_CREATE_CAPTURE_STATISTICS_BIT_KHR;
      for (unsigned cycle = 0; cycle < 8; cycle++) {
         for (unsigned fail_at = 1; fail_at <= 2; fail_at++) {
            VkPipelineCache private_cache = VK_NULL_HANDLE;
            VkPipelineCacheCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};
            assert(vkCreatePipelineCache(device, &ci, NULL, &private_cache) == VK_SUCCESS);
            VkPipeline pipeline = VK_NULL_HANDLE;
            arm(fail_at);
            VkResult result = vkCreateGraphicsPipelines(device, private_cache, 1, &capture, NULL, &pipeline);
            assert(fired() == 1);
            assert(result == VK_ERROR_OUT_OF_DEVICE_MEMORY || result == VK_ERROR_OUT_OF_HOST_MEMORY);
            assert(pipeline == VK_NULL_HANDLE);
            arm(0);
            VkResult recovery = vkCreateGraphicsPipelines(device, private_cache, 1, &capture, NULL, &pipeline);
            assert(recovery == VK_SUCCESS && pipeline != VK_NULL_HANDLE);
            check_statistics(device, pipeline);
            vkDestroyPipeline(device, pipeline, NULL);
            vkDestroyPipelineCache(device, private_cache, NULL);
            printf("DEBUG_OOM cycle=%u shader=%u result=%d recovery=%d statistics=valid\n", cycle, fail_at, result, recovery);
         }
      }
   }
   return vkCreateGraphicsPipelines(device, cache, count, infos, allocator, pipelines);
}
#define vkCreateGraphicsPipelines checked_debug_create
#define vkCreateDevice create_debug_device
#define main integration_main
#include "pipeline_api.c"
#undef main
#undef vkCreateGraphicsPipelines
#undef vkCreateDevice
static void exercise_debug_compute(VkDevice device, VkPipelineLayout layout,
                                   void (*arm)(unsigned), unsigned (*fired)(void))
{
   VkShaderModule cs = module(device, shader_directory, "allocation", "comp");
   VkComputePipelineCreateInfo info = {
      .sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
      .flags = VK_PIPELINE_CREATE_CAPTURE_STATISTICS_BIT_KHR,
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
      check_statistics(device, pipeline);
      vkDestroyPipeline(device, pipeline, NULL);
      vkDestroyPipelineCache(device, cache, NULL);
      printf("DEBUG_OOM compute cycle=%u result=%d recovery=%d statistics=valid\n", cycle, result, recovery);
   }
   vkDestroyShaderModule(device, cs, NULL);
}
int main(int argc, char **argv)
{
   assert(argc == 2 || argc == 3);
   shader_directory = argv[1];
   return integration_main(argc, argv);
}
