#!/usr/bin/env python3
"""Compile valid SPIR-V and exercise one explicitly selected host ICD.

Run in the Linux guest. An exclusive empty cache is created for each run;
all receipts stay under the harness directory. No GPU submissions occur.
"""
import argparse, hashlib, json, os, pathlib, subprocess, tempfile
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--icd', type=pathlib.Path, required=True)
p.add_argument('--label', default='candidate')
p.add_argument('--expect-fixed-abi', action='store_true')
p.add_argument('--allocation-failures', action='store_true', help='Test callback-owned pipeline batch allocation failures')
p.add_argument('--shader-object-allocation-failures', action='store_true', help='Test linked/unlinked shader-object callback allocation cleanup')
p.add_argument('--shader-debug-oom', action='store_true', help='Test captured shader statistics allocation with the verified calloc site')
p.add_argument('--shader-oom-pc', help='Verified calloc return PC (hex) in the exact host ICD')
p.add_argument('--shader-oom-icd-sha256', help='Required exact ICD SHA-256 for allocation injection')
p.add_argument('--uncached-shaders', action='store_true', help='Use RADV_DEBUG=nocache for shader OOM tests')
p.add_argument('--timeout', type=int, default=120, help='Maximum seconds per tool or API process')
a = p.parse_args()
if bool(a.shader_oom_pc) != bool(a.shader_oom_icd_sha256):
    p.error('--shader-oom-pc and --shader-oom-icd-sha256 must be supplied together')
if sum([bool(a.shader_oom_pc), a.allocation_failures, a.shader_object_allocation_failures]) > 1:
    p.error('choose exactly one allocation test mode')
if a.uncached_shaders and not a.shader_oom_pc:
    p.error('--uncached-shaders requires shader OOM mode')
if a.shader_debug_oom and not a.shader_oom_pc:
    p.error('--shader-debug-oom requires a verified shader OOM call site')
root = pathlib.Path(__file__).resolve().parent
out = root / ('results-' + a.label)
out.mkdir(exist_ok=False)
commands = []
def run(command, name, env=None):
    commands.append(command)
    (out/'commands.json').write_text(json.dumps(commands, indent=2))
    try:
        r = subprocess.run(command, cwd=root, env=env, text=True, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=a.timeout)
    except subprocess.TimeoutExpired as e:
        captured = e.stdout or ''
        if isinstance(captured, bytes): captured = captured.decode(errors='replace')
        (out / (name + '.log')).write_text(captured + f'\nFAIL: timeout after {a.timeout} seconds\n')
        raise SystemExit(f'{name}: timeout after {a.timeout} seconds')
    (out / (name + '.log')).write_text(r.stdout)
    print(name, 'exit', r.returncode, r.stdout[-6000:])
    (out/'commands.json').write_text(json.dumps(commands, indent=2))
    if r.returncode:
        raise SystemExit(r.returncode)
for tool in ['glslangValidator', 'spirv-val']:
    run([tool, '--version'], tool + '-version')
for source in sorted((root/'shaders').glob('*')):
    if source.suffix not in ('.vert', '.frag', '.comp'): continue
    run(['glslangValidator', '-V', '--target-env', 'vulkan1.3', str(source), '-o', str(source)+'.spv'], source.name+'-compile')
    run(['spirv-val', '--target-env', 'vulkan1.3', str(source)+'.spv'], source.name+'-validate')
program = ('shader_object_allocator_api' if a.shader_object_allocation_failures else
           (('shader_debug_oom_api' if a.shader_debug_oom else 'shader_oom_api') if a.shader_oom_pc else ('allocator_api' if a.allocation_failures else 'pipeline_api')))
if a.shader_oom_pc:
    run(['clang-18', '-std=c11', '-shared', '-fPIC', '-O1', '-Wall', '-Wextra', '-Werror',
         'fail_shader_calloc.c', '-ldl', '-o', 'fail_shader_calloc.so'], 'injector-compile')
run(['clang-18', '-std=c11', '-O1', '-g', '-Wall', '-Wextra', '-Werror', program+'.c', '-lvulkan', '-ldl', '-o', program], 'harness-compile')
cache = pathlib.Path(tempfile.mkdtemp(prefix='mesa-cache-', dir=out)).resolve()
env = os.environ.copy()
# Keep the user's global driver selection and shader cache outside the test.
env['VK_DRIVER_FILES'] = str(a.icd.resolve())
env['VK_ICD_FILENAMES'] = str(a.icd.resolve())
env['MESA_SHADER_CACHE_DIR'] = str(cache)
env['MESA_SHADER_CACHE_DISABLE'] = 'true'
# Disable disk caching to prove each first pipeline creation reaches compilation;
# the explicit VkPipelineCache still tests warm creation and serialization.
for key in ['RADV_FORCE_FAMILY', 'RADV_DEBUG', 'VK_INSTANCE_LAYERS']:
    env.pop(key, None)
manifest = json.loads(a.icd.read_text())
library = pathlib.Path(manifest['ICD']['library_path'])
if not library.is_absolute(): library = a.icd.resolve().parent / library
inputs = [root/'pipeline_api.c', root/'run_host.py', a.icd.resolve(), library.resolve(), *sorted((root/'shaders').glob('*.spv'))]
if a.allocation_failures: inputs.append(root/'allocator_api.c')
if a.shader_object_allocation_failures: inputs.append(root/'shader_object_allocator_api.c')
if a.shader_oom_pc:
    actual_sha = hashlib.sha256(library.read_bytes()).hexdigest()
    if actual_sha != a.shader_oom_icd_sha256:
        raise SystemExit('ICD SHA-256 does not match verified allocation-call disassembly')
    int(a.shader_oom_pc, 16)
    env['BELLADONNA_FAIL_CALLOC_PC'] = a.shader_oom_pc
    env['LD_PRELOAD'] = str(root/'fail_shader_calloc.so')
    if a.uncached_shaders: env['RADV_DEBUG'] = 'nocache'
    inputs.extend([root/(program+'.c'), root/'fail_shader_calloc.c', root/'fail_shader_calloc.so'])
receipt = {'shader_debug_oom':a.shader_debug_oom, 'allocation_failures':a.allocation_failures, 'shader_object_allocation_failures':a.shader_object_allocation_failures, 'icd':str(a.icd.resolve()), 'label':a.label, 'expected_relocation': 'VK_ERROR_UNKNOWN' if a.expect_fixed_abi else 'VK_SUCCESS',
           'environment': {k:env[k] for k in ['VK_DRIVER_FILES','VK_ICD_FILENAMES','MESA_SHADER_CACHE_DIR','MESA_SHADER_CACHE_DISABLE','BELLADONNA_FAIL_CALLOC_PC','LD_PRELOAD','RADV_DEBUG'] if k in env},
           'sha256':{str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in inputs},
           'gpu_execution':False}
(out/'receipt.json').write_text(json.dumps(receipt, indent=2))
command = [str(root/program), str(root/'shaders')]
if a.expect_fixed_abi: command.append('--expect-fixed-abi')
run(command, 'api-run', env)
receipt['passed'] = True
(out/'receipt.json').write_text(json.dumps(receipt, indent=2))
