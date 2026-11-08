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
p.add_argument('--timeout', type=int, default=120, help='Maximum seconds per tool or API process')
a = p.parse_args()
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
    if source.suffix not in ('.vert', '.frag'): continue
    run(['glslangValidator', '-V', '--target-env', 'vulkan1.3', str(source), '-o', str(source)+'.spv'], source.name+'-compile')
    run(['spirv-val', '--target-env', 'vulkan1.3', str(source)+'.spv'], source.name+'-validate')
run(['clang-18', '-std=c11', '-O1', '-g', '-Wall', '-Wextra', '-Werror', 'pipeline_api.c', '-lvulkan', '-o', 'pipeline_api'], 'harness-compile')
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
receipt = {'icd':str(a.icd.resolve()), 'label':a.label, 'expected_relocation': 'VK_ERROR_UNKNOWN' if a.expect_fixed_abi else 'VK_SUCCESS',
           'environment': {k:env[k] for k in ['VK_DRIVER_FILES','VK_ICD_FILENAMES','MESA_SHADER_CACHE_DIR','MESA_SHADER_CACHE_DISABLE']},
           'sha256':{str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in inputs},
           'gpu_execution':False}
(out/'receipt.json').write_text(json.dumps(receipt, indent=2))
command = [str(root/'pipeline_api'), str(root/'shaders')]
if a.expect_fixed_abi: command.append('--expect-fixed-abi')
run(command, 'api-run', env)
receipt['passed'] = True
(out/'receipt.json').write_text(json.dumps(receipt, indent=2))
