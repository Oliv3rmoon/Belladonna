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
static unsigned batches;
static void run_batch(VkDevice device, const VkGraphicsPipelineCreateInfo *template,
                      unsigned fail_at, int early_return)
{
   struct tracker t = {.fail_at = fail_at};
   VkAllocationCallbacks callbacks = {.pUserData = &t, .pfnAllocation = allocate,
      .pfnReallocation = reallocate, .pfnFree = release};
   VkGraphicsPipelineCreateInfo infos[3] = {*template, *template, *template};
   for (unsigned i = 0; i < 3; i++) {
      /* No feedback pointer shared between entries; no application cache. */
      infos[i].pNext = NULL;
      if (early_return) infos[i].flags |= VK_PIPELINE_CREATE_EARLY_RETURN_ON_FAILURE_BIT;
   }
   VkPipeline pipelines[3] = {VK_NULL_HANDLE, VK_NULL_HANDLE, VK_NULL_HANDLE};
   VkResult result = vkCreateGraphicsPipelines(device, VK_NULL_HANDLE, 3, infos, &callbacks, pipelines);
   assert(result == (fail_at ? VK_ERROR_OUT_OF_HOST_MEMORY : VK_SUCCESS));
   assert(t.attempts == (fail_at && early_return ? fail_at : 3));
   assert(t.failed == !!fail_at);
   unsigned successes = 0;
   for (unsigned i = 0; i < 3; i++) {
      bool expected = !fail_at || (early_return ? i < fail_at - 1 : i != fail_at - 1);
      assert((pipelines[i] != VK_NULL_HANDLE) == expected);
      if (pipelines[i]) { successes++; vkDestroyPipeline(device, pipelines[i], &callbacks); }
   }
   assert(t.count == 0 && t.allocations == t.frees);
   printf("allocation_batch=%u fail_at=%u early_return=%d result=%d attempts=%u successes=%u allocations=%u frees=%u live=%u\n",
          ++batches, fail_at, early_return, result, t.attempts, successes, t.allocations, t.frees, t.count);
   fflush(stdout);
}
static VkResult inject(VkDevice device, VkPipelineCache cache, uint32_t count,
                       const VkGraphicsPipelineCreateInfo *infos,
                       const VkAllocationCallbacks *callbacks, VkPipeline *pipelines)
{
   static bool tested;
   if (!tested) {
      tested = true;
      /* Production currently makes one application-callback allocation per
       * pipeline. Explicitly check that boundary rather than claiming internal
       * allocation coverage. Exercise every position in a three-pipeline batch. */
      for (unsigned early = 0; early < 2; early++)
         for (unsigned fail = 0; fail <= 3; fail++) run_batch(device, infos, fail, early);
      run_batch(device, infos, 0, 0);
   }
   return vkCreateGraphicsPipelines(device, cache, count, infos, callbacks, pipelines);
}

static VkResult create_device(VkPhysicalDevice physical, const VkDeviceCreateInfo *info,
                              const VkAllocationCallbacks *callbacks, VkDevice *device)
{
   VkPhysicalDevicePipelineCreationCacheControlFeatures control = {
      .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PIPELINE_CREATION_CACHE_CONTROL_FEATURES};
   VkPhysicalDeviceFeatures2 features = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2,
      .pNext = &control};
   vkGetPhysicalDeviceFeatures2(physical, &features);
   assert(control.pipelineCreationCacheControl);
   control.pNext = (void *)info->pNext;
   VkDeviceCreateInfo modified = *info;
   modified.pNext = &control;
   return vkCreateDevice(physical, &modified, callbacks, device);
}

#define vkCreateDevice create_device
#define vkCreateGraphicsPipelines inject
#define main normal_pipeline_main
#include "pipeline_api.c"
#undef main
#undef vkCreateGraphicsPipelines
#undef vkCreateDevice
int main(int argc, char **argv)
{
   int result = normal_pipeline_main(argc, argv);
   assert(batches == 9);
   puts("PASS: callback allocation failures at all batch positions, early-return controls, exact callback cleanup, subsequent recovery");
   return result;
}
