/* SPDX-License-Identifier: MIT */
#define _POSIX_C_SOURCE 200112L
#include <vulkan/vulkan.h>
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Only callback-owned allocations are counted. Internal driver mallocs and
 * device memory are deliberately outside this fault-injection boundary. */
struct allocation { void *pointer; size_t size; };
struct tracker {
   struct allocation live[128];
   unsigned attempts, fail_at, failed, allocations, frees, count;
};
static unsigned find(struct tracker *t, void *pointer)
{
   for (unsigned i = 0; i < 128; i++)
      if (t->live[i].pointer == pointer) return i;
   fprintf(stderr, "FAIL: free/reallocate of unowned pointer\n");
   abort();
}
static VKAPI_ATTR void VKAPI_CALL release(void *data, void *pointer)
{
   struct tracker *t = data;
   if (!pointer) return;
   unsigned i = find(t, pointer);
   free(pointer);
   t->live[i] = (struct allocation){0};
   t->count--; t->frees++;
}
static VKAPI_ATTR void *VKAPI_CALL allocate(void *data, size_t size, size_t alignment,
                                          VkSystemAllocationScope scope)
{
   (void)scope;
   struct tracker *t = data;
   assert(alignment && !(alignment & (alignment - 1)));
   if (++t->attempts == t->fail_at) { t->failed++; return NULL; }
   if (alignment < sizeof(void *)) alignment = sizeof(void *);
   void *pointer = NULL;
   if (posix_memalign(&pointer, alignment, size ? size : 1)) return NULL;
   unsigned i;
   for (i = 0; i < 128 && t->live[i].pointer; i++);
   assert(i < 128);
   t->live[i] = (struct allocation){pointer, size};
   t->count++; t->allocations++;
   return pointer;
}
static VKAPI_ATTR void *VKAPI_CALL reallocate(void *data, void *old, size_t size,
                                            size_t alignment, VkSystemAllocationScope scope)
{
   if (!old) return allocate(data, size, alignment, scope);
   if (!size) { release(data, old); return NULL; }
   struct tracker *t = data;
   size_t old_size = t->live[find(t, old)].size;
   void *pointer = allocate(data, size, alignment, scope);
   if (pointer) { memcpy(pointer, old, old_size < size ? old_size : size); release(data, old); }
   return pointer;
}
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

static unsigned runs;
static const char *shader_directory;
static void check_objects(VkDevice device);
static VkResult checked_create(VkDevice device, VkPipelineCache cache, uint32_t count,
                               const VkGraphicsPipelineCreateInfo *infos,
                               const VkAllocationCallbacks *allocator, VkPipeline *pipelines)
{
   if (!runs++) check_objects(device);
   return vkCreateGraphicsPipelines(device, cache, count, infos, allocator, pipelines);
}
#define vkCreateGraphicsPipelines checked_create
#define vkCreateDevice create_device
#define main integration_main
#include "pipeline_api.c"
#undef main
#undef vkCreateDevice
#undef vkCreateGraphicsPipelines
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

static void check_objects(VkDevice device)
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
   for (unsigned mode = 0; mode < 3; mode++) {
      unsigned linked = mode != 0;
      unsigned count = mode == 2 ? 3 : 2;
      infos[0].flags = infos[1].flags = linked ? VK_SHADER_CREATE_LINK_STAGE_BIT_EXT : 0;
      for (unsigned cycle = 0; cycle < 4; cycle++) {
         for (unsigned fail_at = 0; fail_at <= count; fail_at++) {
            struct tracker t = {.fail_at = fail_at};
            VkAllocationCallbacks callbacks = {.pUserData = &t, .pfnAllocation = allocate,
               .pfnReallocation = reallocate, .pfnFree = release};
            VkShaderEXT shaders[3] = {VK_NULL_HANDLE, VK_NULL_HANDLE, VK_NULL_HANDLE};
            VkResult result = create(device, count, infos, &callbacks, shaders);
            assert(result == (fail_at ? VK_ERROR_OUT_OF_HOST_MEMORY : VK_SUCCESS));
            assert(t.failed == !!fail_at);
            unsigned returned = 0;
            for (unsigned i = 0; i < count; i++) {
               bool expected = !fail_at || (!linked && i != fail_at - 1);
               if (mode == 2)
                  expected = i == 2 ? fail_at != 1 : fail_at < 2;
               assert((shaders[i] != VK_NULL_HANDLE) == expected);
               if (shaders[i]) { returned++; destroy(device, shaders[i], &callbacks); }
            }
            printf("OBJECTS mode=%u cycle=%u fail=%u result=%d returned=%u allocations=%u frees=%u live=%u\n",
                   mode, cycle, fail_at, result, returned, t.allocations, t.frees, t.count);
            fflush(stdout);
            assert(t.count == 0 && t.allocations == t.frees);
            t.fail_at = 0;
            VkResult retry = create(device, count, infos, &callbacks, shaders);
            assert(retry == VK_SUCCESS);
            for (unsigned i = 0; i < count; i++) {
               assert(shaders[i]); destroy(device, shaders[i], &callbacks);
            }
            assert(t.count == 0 && t.allocations == t.frees);
         }
      }
   }
   for (unsigned i = 0; i < 3; i++) free((void *)infos[i].pCode);
}
int main(int argc, char **argv)
{
   assert(argc >= 2);
   shader_directory = argv[1];
   int result = integration_main(argc, argv);
   assert(runs);
   puts("PASS: shader-object callback failures, exact callback cleanup and repeated recovery");
   return result;
}
