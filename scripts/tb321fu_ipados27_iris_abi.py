# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Keep the iPadOS Iris caller on the SMMU ABI supplied by libAdreno740."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import shlex
import tempfile


# ArmSmmu4KLiveResult changed size across the two local UniXNU versions.
# Trace what Clang read instead of inferring the ABI from the output path.
HEADERS = ('ArmSmmu4K.h', 'ArmSmmu4KContext.h', 'ArmSmmu4KProgram.h', 'ArmSmmu4KLive.h')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class LiveKit:
    def __init__(self, core):
        core_p = Path(core).resolve()
        alt = core_p.parent / 'ArmSmmu4K-kernel'
        if (alt / 'ArmSmmu4KLive.c').is_file():
            self.include = alt.resolve()
        elif (core_p / 'ArmSmmu4KLive.c').is_file():
            self.include = core_p
        else:
            self.include = (core_p / 'kits/ArmSmmu4K').resolve()
        self.live = (self.include / 'ArmSmmu4KLive.c').resolve()
        self.headers, self.source = self._snapshot()
        self.traced = None
        self.bound = None

    def _snapshot(self):
        paths = [self.include / name for name in HEADERS]
        if not all(p.is_file() and p.stat().st_size for p in paths):
            raise SystemExit('Missing ArmSmmu4K live headers for the GPU provider')
        if not self.live.is_file() or not self.live.stat().st_size:
            raise SystemExit('Missing ArmSmmu4K live implementation')
        return {p.name: digest(p) for p in paths}, digest(self.live)

    def _unchanged(self):
        if self._snapshot() != (self.headers, self.source):
            raise SystemExit('ArmSmmu4K live source or headers changed during the build')

    @contextmanager
    def trace(self):
        """Check the actual dependency set of the provider or its Iris caller."""
        self.traced = None
        with tempfile.TemporaryDirectory(prefix='tb321fu-smmu-') as folder:
            deps = Path(folder).resolve() / 'actual.d'
            yield ['-MD', '-MF', str(deps), '-MT', 'smmu']
            if not deps.is_file():
                raise SystemExit('No compiler dependency list for ArmSmmu4K headers')
            # Clang emits a Make dependency rule. Quotes are literal in its paths.
            parser = shlex.shlex(deps.read_text().replace('\\\n', ' ').replace('$$', '$'), posix=True)
            parser.whitespace_split = True
            parser.commenters = parser.quotes = ''
            words = list(parser)
            found = {Path(word).resolve() for word in words[1:] if Path(word).name in HEADERS}
            if words[:1] != ['smmu:'] or found != {(self.include / k).resolve() for k in HEADERS}:
                raise SystemExit('Compiler selected different ArmSmmu4K live headers')
            self._unchanged()
            # Apple Clang can put SDKSettings.json before the actual input.
            sources = {Path(word).resolve() for word in words[1:]
                       if Path(word).name in ('ArmSmmu4KLive.c', 'IrisMmu.c')}
            if len(sources) != 1:
                raise SystemExit('Missing or ambiguous SMMU translation unit in compiler trace')
            self.traced = sources.pop()

    def _report(self, archive):
        self._unchanged()
        record = dict(headers=self.headers, implementation_sha256=self.source,
                      gpu_archive_sha256=digest(archive))
        data = (json.dumps(record, indent=2, sort_keys=True) + '\n').encode()
        return data, (record['gpu_archive_sha256'], hashlib.sha256(data).hexdigest())

    def publish(self, archive):
        if self.traced != self.live:
            raise SystemExit('Missing GPU provider header trace')
        self.traced = None
        raw, _ = self._report(archive)
        report = archive.with_name('iris-smmu-abi.json')
        with tempfile.TemporaryDirectory(dir=archive.parent) as folder:
            staged = Path(folder) / report.name
            staged.write_bytes(raw)
            staged.replace(report)
        return report

    def verify(self, archive, *, compiled=False):
        if compiled:
            if self.bound is None or not self.traced or self.traced.name != 'IrisMmu.c':
                raise SystemExit('Missing Iris precheck or caller header trace')
        else:
            self.traced = None
        report = archive.with_name('iris-smmu-abi.json')
        raw, pair = self._report(archive)
        if not report.is_file() or report.read_bytes() != raw:
            raise SystemExit('Rebuild libAdreno740 with the matching ArmSmmu4K live headers')
        if self.bound is not None and pair != self.bound:
            raise SystemExit('GPU provider changed during the Iris build')
        self.bound = pair
        return report
