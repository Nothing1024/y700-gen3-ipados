# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The video caller and the live SMMU provider must see the same headers."""
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
HELPER = SCRIPTS / 'tb321fu_ipados27_iris_abi.py'
NAMES = ('ArmSmmu4K.h', 'ArmSmmu4KContext.h', 'ArmSmmu4KProgram.h', 'ArmSmmu4KLive.h')


class IrisAbi165(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='iris abi 路径 ')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.core = self.base / 'refs/UniXNU'
        self.headers = self.core / 'kits/ArmSmmu4K'
        self.other = self.base / 'refs-shadow/UniXNU/kits/ArmSmmu4K'
        for root in (self.headers, self.other):
            root.mkdir(parents=True)
            for i, name in enumerate(NAMES):
                text = '#include "' + NAMES[i - 1] + '"\n' if i else 'typedef int value_type;\n'
                (root / name).write_text(text)
        self.implementation = self.headers / 'ArmSmmu4KLive.c'
        self.caller = self.base / 'IrisMmu.c'
        for source in (self.caller, self.implementation):
            source.write_text('#include "ArmSmmu4KLive.h"\nvalue_type data;\n')
        self.archive = self.base / 'libAdreno740.a'
        self.archive.write_bytes(b'host fixture')
        self.Kit = runpy.run_path(str(HELPER))['LiveKit']

    def test_actual_include_trace_accepts_spaces_and_the_matching_provider(self):
        kit = self.Kit(self.core)
        self.assertEqual(kit.include, self.headers)
        self.compile(kit, self.headers)
        manifest = kit.publish(self.archive)
        self.assertEqual(manifest, self.Kit(self.core).verify(self.archive))
        doc = json.loads(manifest.read_bytes())
        self.assertEqual(set(doc['headers']), set(NAMES))
        for name in NAMES:
            self.assertEqual(doc['headers'][name], hashlib.sha256((self.headers / name).read_bytes()).hexdigest())
        self.assertNotIn(str(self.base), manifest.read_text())

    def compile(self, kit, include, *, caller=False):
        src = self.caller if caller else self.implementation
        with kit.trace() as flags:
            subprocess.run(['clang', '-c', str(src), '-o', str(self.base / 'client.o'),
                            '-I', str(include), *flags], check=True)

    def test_shadow_copy_with_the_same_contents_is_not_the_provider(self):
        with self.assertRaisesRegex(SystemExit, 'header'):
            self.compile(self.Kit(self.core), self.other, caller=True)

    def test_missing_dependency_output_and_partial_header_chain(self):
        kit = self.Kit(self.core)
        with self.assertRaisesRegex(SystemExit, 'header'):
            with kit.trace():
                pass
        (self.headers / NAMES[-1]).write_text('typedef int value_type;\n')
        with self.assertRaisesRegex(SystemExit, 'header'):
            self.compile(self.Kit(self.core), self.headers)

    def test_missing_kit_never_falls_back_to_another_core(self):
        (self.headers / NAMES[-1]).unlink()
        with self.assertRaisesRegex(SystemExit, 'header'):
            self.Kit(self.core)

    def test_header_change_rejected_before_publish_and_after_reopening(self):
        kit = self.Kit(self.core)
        self.compile(kit, self.headers)
        kit.publish(self.archive)
        (self.headers / NAMES[1]).write_text('// changed\n')
        for call in (kit.publish, kit.verify, self.Kit(self.core).verify):
            with self.subTest(name=call.__name__), self.assertRaises(SystemExit):
                call(self.archive)

    def test_missing_replaced_or_edited_manifest_cannot_validate(self):
        kit = self.Kit(self.core)
        with self.assertRaises(SystemExit):
            kit.verify(self.archive)
        self.compile(kit, self.headers)
        p = kit.publish(self.archive)
        original = p.read_bytes()
        for invalid in [b'{}', b'{', original + b'junk', original.replace(b'ArmSmmu4K.h', b'other')]:
            p.write_bytes(invalid)
            with self.subTest(raw=invalid[:4]), self.assertRaises(SystemExit):
                kit.verify(self.archive)
        p.write_bytes(original)
        self.archive.write_bytes(b'replaced archive')
        with self.assertRaises(SystemExit):
            kit.verify(self.archive)

    def test_missing_translation_unit_cannot_publish_or_finish(self):
        provider = self.Kit(self.core)
        with self.assertRaisesRegex(SystemExit, 'trace'):
            provider.publish(self.archive)
        self.compile(provider, self.headers)
        provider.publish(self.archive)
        consumer = self.Kit(self.core)
        consumer.verify(self.archive)
        with self.assertRaisesRegex(SystemExit, 'trace'):
            consumer.verify(self.archive, compiled=True)
        self.compile(consumer, self.headers, caller=True)
        consumer.verify(self.archive, compiled=True)
        with self.assertRaisesRegex(SystemExit, 'header'):
            self.compile(consumer, self.other, caller=True)
        with self.assertRaisesRegex(SystemExit, 'trace'):
            consumer.verify(self.archive, compiled=True)

    def test_consumer_rejects_a_replaced_library_even_with_its_own_matching_report(self):
        provider = self.Kit(self.core)
        self.compile(provider, self.headers)
        provider.publish(self.archive)
        consumer = self.Kit(self.core)
        consumer.verify(self.archive)
        self.compile(consumer, self.headers, caller=True)
        self.archive.write_bytes(b'different library')
        self.compile(provider, self.headers)
        provider.publish(self.archive)
        self.Kit(self.core).verify(self.archive)
        with self.assertRaisesRegex(SystemExit, 'changed'):
            consumer.verify(self.archive, compiled=True)

    def test_stale_implementation_rejects_a_valid_old_pair(self):
        provider = self.Kit(self.core)
        self.compile(provider, self.headers)
        provider.publish(self.archive)
        self.implementation.write_bytes(b'/* changed */\n')
        with self.assertRaises(SystemExit):
            self.Kit(self.core).verify(self.archive)
        with self.assertRaises(SystemExit):
            provider.publish(self.archive)

    def test_caller_trace_cannot_publish_and_provider_trace_cannot_finish(self):
        provider = self.Kit(self.core)
        self.compile(provider, self.headers, caller=True)
        with self.assertRaisesRegex(SystemExit, 'trace'):
            provider.publish(self.archive)
        self.compile(provider, self.headers)
        provider.publish(self.archive)
        consumer = self.Kit(self.core)
        consumer.verify(self.archive)
        self.compile(consumer, self.headers)
        with self.assertRaisesRegex(SystemExit, 'trace'):
            consumer.verify(self.archive, compiled=True)

    def test_a_provider_trace_cannot_be_reused_for_another_library(self):
        provider = self.Kit(self.core)
        self.compile(provider, self.headers)
        manifest = provider.publish(self.archive)
        initial = manifest.read_bytes()
        self.archive.write_bytes(b'different library')
        with self.assertRaisesRegex(SystemExit, 'trace'):
            provider.publish(self.archive)
        self.assertEqual(initial, manifest.read_bytes())

    def test_stale_make_targets_are_filtered_for_the_dependency_trace(self):
        # The imported command builders execute a complete kernel build at
        # module scope. Extract only their recipe helpers for this test.
        import ast
        import re
        import sys
        root = self.base
        recipe = root / 'compile.json'
        def function(name, script):
            tree = ast.parse((SCRIPTS / ('build-tb321fu-' + script + '.py')).read_text())
            node, = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == name]
            env = dict(globals(), re=re, sys=sys, ROOT=root, KITS=root, DRIVERS=root)
            exec(compile(ast.Module(body=[node], type_ignores=[]), name, 'exec'), env)
            return env[name]
        gpu = function('compile_from_record', 'adreno750')
        iris = function('record_command', 'ipados27')
        args = ['clang', '-MD', '-MT', 'stale', '-MQ', 'a b', '-MF', 'old.d',
                '-c', 'old.c', '-o', 'old.o']
        recipe.write_text(json.dumps(dict(file='old.c', directory=str(root), arguments=args)))
        kit = self.Kit(self.core)
        with kit.trace() as flags:
            gpu(recipe, self.implementation, root / 'gpu.o', flags)
        kit.publish(self.archive)
        caller = self.Kit(self.core)
        caller.verify(self.archive)
        with caller.trace() as flags:
            cmd, cwd = iris(recipe, self.caller, root / 'iris.o', ['-I', str(self.headers)] + flags)
            subprocess.run(cmd, cwd=cwd, check=True)
        caller.verify(self.archive, compiled=True)
        self.assertFalse((root / 'old.d').exists())
        self.assertFalse((root / 'old.o').exists())

    def test_precheck_is_required_before_compiling(self):
        provider = self.Kit(self.core)
        self.compile(provider, self.headers)
        provider.publish(self.archive)
        consumer = self.Kit(self.core)
        self.compile(consumer, self.headers, caller=True)
        with self.assertRaises(SystemExit):
            consumer.verify(self.archive, compiled=True)
        consumer.verify(self.archive)
        with self.assertRaisesRegex(SystemExit, 'trace'):
            consumer.verify(self.archive, compiled=True)

    def test_make_paths_with_literal_quotes_dollar_and_hash(self):
        core = self.base / "driver's $1 #目录"
        self.core.rename(core)
        self.implementation = core / self.implementation.relative_to(self.core)
        provider = self.Kit(core)
        self.compile(provider, provider.include)
        provider.publish(self.archive)
        consumer = self.Kit(core)
        consumer.verify(self.archive)
        self.compile(consumer, consumer.include, caller=True)
        consumer.verify(self.archive, compiled=True)

    def test_consumer_uses_provider_not_output_parents(self):
        gpu = (SCRIPTS / 'build-tb321fu-adreno750.py').read_text()
        iris = (SCRIPTS / 'build-tb321fu-ipados27.py').read_text()
        self.assertNotIn('ARM_SMMU_INC = next(', iris)
        self.assertIn('LiveKit(UNIXNU_CORE)', gpu)
        self.assertIn('LiveKit(WORKSPACE / \'refs/UniXNU\')', iris)
        self.assertIn('ARM_SMMU_INC = iris_kit.include', iris)
        self.assertLess(gpu.index('with smmu.trace()'), gpu.index('smmu.publish(archive)'))
        self.assertLess(gpu.index('subprocess.run(["ranlib"'), gpu.index('smmu.publish(archive)'))
        self.assertLess(iris.index('iris_kit.verify('), iris.index('with iris_kit.trace()'))
        self.assertGreater(iris.rindex('iris_kit.verify('), iris.index('with iris_kit.trace()'))
        self.assertIn('iris_kit.verify(gpu_provider, compiled=True)', iris)
        self.assertIn('iris_abi_report,', iris[iris.index('source_paths = display_sources'):])
        self.assertGreater(iris.rindex('iris_kit.verify('), iris.index('gpu_archive_sha256=sha('))
        self.assertLess(iris.rindex('iris_kit.verify('), iris.index("(OUT / 'build-report.json').write_text"))
        self.assertIn('iris_kit.bound', iris)
        for path in (gpu, iris):
            compile(path, 'builder', 'exec')


if __name__ == '__main__':
    unittest.main()
