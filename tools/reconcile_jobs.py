#!/usr/bin/env python3
"""Reconcile stale WebUI jobs with verified worker outputs, without regenerating."""
import argparse
import fcntl
import hashlib
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(os.environ.get('HUNYUAN3D_HOME', '/opt/hunyuan3d-ascend-8npu'))
JOBS_FILE = BASE / 'webui' / 'jobs.json'
LOCK_FILE = BASE / 'webui' / 'jobs.lock'


def main(apply):
    with LOCK_FILE.open('a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        jobs = json.loads(JOBS_FILE.read_text(encoding='utf-8'))
        by_seed = {}
        for path in (BASE / 'outputs/service').glob('worker-*/*.json'):
            try:
                report = json.loads(path.read_text(encoding='utf-8'))
                by_seed.setdefault(report.get('seed'), []).append((path, report))
            except Exception:
                continue

        changed = []
        unresolved = []
        for job in jobs:
            if job.get('status') not in ('queued', 'running'):
                continue
            seed = job.get('seed')
            created = float(job.get('created_at') or 0)
            matches = [item for item in by_seed.get(seed, [])
                       if item[0].stat().st_mtime + 1 >= created]
            if len(matches) != 1:
                unresolved.append({'id': job.get('id'), 'seed': seed, 'matches': len(matches)})
                continue
            report_path, report = matches[0]
            glb_path = Path(report.get('output_path') or '')
            if not glb_path.is_file():
                unresolved.append({'id': job.get('id'), 'seed': seed, 'error': 'GLB missing'})
                continue
            digest = hashlib.sha256(glb_path.read_bytes()).hexdigest()
            if digest != report.get('sha256'):
                unresolved.append({'id': job.get('id'), 'seed': seed, 'error': 'SHA256 mismatch'})
                continue
            finished = report_path.stat().st_mtime
            job.update({
                'status': 'done',
                'finished_at': finished,
                'updated_at': time.time(),
                'glb_path': str(glb_path),
                'triangles': report.get('triangles'),
                'elapsed_seconds': report.get('elapsed_seconds'),
                'worker_id': report.get('worker_id'),
                'sha256': digest,
            })
            job.pop('retrying', None)
            changed.append({
                'id': job.get('id'), 'asset_id': report.get('asset_id'),
                'worker_id': report.get('worker_id'), 'npu_id': report.get('npu_id'),
                'elapsed_seconds': report.get('elapsed_seconds'), 'sha256': digest,
            })

        for item in changed:
            print('RECONCILE', json.dumps(item, ensure_ascii=False))
        for item in unresolved:
            print('UNRESOLVED', json.dumps(item, ensure_ascii=False))
        print('SUMMARY', json.dumps({
            'reconciled': len(changed), 'unresolved': len(unresolved), 'apply': apply,
        }, ensure_ascii=False))

        if apply and changed:
            backup_dir = BASE / 'backups' / f'job-reconcile-{datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")}'
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup = backup_dir / 'jobs.before.json'
            backup.write_text(JOBS_FILE.read_text(encoding='utf-8'), encoding='utf-8')
            tmp = JOBS_FILE.with_name(f'.jobs.reconcile.{uuid.uuid4().hex}.tmp')
            try:
                tmp.write_text(json.dumps(jobs, ensure_ascii=False), encoding='utf-8')
                os.replace(tmp, JOBS_FILE)
            finally:
                tmp.unlink(missing_ok=True)
            print('BACKUP', backup)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true', help='write reconciled states; default is dry-run')
    args = parser.parse_args()
    main(args.apply)
