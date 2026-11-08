/* SPDX-License-Identifier: MIT
 * Public Vulkan API compiler/lifecycle integration. No command buffers,
 * submissions, image reads, timing benchmarks, or simulated GPU result claims.
 */
#include <vulkan/vulkan.h>
#include <assert.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void check(VkResult result, const char *operation)
{
   if (result != VK_SUCCESS) {
      fprintf(stderr, "FAIL: %s returned %d\n", operation, result);
      exit(1);
   }
}

static VkShaderModule module(VkDevice device, const char *directory, const char *name, const char *stage)
{
   char path[4096];
   int n = snprintf(path, sizeof(path), "%s/%s.%s.spv", directory, name, stage);
   assert(n > 0 && (size_t)n < sizeof(path));
   FILE *f = fopen(path, "rb");
   if (!f) { perror(path); exit(1); }
   assert(fseek(f, 0, SEEK_END) == 0);
   long size = ftell(f);
   assert(size > 0 && size % 4 == 0);
   rewind(f);
   uint32_t *bytes = malloc((size_t)size);
   assert(bytes && fread(bytes, 1, (size_t)size, f) == (size_t)size);
   fclose(f);
   VkShaderModuleCreateInfo ci = {
      .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
      .codeSize = (size_t)size, .pCode = bytes,
   };
   VkShaderModule shader = VK_NULL_HANDLE;
   check(vkCreateShaderModule(device, &ci, NULL, &shader), "vkCreateShaderModule");
   free(bytes);
   return shader;
}

static void pipeline_case(VkDevice device, VkPipelineCache cache, VkRenderPass render_pass,
                          VkPipelineLayout layout, const char *directory, const char *name,
                          VkResult expected, unsigned lifecycle, const char *phase)
{
   VkShaderModule vs = module(device, directory, name, "vert");
   VkShaderModule fs = module(device, directory, name, "frag");
   const VkPipelineShaderStageCreateInfo stages[] = {
      {.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, .stage = VK_SHADER_STAGE_VERTEX_BIT,
       .module = vs, .pName = "main"},
      {.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, .stage = VK_SHADER_STAGE_FRAGMENT_BIT,
       .module = fs, .pName = "main"},
   };
   const VkPipelineVertexInputStateCreateInfo vertex = {
      .sType = VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO,
   };
   const VkPipelineInputAssemblyStateCreateInfo assembly = {
      .sType = VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO,
      .topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST,
   };
   const VkViewport viewport = {.width = 1.0f, .height = 1.0f, .maxDepth = 1.0f};
   const VkRect2D scissor = {.extent = {1, 1}};
   const VkPipelineViewportStateCreateInfo vp = {
      .sType = VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO,
      .viewportCount = 1, .pViewports = &viewport, .scissorCount = 1, .pScissors = &scissor,
   };
   const VkPipelineRasterizationStateCreateInfo raster = {
      .sType = VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO,
      .polygonMode = VK_POLYGON_MODE_FILL, .cullMode = VK_CULL_MODE_NONE,
      .frontFace = VK_FRONT_FACE_COUNTER_CLOCKWISE, .lineWidth = 1.0f,
   };
   const VkPipelineMultisampleStateCreateInfo ms = {
      .sType = VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO,
      .rasterizationSamples = VK_SAMPLE_COUNT_1_BIT,
   };
   const VkPipelineColorBlendAttachmentState attachment = {.colorWriteMask = 0xf};
   const VkPipelineColorBlendStateCreateInfo blend = {
      .sType = VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO,
      .attachmentCount = 1, .pAttachments = &attachment,
   };
   VkPipelineCreationFeedback feedback = {0};
   VkPipelineCreationFeedbackCreateInfo feedback_info = {
      .sType = VK_STRUCTURE_TYPE_PIPELINE_CREATION_FEEDBACK_CREATE_INFO,
      .pPipelineCreationFeedback = &feedback,
   };
   const VkGraphicsPipelineCreateInfo ci = {
      .sType = VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO, .pNext = &feedback_info,
      .stageCount = 2, .pStages = stages, .pVertexInputState = &vertex,
      .pInputAssemblyState = &assembly, .pViewportState = &vp,
      .pRasterizationState = &raster, .pMultisampleState = &ms,
      .pColorBlendState = &blend, .layout = layout, .renderPass = render_pass,
   };
   VkPipeline pipeline = VK_NULL_HANDLE;
   VkResult result = vkCreateGraphicsPipelines(device, cache, 1, &ci, NULL, &pipeline);
   printf("lifecycle=%u phase=%s case=%s result=%d expected=%d handle=%s feedback_flags=0x%x application_cache_hit=%u\n",
          lifecycle, phase, name, result, expected, pipeline == VK_NULL_HANDLE ? "null" : "non-null",
          feedback.flags, !!(feedback.flags & VK_PIPELINE_CREATION_FEEDBACK_APPLICATION_PIPELINE_CACHE_HIT_BIT));
   fflush(stdout);
   if (lifecycle == 0 && strcmp(phase, "new-cache") == 0)
      assert(!(feedback.flags & VK_PIPELINE_CREATION_FEEDBACK_APPLICATION_PIPELINE_CACHE_HIT_BIT));
   if (result != expected || (result == VK_SUCCESS) != (pipeline != VK_NULL_HANDLE)) {
      fprintf(stderr, "FAIL: pipeline result/handle contract for %s\n", name);
      exit(1);
   }
   if (pipeline != VK_NULL_HANDLE)
      vkDestroyPipeline(device, pipeline, NULL);
   vkDestroyShaderModule(device, fs, NULL);
   vkDestroyShaderModule(device, vs, NULL);
}

static void run_lifecycle(const char *directory, unsigned lifecycle, VkResult relocation_result)
{
   VkApplicationInfo app = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
      .pApplicationName = "Belladonna public API host compiler test", .apiVersion = VK_API_VERSION_1_3};
   VkInstanceCreateInfo ici = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &app};
   VkInstance instance = VK_NULL_HANDLE;
   check(vkCreateInstance(&ici, NULL, &instance), "vkCreateInstance");
   uint32_t count = 0;
   check(vkEnumeratePhysicalDevices(instance, &count, NULL), "vkEnumeratePhysicalDevices count");
   if (count != 1) { fprintf(stderr, "FAIL: expected exactly one isolated host ICD device, found %u\n", count); exit(1); }
   VkPhysicalDevice physical;
   check(vkEnumeratePhysicalDevices(instance, &count, &physical), "vkEnumeratePhysicalDevices");
   VkPhysicalDeviceDriverProperties driver = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES};
   VkPhysicalDeviceProperties2 properties = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, .pNext = &driver};
   vkGetPhysicalDeviceProperties2(physical, &properties);
   printf("device=%s vendor=%04x device_id=%04x driver=%s driver_info=%s driver_id=%u\n",
          properties.properties.deviceName, properties.properties.vendorID, properties.properties.deviceID,
          driver.driverName, driver.driverInfo, driver.driverID);
   assert(driver.driverID == VK_DRIVER_ID_MESA_RADV);
   printf("limits: maxFragmentInputComponents=%u maxVertexOutputComponents=%u\n",
          properties.properties.limits.maxFragmentInputComponents,
          properties.properties.limits.maxVertexOutputComponents);
   /* float[32] occupies 32 whole locations, not 128 user components. Leave
    * component budget for position and barycentric builtins as well. */
   /* Location 31 also requires the advertised effective location range. */
   assert(properties.properties.limits.maxFragmentInputComponents >= 128);
   assert(properties.properties.limits.maxVertexOutputComponents >= 128);
   assert(properties.properties.limits.maxFragmentInputComponents >= 35);
   assert(properties.properties.limits.maxVertexOutputComponents >= 36);
   VkPhysicalDeviceFragmentShaderBarycentricFeaturesKHR bary = {
      .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FRAGMENT_SHADER_BARYCENTRIC_FEATURES_KHR,
   };
   VkPhysicalDeviceFeatures2 features = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, .pNext = &bary};
   vkGetPhysicalDeviceFeatures2(physical, &features);
   assert(bary.fragmentShaderBarycentric);
   uint32_t family_count = 0;
   vkGetPhysicalDeviceQueueFamilyProperties(physical, &family_count, NULL);
   VkQueueFamilyProperties *families = calloc(family_count, sizeof(*families));
   assert(families);
   vkGetPhysicalDeviceQueueFamilyProperties(physical, &family_count, families);
   uint32_t family = UINT32_MAX;
   for (unsigned i = 0; i < family_count; i++)
      if (families[i].queueCount && (families[i].queueFlags & VK_QUEUE_GRAPHICS_BIT)) { family = i; break; }
   free(families);
   assert(family != UINT32_MAX);
   float priority = 1.0f;
   VkDeviceQueueCreateInfo queue = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
      .queueFamilyIndex = family, .queueCount = 1, .pQueuePriorities = &priority};
   const char *extension = VK_KHR_FRAGMENT_SHADER_BARYCENTRIC_EXTENSION_NAME;
   VkDeviceCreateInfo dci = {.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, .pNext = &bary,
      .queueCreateInfoCount = 1, .pQueueCreateInfos = &queue,
      .enabledExtensionCount = 1, .ppEnabledExtensionNames = &extension};
   VkDevice device = VK_NULL_HANDLE;
   check(vkCreateDevice(physical, &dci, NULL, &device), "vkCreateDevice");
   VkPipelineLayoutCreateInfo lci = {.sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
   VkPipelineLayout layout;
   check(vkCreatePipelineLayout(device, &lci, NULL, &layout), "vkCreatePipelineLayout");
   VkAttachmentDescription color = {.format = VK_FORMAT_R8G8B8A8_UNORM, .samples = VK_SAMPLE_COUNT_1_BIT,
      .loadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE, .storeOp = VK_ATTACHMENT_STORE_OP_DONT_CARE,
      .stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE, .stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE,
      .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED, .finalLayout = VK_IMAGE_LAYOUT_GENERAL};
   VkAttachmentReference color_ref = {.attachment = 0, .layout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
   VkSubpassDescription subpass = {.pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS,
      .colorAttachmentCount = 1, .pColorAttachments = &color_ref};
   VkRenderPassCreateInfo rci = {.sType = VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO,
      .attachmentCount = 1, .pAttachments = &color, .subpassCount = 1, .pSubpasses = &subpass};
   VkRenderPass render_pass;
   check(vkCreateRenderPass(device, &rci, NULL, &render_pass), "vkCreateRenderPass");
   VkPipelineCacheCreateInfo cci = {.sType = VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};
   VkPipelineCache cache;
   check(vkCreatePipelineCache(device, &cci, NULL, &cache), "vkCreatePipelineCache cold");
   const char *phases[] = {"new-cache", "warm-cache", "serialized-cache"};
   for (unsigned phase = 0; phase < 3; phase++) {
      if (phase == 2) {
         size_t size = 0;
         check(vkGetPipelineCacheData(device, cache, &size, NULL), "vkGetPipelineCacheData size");
         void *bytes = malloc(size);
         assert(bytes && size);
         check(vkGetPipelineCacheData(device, cache, &size, bytes), "vkGetPipelineCacheData");
         vkDestroyPipelineCache(device, cache, NULL);
         cci.initialDataSize = size;
         cci.pInitialData = bytes;
         check(vkCreatePipelineCache(device, &cci, NULL, &cache), "vkCreatePipelineCache reload");
         free(bytes);
      }
      pipeline_case(device, cache, render_pass, layout, directory, "ordinary32", VK_SUCCESS, lifecycle, phases[phase]);
      pipeline_case(device, cache, render_pass, layout, directory, "relocate3031", relocation_result, lifecycle, phases[phase]);
      pipeline_case(device, cache, render_pass, layout, directory, "full_barycentric", VK_ERROR_UNKNOWN, lifecycle, phases[phase]);
      /* Successful creation after an error catches persistent failure state. */
      pipeline_case(device, cache, render_pass, layout, directory, "ordinary32", VK_SUCCESS, lifecycle, "after-error");
   }
   vkDestroyPipelineCache(device, cache, NULL);
   vkDestroyRenderPass(device, render_pass, NULL);
   vkDestroyPipelineLayout(device, layout, NULL);
   check(vkDeviceWaitIdle(device), "vkDeviceWaitIdle without submissions");
   vkDestroyDevice(device, NULL);
   vkDestroyInstance(instance, NULL);
   printf("lifecycle=%u destroyed instance/device and all created objects\n", lifecycle);
   fflush(stdout);
}

int main(int argc, char **argv)
{
   if (argc != 2 && argc != 3) {
      fprintf(stderr, "usage: %s SHADER_DIRECTORY [--expect-fixed-abi]\n", argv[0]);
      return 2;
   }
   VkResult relocation_result = VK_SUCCESS;
   if (argc == 3) {
      assert(strcmp(argv[2], "--expect-fixed-abi") == 0);
      relocation_result = VK_ERROR_UNKNOWN;
   }
   for (unsigned i = 0; i < 3; i++)
      run_lifecycle(argv[1], i, relocation_result);
   puts("PASS: public Vulkan pipeline creation, repeated failures/recovery, cache reload, three instance lifecycles; no GPU execution");
   return 0;
}
