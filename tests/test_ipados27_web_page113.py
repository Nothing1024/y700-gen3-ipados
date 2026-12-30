# SPDX-License-Identifier: BSD-2-Clause-Patent
"""No WebKit, devices or media. Only a template and fake callbacks in local Node."""
import base64
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import unittest


HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / 'tools/tb321fu-check27-web/WebClip113.html'
CSP = ("default-src 'none'; media-src blob:; script-src 'sha256-@@SCRIPT_HASH@@'; "
       "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; object-src 'none'")


class Elements(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.tags = []
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, attrs))

    def find(self, tag):
        return [dict(a) for t, a in self.tags if t == tag]


class WebPage113(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = PAGE.read_text(encoding='utf-8')
        cls.dom = Elements(cls.page)
        cls.script, = re.findall(r'<script>(.*?)</script>', cls.page, re.S)
        cls.stub = cls.script.replace('@@B64@@', 'AAECAw==')

    def test_bundle_tokens_and_policy(self):
        self.assertEqual(sorted(re.findall(r'@@[^@]+@@', self.page)),
                         ['@@B64@@', '@@CODEC@@', '@@SCRIPT_HASH@@'])
        self.assertEqual(self.dom.find('script'), [{}])
        self.assertEqual(self.dom.find('style'), [{}])
        self.assertNotIn('@@CODEC@@', self.script)
        self.assertIn("atob('@@B64@@')", self.script)
        self.assertEqual([a for a in self.dom.find('meta') if 'http-equiv' in a],
                         [{'http-equiv': 'Content-Security-Policy', 'content': CSP}])
        self.assertLess(self.page.index(CSP), self.page.index('<style>'))
        self.assertLess(self.page.index(CSP), self.page.index('<script>'))
        key = base64.b64encode(sha256(self.stub.encode()).digest()).decode()
        for label in ('H.264', 'HEVC'):
            html = self.page.replace('@@B64@@', 'AAECAw==').replace('@@CODEC@@', label)
            html = html.replace('@@SCRIPT_HASH@@', key)
            self.assertIn(f"'sha256-{key}'", html)
            self.assertNotIn('@@', html)
            self.assertIn('<script>' + self.stub + '</script>', html)

    def test_local_single_tap_only(self):
        self.assertEqual(self.dom.find('button'), [{'id': 'play', 'type': 'button', 'disabled': None}])
        video, = self.dom.find('video')
        self.assertTrue({'playsinline', 'muted', 'disablepictureinpicture', 'disableremoteplayback'} <= video.keys())
        self.assertEqual(video['x-webkit-airplay'], 'deny')
        self.assertEqual(video['preload'], 'none')
        self.assertFalse({'controls', 'autoplay', 'loop'} & video.keys())
        self.assertIn("listen(button, 'click', playOnce)", self.script)
        self.assertIn('event.isTrusted !== true', self.script)
        self.assertEqual(self.script.count('video.play()'), 1)
        self.assertEqual(self.script.count('URL.createObjectURL('), 1)
        self.assertEqual(self.script.count('URL.revokeObjectURL('), 1)
        self.assertEqual(self.script.count('setTimeout('), 1)
        self.assertIn("new Blob([bytes], {type: 'video/mp4'})", self.script)
        self.assertEqual(re.findall(r'\b\w+\.src\s*=\s*\w+', self.script), ['video.src = url'])

    def test_no_route_or_external_context(self):
        tags = set('html head meta title style body main header h1 small button figure video span p dl div dt dd script'.split())
        for tag, attrs in self.dom.tags:
            self.assertIn(tag, tags)
            self.assertEqual(len(attrs), len(dict(attrs)))
            for name, _ in attrs:
                self.assertFalse(name.startswith('on'))
                self.assertNotIn(name, ('href', 'src', 'srcset', 'poster', 'action', 'download'))
        self.assertNotRegex(self.page, r'(?i)https?:|file:|data:|@import|\burl\(')
        self.assertNotRegex(self.script, r'(?i)\b(fetch|XMLHttpRequest|WebSocket|Worker|EventSource|navigator|'
                            r'console|localStorage|sessionStorage|indexedDB|postMessage|messageHandlers|'
                            r'location|open|eval|innerHTML|import|setInterval|requestAnimationFrame|Audio)\b')

    def test_scrolling_and_labels(self):
        self.assertIn('width=device-width', self.page)
        self.assertNotRegex(self.page, r'user-scalable|maximum-scale|overflow:\s*hidden|position:\s*fixed')
        for marker in ('prefers-color-scheme: dark', 'flex-wrap: wrap', '-apple-system-body',
                       'min-height: 44px', 'role="status"', '本地片源', '首次 playing 事件', '首次视频帧回调',
                       '媒体时钟', '回调次数', '缺测', '点按处理', '不能据此计算掉帧', '屏幕可见', '硬件解码'):
            self.assertIn(marker, self.page)

    @unittest.skipUnless(shutil.which('node'), 'Local Node is needed for fake media callbacks')
    def test_fake_callbacks_without_playback(self):
        run = subprocess.run([shutil.which('node'), str(HERE / 'web_page113_replay.js')],
                             input=self.stub, text=True, capture_output=True, timeout=10, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
