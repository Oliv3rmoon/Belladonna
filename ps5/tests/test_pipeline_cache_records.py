#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise RADV cache records before allocation and while resolving shaders."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[2] /
                    'src/amd/vulkan/radv_pipeline_cache.c')
args = parser.parse_args()
source = args.source.read_text()
start = source.index('struct radv_pipeline_cache_object {')
end = source.index('static bool\nradv_pipeline_cache_object_serialize(', start)

adapter = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BLAKE3_KEY_LEN 32
typedef uint8_t blake3_hash[BLAKE3_KEY_LEN];
#define container_of(member, type, field) ((type *)((char *)(member) - offsetof(type, field)))
#define VK_SYSTEM_ALLOCATION_SCOPE_CACHE 0

struct vk_device { int alloc; };
struct radv_device { struct vk_device vk; };
struct vk_pipeline_cache_object_ops { unsigned unused; };
struct vk_pipeline_cache_object { uint32_t data_size; };
struct radv_shader { struct vk_pipeline_cache_object base; unsigned refs; };
struct vk_pipeline_cache { struct { struct vk_device *device; } base; };

static unsigned attempts, lookups, live;
static bool fail_alloc;
static struct radv_shader shaders[2];
static const struct vk_pipeline_cache_object_ops radv_shader_ops;
static void *vk_alloc(int *alloc, size_t size, size_t align, int scope) {
   (void)alloc; (void)align; (void)scope;
   attempts++;
   if (fail_alloc)
      return NULL;
   void *ptr = malloc(size);
   assert(ptr);
   live++;
   return ptr;
}
static void vk_free(int *alloc, void *ptr) {
   (void)alloc;
   assert(live);
   live--;
   free(ptr);
}
static void vk_pipeline_cache_object_init(struct vk_device *device, struct vk_pipeline_cache_object *base,
                                         const struct vk_pipeline_cache_object_ops *ops,
                                         const void *key, uint32_t key_size) {
   (void)device; (void)base; (void)ops; (void)key; (void)key_size;
}
static void vk_pipeline_cache_object_finish(struct vk_pipeline_cache_object *base) { (void)base; }
static void radv_pipeline_cache_object_destroy(struct vk_device *, struct vk_pipeline_cache_object *);
static void vk_pipeline_cache_object_unref(struct vk_device *dev, struct vk_pipeline_cache_object *obj) {
   radv_pipeline_cache_object_destroy(dev, obj);
}
static void radv_shader_unref(struct radv_device *dev, struct radv_shader *shader) {
   (void)dev;
   assert(shader->refs);
   shader->refs--;
}
static struct vk_pipeline_cache_object *
vk_pipeline_cache_lookup_object(struct vk_pipeline_cache *cache, const uint8_t *hash, size_t key_size,
                                const struct vk_pipeline_cache_object_ops *ops, void *found) {
   (void)cache; (void)found;
   assert(hash && key_size == sizeof(blake3_hash) && ops == &radv_shader_ops);
   lookups++;
   if (hash[0] >= 2)
      return NULL;
   shaders[hash[0]].refs++;
   return &shaders[hash[0]].base;
}

struct blob_reader { const uint8_t *current, *end; bool overrun; };
static const void *blob_read_bytes(struct blob_reader *blob, size_t size) {
   if (size > (size_t)(blob->end - blob->current)) {
      blob->overrun = true;
      return NULL;
   }
   const void *data = blob->current;
   blob->current += size;
   return data;
}
static void blob_copy_bytes(struct blob_reader *blob, void *dest, size_t size) {
   const void *data = blob_read_bytes(blob, size);
   if (data)
      memcpy(dest, data, size);
}
static uint32_t blob_read_uint32(struct blob_reader *blob) {
   uint32_t value = 0;
   blob_copy_bytes(blob, &value, sizeof(value));
   return value;
}
'''

cases = r'''
struct fixture {
   uint32_t shaders, data_size;
   uint8_t bytes[2 * sizeof(blake3_hash) + 4];
};
static struct radv_device device;
static struct vk_pipeline_cache cache = {.base.device = &device.vk};
static const blake3_hash pipeline_key = {3};

static void reject_before_allocation(const struct fixture *fixture, size_t size, size_t key_size) {
   struct blob_reader blob = {(const uint8_t *)fixture, (const uint8_t *)fixture + size, false};
   attempts = lookups = 0;
   fail_alloc = true;
   assert(!radv_pipeline_cache_object_deserialize(&cache, pipeline_key, key_size, &blob));
   assert(attempts == 0 && lookups == 0 && !live);
   fail_alloc = false;
}

int main(void) {
   struct fixture fixture = {
      .shaders = 2, .data_size = 3,
      .bytes = {[sizeof(blake3_hash)] = 1, [2 * sizeof(blake3_hash)] = 42},
   };
   const size_t key_size = sizeof(pipeline_key);
   const size_t key_header = offsetof(struct fixture, bytes);
   const size_t exact = key_header + 2 * sizeof(blake3_hash) + fixture.data_size;

   reject_before_allocation(&fixture, key_header - 1, key_size);
   reject_before_allocation(&fixture, exact, key_size - 1);
   reject_before_allocation(&fixture, key_header + sizeof(blake3_hash), key_size);
   reject_before_allocation(&fixture, exact - 1, key_size);
   reject_before_allocation(&fixture, exact + 1, key_size);

   struct blob_reader blob = {(const uint8_t *)&fixture, (const uint8_t *)&fixture + exact, false};
   struct vk_pipeline_cache_object *base =
      radv_pipeline_cache_object_deserialize(&cache, pipeline_key, key_size, &blob);
   assert(base && base->data_size == exact && blob.current == blob.end && !blob.overrun);
   struct radv_pipeline_cache_object *pipeline = container_of(base, struct radv_pipeline_cache_object, base);
   assert(pipeline->num_shaders == 2 && pipeline->data_size == 3 && ((uint8_t *)pipeline->data)[0] == 42);
   assert(shaders[0].refs == 1 && shaders[1].refs == 1);
   vk_pipeline_cache_object_unref(&device.vk, base);
   assert(!live && !shaders[0].refs && !shaders[1].refs);

   fixture.bytes[sizeof(blake3_hash)] = 2;
   blob.current = (const uint8_t *)&fixture;
   assert(!radv_pipeline_cache_object_deserialize(&cache, pipeline_key, key_size, &blob));
   assert(!live && !shaders[0].refs && !shaders[1].refs);

   for (unsigned shader_count = 0; shader_count <= 1; shader_count++) {
      struct fixture ordinary = {.shaders = shader_count};
      struct blob_reader reader = {(const uint8_t *)&ordinary,
                                   ordinary.bytes + shader_count * sizeof(blake3_hash), false};
      base = radv_pipeline_cache_object_deserialize(&cache, pipeline_key, key_size, &reader);
      assert(base && reader.current == reader.end && !reader.overrun);
      vk_pipeline_cache_object_unref(&device.vk, base);
      assert(!live && !shaders[0].refs);
   }

   puts("pipeline cache records: exact sizes, warm-cache reads and shader cleanup PASS");
}
'''

with tempfile.TemporaryDirectory(prefix='belladonna-cache-records-') as directory:
    exe = Path(directory) / 'cache-records'
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    '-x', 'c', '-', '-o', str(exe)],
                   input=adapter + source[start:end] + cases, text=True, check=True)
    subprocess.run([str(exe)], check=True)
