# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compile the probe's own shader for a physical iPadOS or Mac control build."""
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent


def shader_header(directory, sdk, env, *, yuv_gpu=False):
    if type(yuv_gpu) is not bool:
        raise ValueError('Expected a boolean YUV shader selection')
    target = {'iphoneos': 'ios', 'macosx': 'macosx'}[sdk]
    library = Path(directory) / 'Frame27.metallib'
    subprocess.run(['xcrun', '--sdk', sdk, 'metal', '-target', f'air64-apple-{target}27.0',
                    '-std=metal3.1', *(['-DTB_FRAME_YUV_GPU=1'] if yuv_gpu else []),
                    HERE / 'Frame27.metal', '-o', library],
                   env={k: v for k, v in env.items() if k != 'SDKROOT'}, check=True, timeout=60)
    data = library.read_bytes()
    if not (256 <= len(data) <= 65536 and data.startswith(b'MTLB') and
            int.from_bytes(data[16:24], 'little') == len(data) and
            b'tb_video_vertex\0' in data and b'tb_video_fragment\0' in data):
        raise ValueError('Invalid frame shader library')
    rows = [', '.join(str(b) for b in data[i:i+16]) for i in range(0, len(data), 16)]
    header = 'static const unsigned char frameShader[] = {\n' + ',\n'.join(rows) + '\n};\n'
    if yuv_gpu:
        header = '#define TB_FRAME_SHADER_YUV_GPU 1\n' + header
    path = Path(directory) / 'TbFrameShader27.h'
    path.write_text(header, 'ascii')
    return path
