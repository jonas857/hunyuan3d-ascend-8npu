#!/usr/bin/env python3
"""NPU-independent release checks for the public repository."""
import ast
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


class IdParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if 'id' in values:
            self.ids.append(values['id'])


required = [
    'README.md', 'LICENSE', 'NOTICE.md',
    'service/supervisor.py', 'service/worker_npu.py', 'service/router.py',
    'webui/server.py', 'webui/static/index.html', 'webui/static/vendor/LICENSE',
    'systemd/hunyuan3d.service.template', 'systemd/webui-workbench@.service.template',
    'scripts/prepare_upstream.sh', 'scripts/install_cann.sh',
    'scripts/install_python_deps.sh', 'scripts/download_models.sh',
    'scripts/compile_and_verify.sh', 'scripts/install_services.sh',
    'tools/dual8_acceptance.py', 'tools/verify_weights.py', 'tools/reconcile_jobs.py',
    'tests/webui_state_smoke.py',
    'docs/INSTALL.md', 'docs/API.md', 'docs/BENCHMARKS.md', 'docs/TROUBLESHOOTING.md',
    'benchmarks/raw/smoke-summary.json', 'benchmarks/raw/stress-8mv-summary.json',
]
for path in required:
    assert (ROOT / path).is_file(), f'missing {path}'

for path in ROOT.rglob('*.py'):
    ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
print('PYTHON_AST_OK')

html = read('webui/static/index.html')
parser = IdParser()
parser.feed(html)
assert len(parser.ids) == len(set(parser.ids)), 'duplicate HTML ids'
refs = set(re.findall(r"\$\('([A-Za-z0-9_-]+)'\)", html))
assert not refs - set(parser.ids), f'missing HTML ids: {sorted(refs - set(parser.ids))}'
assert 'const SAMPLES = [];' in html, 'public sample images must be opt-in'
assert 'id="mvBatchInput" accept="image/*" multiple' in html
assert 'id="downloadBtn" download>⬇️ 下载 STL 模型' in html
assert 'id="downloadGlbBtn" download' in html
print('HTML_HOOKS_OK')

node = shutil.which('node')
if node:
    script = re.search(r'<script type="module">([\s\S]*?)</script>', html).group(1)
    subprocess.run([node, '--input-type=module', '--check'], input=script.encode('utf-8'), check=True)
    print('JAVASCRIPT_SYNTAX_OK')
else:
    print('JAVASCRIPT_SYNTAX_SKIPPED node-not-found')

for path in ('service/supervisor.py', 'service/worker_npu.py', 'service/router.py', 'webui/server.py', 'tools/dual8_acceptance.py'):
    assert 'HUNYUAN3D_HOME' in read(path), f'configurable base missing in {path}'
for path in ('systemd/hunyuan3d.service.template', 'systemd/webui-workbench@.service.template'):
    text = read(path)
    assert '__BASE__' in text
    if path.endswith('hunyuan3d.service.template'):
        assert 'Environment=DUAL_ROLE=1' in text
    assert '/data0/' not in text
print('CONFIGURABLE_RUNTIME_OK')

summary = json.loads(read('benchmarks/raw/stress-8mv-summary.json'))
assert summary['requests'] == 8 and summary['successes'] == 8 and not summary['failures']
assert summary['all_eight_cards_used'] is True
assert summary['max_observed_busy_workers'] == 8
assert summary['unique_workers'] == list(range(1, 9))
assert summary['unique_npus'] == list(range(8))
assert abs(summary['wall_seconds'] - 157.253) < 1e-6
assert abs(summary['throughput_models_per_hour'] - 183.14) < 1e-6
assert len(summary['results']) == 8
assert all(item['download']['valid'] and item['download']['triangles'] == 20000 for item in summary['results'])
smoke = json.loads(read('benchmarks/raw/smoke-summary.json'))
assert smoke['single']['download']['valid'] and smoke['multiview']['download']['valid']
print('BENCHMARK_EVIDENCE_OK')

secret_patterns = {
    'private-key': re.compile(r'BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY'),
    'github-token': re.compile(r'gh[oprsu]_[A-Za-z0-9]{20,}'),
    'aws-key': re.compile(r'AKIA[0-9A-Z]{16}'),
    'internal-host': re.compile(r'192\.168\.132\.147|\brz147\b'),
}
for path in ROOT.rglob('*'):
    if not path.is_file() or '.git' in path.parts:
        continue
    if path.suffix.lower() in {'.safetensors', '.ckpt', '.glb', '.stl', '.png', '.jpg', '.jpeg', '.webp', '.bmp'}:
        raise AssertionError(f'user/model binary must not be published: {path.relative_to(ROOT)}')
    if path.stat().st_size > 2 * 1024 * 1024:
        raise AssertionError(f'unexpected large file: {path.relative_to(ROOT)}')
    if path.suffix.lower() in {'.py', '.sh', '.md', '.json', '.html', '.js', '.svg', '.txt', '.yml', '.yaml', '.template', '.gitignore', '.gitattributes'} or path.name in {'LICENSE', 'NOTICE'}:
        text = path.read_text(encoding='utf-8')
        for name, pattern in secret_patterns.items():
            assert not pattern.search(text), f'{name} found in {path.relative_to(ROOT)}'
print('PUBLICATION_SAFETY_OK')
print('ALL_STATIC_CHECKS_PASSED')
