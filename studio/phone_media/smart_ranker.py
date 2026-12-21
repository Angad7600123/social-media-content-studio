"""Local SigLIP 2 visual embeddings and automatic Keep/Unwanted preference ranking.

Runs 100% offline using onnxruntime + OpenCV + NumPy. Learns directly from the
user's Keep/Protect/Mark unwanted decisions in catalogue.sqlite without requiring
manual tags, and never deletes or uploads phone media.
"""
import json
import os
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

import cv2
import numpy as np

MODEL_ID = 'onnx-community/siglip2-base-patch16-224-ONNX:quantized'
DEFAULT_MODEL_SUBDIR = 'siglip2-base-patch16-224'
FOLDERS = ('Camera', 'Screenshots', 'Downloads', 'Messaging', 'Other', 'Selected')
META_SCALE = 0.25

_session_lock = threading.Lock()
_cached_session = {}


def model_dir(phone_root):
    override = os.environ.get('PHONE_MEDIA_EMBED_MODEL_DIR')
    if override:
        return Path(override).resolve()
    return (Path(phone_root).resolve() / 'Metadata' / 'Models' / DEFAULT_MODEL_SUBDIR)


def model_available(phone_root):
    folder = model_dir(phone_root)
    return ((folder / 'onnx' / 'vision_model_quantized.onnx').is_file()
            and (folder / 'preprocessor_config.json').is_file())


def _load_session(phone_root):
    folder = model_dir(phone_root)
    key = str(folder)
    with _session_lock:
        if key in _cached_session:
            return _cached_session[key]
        onnx_path = folder / 'onnx' / 'vision_model_quantized.onnx'
        cfg_path = folder / 'preprocessor_config.json'
        if not onnx_path.is_file() or not cfg_path.is_file():
            raise FileNotFoundError(
                'SigLIP 2 ONNX model files are missing under ' + str(folder))
        import onnxruntime as ort
        cfg = json.loads(cfg_path.read_text(encoding='utf-8'))
        options = ort.SessionOptions()
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess = ort.InferenceSession(
            str(onnx_path),
            sess_options=options,
            providers=['CPUExecutionProvider'],
        )
        input_name = sess.get_inputs()[0].name
        # Prefer pooler_output when present, else last output (mean-pooled if 3D).
        output_names = [o.name for o in sess.get_outputs()]
        pool_idx = output_names.index('pooler_output') if 'pooler_output' in output_names else 0
        size_cfg = cfg.get('size') or {}
        height = int(size_cfg.get('height') or size_cfg.get('shortest_edge') or 224)
        width = int(size_cfg.get('width') or size_cfg.get('shortest_edge') or 224)
        mean = np.array(cfg.get('image_mean') or [0.5, 0.5, 0.5], dtype=np.float32).reshape(1, 1, 3)
        std = np.array(cfg.get('image_std') or [0.5, 0.5, 0.5], dtype=np.float32).reshape(1, 1, 3)
        rescale = float(cfg.get('rescale_factor') if cfg.get('rescale_factor') is not None else 1.0 / 255.0)
        bundle = {
            'session': sess,
            'input_name': input_name,
            'pool_idx': pool_idx,
            'height': height,
            'width': width,
            'mean': mean,
            'std': std,
            'rescale': rescale,
        }
        _cached_session[key] = bundle
        return bundle


def _preprocess_image(path, cfg):
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError('Unable to decode preview image')
    image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    h, w = image.shape[:2]
    th, tw = cfg['height'], cfg['width']
    interp = cv2.INTER_AREA if (h > th or w > tw) else cv2.INTER_LINEAR
    resized = cv2.resize(image, (tw, th), interpolation=interp).astype(np.float32)
    normalized = (resized * cfg['rescale'] - cfg['mean']) / cfg['std']
    return np.transpose(normalized, (2, 0, 1))[np.newaxis, ...].astype(np.float32)


def embed_paths(paths, phone_root):
    """Return a single L2-normalized float32 vector averaging one or more preview JPEGs."""
    cfg = _load_session(phone_root)
    cache_root = (Path(phone_root).resolve() / '.Temporary' / 'Previews').resolve()
    vectors = []
    for raw_path in paths:
        p = Path(raw_path)
        if p.is_symlink():
            continue
        resolved = p.resolve()
        if not resolved.is_relative_to(cache_root) or not resolved.is_file():
            continue
        tensor = _preprocess_image(resolved, cfg)
        out = cfg['session'].run(None, {cfg['input_name']: tensor})[cfg['pool_idx']]
        vec = np.asarray(out, dtype=np.float32)
        if vec.ndim == 3:
            vec = vec.mean(axis=1)
        vec = vec.reshape(-1)
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vectors.append(vec / norm)
    if not vectors:
        raise ValueError('No readable preview images')
    avg = np.mean(np.stack(vectors, axis=0), axis=0).astype(np.float32)
    norm = float(np.linalg.norm(avg))
    if norm <= 0:
        raise ValueError('Degenerate embedding vector')
    return avg / norm


class SmartRanker:
    def __init__(self, phone_root, catalogue):
        self.phone_root = Path(phone_root).resolve()
        self.catalogue = catalogue
        self.path = self.phone_root / 'Metadata' / 'smart-ranker.sqlite'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS embeddings (
                device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                revision TEXT NOT NULL, model TEXT NOT NULL,
                dim INTEGER NOT NULL, vector BLOB NOT NULL,
                sample_time REAL NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(device, volume, media_id, revision, model)
            )''')

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def embed_missing(self, limit=25, model_id=MODEL_ID):
        """Embed up to `limit` available catalogue items that have cached previews."""
        if not model_available(self.phone_root):
            raise FileNotFoundError('SigLIP 2 model is not installed in Metadata/Models')
        with self.catalogue.connect() as db:
            assets = [dict(r) for r in db.execute('''
                SELECT a.device, a.volume, a.media_id, a.revision
                FROM assets a
                WHERE a.available = 1
                  AND EXISTS (
                      SELECT 1 FROM frames f
                      WHERE f.device = a.device AND f.volume = a.volume
                        AND f.media_id = a.media_id AND f.revision = a.revision
                  )
                ORDER BY a.captured DESC, a.device, a.volume, a.media_id
            ''')]
        with closing(self._connect()) as db:
            have = {
                (r['device'], r['volume'], r['media_id'], r['revision'])
                for r in db.execute(
                    'SELECT device, volume, media_id, revision FROM embeddings WHERE model=?',
                    (model_id,),
                )
            }
        todo = [
            a for a in assets
            if (a['device'], a['volume'], a['media_id'], a['revision']) not in have
        ][:max(1, min(int(limit), 500))]
        embedded = 0
        failed = 0
        t0 = time.perf_counter()
        with closing(self._connect()) as db, db:
            for item in todo:
                frames = self.catalogue.frames(item['device'], item['volume'], item['media_id'])
                if not frames:
                    continue
                chosen = frames[:3]
                try:
                    vec = embed_paths([f['path'] for f in chosen], self.phone_root)
                except (OSError, ValueError):
                    failed += 1
                    continue
                db.execute('''INSERT OR REPLACE INTO embeddings
                    (device, volume, media_id, revision, model, dim, vector, sample_time)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)''', (
                    item['device'], item['volume'], item['media_id'], item['revision'],
                    model_id, int(vec.shape[0]), vec.tobytes(), float(chosen[0]['sample_time']),
                ))
                embedded += 1
        elapsed = time.perf_counter() - t0
        remaining = max(0, len(assets) - len(have) - embedded)
        return {
            'embedded': embedded,
            'failed': failed,
            'remaining': remaining,
            'total_with_frames': len(assets),
            'elapsed_seconds': round(elapsed, 2),
        }

    def _load_all_items(self, model_id=MODEL_ID, folder=None):
        with self.catalogue.connect() as db:
            rows = [dict(r) for r in db.execute('''
                SELECT a.device, a.volume, a.media_id, a.revision, a.folder, a.name,
                       a.captured, a.size, a.protected,
                       COALESCE(n.review, 'pending') AS review,
                       COALESCE(d.mime, '') AS mime,
                       d.duration
                FROM assets a
                LEFT JOIN notes n ON a.device=n.device AND a.volume=n.volume AND a.media_id=n.media_id
                LEFT JOIN asset_details d ON a.device=d.device AND a.volume=d.volume
                  AND a.media_id=d.media_id AND a.revision=d.revision
                WHERE a.available = 1
            ''')]
        with closing(self._connect()) as db:
            embs = {}
            for r in db.execute(
                'SELECT device, volume, media_id, revision, dim, vector, sample_time '
                'FROM embeddings WHERE model=?',
                (model_id,),
            ):
                vec = np.frombuffer(r['vector'], dtype=np.float32)
                if vec.shape[0] == r['dim']:
                    embs[(r['device'], r['volume'], r['media_id'], r['revision'])] = (
                        vec, float(r['sample_time'])
                    )
        items = []
        for row in rows:
            if folder and row['folder'] != folder:
                continue
            key = (row['device'], row['volume'], row['media_id'], row['revision'])
            entry = embs.get(key)
            if entry is not None:
                row['vec'], row['sample_time'] = entry
            else:
                row['vec'], row['sample_time'] = None, None
            items.append(row)
        return items, rows, embs

    @staticmethod
    def _meta_vector(item):
        vals = [1.0 if item['folder'] == f else 0.0 for f in FOLDERS]
        vals.append(1.0 if (item.get('mime') or '').startswith('video/') else 0.0)
        return np.array(vals, dtype=np.float32) * META_SCALE

    @staticmethod
    def _build_features(items):
        return np.stack([
            np.concatenate([it['vec'], SmartRanker._meta_vector(it)], axis=0)
            for it in items
        ], axis=0).astype(np.float64)

    @staticmethod
    def _fit_logistic(X, y, l2=1.0, steps=120):
        """Class-balanced L2-regularized logistic regression via pure NumPy Adam."""
        n, d = X.shape
        pos = max(1.0, float((y == 1).sum()))
        neg = max(1.0, float((y == 0).sum()))
        sw = np.where(y == 1, n / (2.0 * pos), n / (2.0 * neg))
        w = np.zeros(d, dtype=np.float64)
        b = 0.0
        mw = np.zeros(d, dtype=np.float64)
        vw = np.zeros(d, dtype=np.float64)
        mb = 0.0
        vb = 0.0
        lr = 0.15
        for t in range(1, steps + 1):
            z = np.clip(X @ w + b, -30.0, 30.0)
            p = 1.0 / (1.0 + np.exp(-z))
            err = (p - y) * sw
            gw = (X.T @ err) / n + (l2 / n) * w
            gb = float(err.mean())
            mw = 0.9 * mw + 0.1 * gw
            vw = 0.999 * vw + 0.001 * (gw * gw)
            mb = 0.9 * mb + 0.1 * gb
            vb = 0.999 * vb + 0.001 * (gb * gb)
            mwh = mw / (1.0 - 0.9 ** t)
            vwh = vw / (1.0 - 0.999 ** t)
            mbh = mb / (1.0 - 0.9 ** t)
            vbh = vb / (1.0 - 0.999 ** t)
            w -= lr * mwh / (np.sqrt(vwh) + 1e-8)
            b -= lr * mbh / (np.sqrt(vbh) + 1e-8)
        return w, b

    @staticmethod
    def _estimate_cv_accuracy(X, y):
        """Stratified K-fold accuracy (up to 5 folds) for honest feedback signal."""
        pos_idx = np.where(y == 1)[0]
        neg_idx = np.where(y == 0)[0]
        folds = min(5, len(pos_idx), len(neg_idx))
        if folds < 2:
            return None
        correct = 0
        total = 0
        for k in range(folds):
            val_pos = pos_idx[k::folds]
            val_neg = neg_idx[k::folds]
            val_mask = np.zeros(len(y), dtype=bool)
            val_mask[val_pos] = True
            val_mask[val_neg] = True
            tr_mask = ~val_mask
            if tr_mask.sum() < 2 or val_mask.sum() == 0:
                continue
            w, b = SmartRanker._fit_logistic(X[tr_mask], y[tr_mask], l2=1.0, steps=80)
            preds = (X[val_mask] @ w + b >= 0.0).astype(np.float64)
            correct += int((preds == y[val_mask]).sum())
            total += int(val_mask.sum())
        return round(100.0 * correct / total, 1) if total else None

    def score_and_group(self, *, view='unwanted', folder=None, limit=120,
                        cluster_threshold=0.90, model_id=MODEL_ID):
        """Train on current Keep/Protect vs Unwanted clicks and return ranked view."""
        filtered_items, all_rows, embs = self._load_all_items(model_id=model_id, folder=folder)
        labelled_pos = []
        labelled_neg = []
        for row in all_rows:
            key = (row['device'], row['volume'], row['media_id'], row['revision'])
            entry = embs.get(key)
            if entry is None:
                continue
            item = dict(row)
            item['vec'], item['sample_time'] = entry
            if item['protected'] or item['review'] == 'keep':
                labelled_pos.append(item)
            elif item['review'] == 'unwanted':
                labelled_neg.append(item)

        stats = {
            'total_items': len(all_rows),
            'embedded_items': len(embs),
            'unembedded_items': sum(
                1 for r in all_rows
                if (r['device'], r['volume'], r['media_id'], r['revision']) not in embs
            ),
            'kept_total': sum(1 for r in all_rows if r['protected'] or r['review'] == 'keep'),
            'unwanted_total': sum(1 for r in all_rows if r['review'] == 'unwanted' and not r['protected']),
            'pending_total': sum(1 for r in all_rows if not r['protected'] and r['review'] in ('pending', 'later')),
            'kept_embedded': len(labelled_pos),
            'unwanted_embedded': len(labelled_neg),
            'model_installed': model_available(self.phone_root),
            'model_id': model_id,
            'cv_accuracy': None,
            'model_ready': False,
        }

        trained = None
        pos_vecs = np.stack([i['vec'] for i in labelled_pos], axis=0) if labelled_pos else None
        neg_vecs = np.stack([i['vec'] for i in labelled_neg], axis=0) if labelled_neg else None
        if len(labelled_pos) >= 2 and len(labelled_neg) >= 2:
            train_items = labelled_pos + labelled_neg
            X_train = self._build_features(train_items)
            y_train = np.array([1.0] * len(labelled_pos) + [0.0] * len(labelled_neg), dtype=np.float64)
            w, b = self._fit_logistic(X_train, y_train, l2=1.0, steps=140)
            trained = (w, b)
            stats['model_ready'] = True
            stats['cv_accuracy'] = self._estimate_cv_accuracy(X_train, y_train)

        pending = [
            it for it in filtered_items
            if it['vec'] is not None and not it['protected'] and it['review'] in ('pending', 'later')
        ]
        scored = []
        for it in pending:
            sim_keep = float((pos_vecs @ it['vec']).max()) if pos_vecs is not None else 0.0
            sim_unw = float((neg_vecs @ it['vec']).max()) if neg_vecs is not None else 0.0
            if trained is not None:
                w, b = trained
                feat = np.concatenate([it['vec'], self._meta_vector(it)], axis=0).astype(np.float64)
                z = float(np.clip(feat @ w + b, -30.0, 30.0))
                p_keep = 1.0 / (1.0 + np.exp(-z))
            else:
                # Fallback similarity hint until >=2 keep and >=2 unwanted are embedded.
                p_keep = 0.5 + 0.5 * (sim_keep - sim_unw)
                p_keep = max(0.0, min(1.0, p_keep))
            p_unwanted = 1.0 - p_keep
            if p_unwanted >= 0.65:
                reason = f'Similar to items you marked unwanted ({it["folder"]}; sim {round(sim_unw * 100)}%)'
            elif p_keep >= 0.65:
                reason = f'Similar to items you kept ({it["folder"]}; sim {round(sim_keep * 100)}%)'
            else:
                reason = f'Uncertain — rating this teaches the ranker fastest ({it["folder"]})'
            frames = self.catalogue.frames(it['device'], it['volume'], it['media_id'])
            preview_time = frames[0]['sample_time'] if frames else None
            scored.append({
                'device': it['device'],
                'volume': it['volume'],
                'media_id': it['media_id'],
                'revision': it['revision'],
                'name': it['name'],
                'folder': it['folder'],
                'mime': it['mime'],
                'size': it['size'],
                'captured': it['captured'],
                'preview_time': preview_time,
                'p_keep': round(p_keep, 4),
                'p_unwanted': round(p_unwanted, 4),
                'sim_keep': round(sim_keep, 3),
                'sim_unwanted': round(sim_unw, 3),
                'reason': reason,
                '_vec': it['vec'],
            })

        # Build visual near-duplicate / similar stacks on pending items
        clusters = []
        if view == 'stacks':
            used = [False] * len(scored)
            # Sort by highest similarity to unwanted first, then captured desc
            order = sorted(range(len(scored)), key=lambda i: (-scored[i]['p_unwanted'], scored[i]['name']))
            for idx in order:
                if used[idx]:
                    continue
                used[idx] = True
                anchor = scored[idx]['_vec']
                group = [scored[idx]]
                for jdx in order:
                    if used[jdx]:
                        continue
                    if float(anchor @ scored[jdx]['_vec']) >= cluster_threshold:
                        used[jdx] = True
                        group.append(scored[jdx])
                if len(group) >= 2:
                    avg_unw = round(100.0 * sum(g['p_unwanted'] for g in group) / len(group))
                    clusters.append({
                        'size': len(group),
                        'avg_unwanted_pct': avg_unw,
                        'items': [{k: v for k, v in g.items() if k != '_vec'} for g in group],
                    })
            clusters.sort(key=lambda c: (-c['size'], -c['avg_unwanted_pct']))
            return {'stats': stats, 'view': view, 'items': [], 'stacks': clusters[:limit]}

        if view == 'keep':
            scored.sort(key=lambda x: (-x['p_keep'], x['name']))
        elif view == 'uncertain':
            scored.sort(key=lambda x: (abs(x['p_keep'] - 0.5), x['name']))
        else:
            scored.sort(key=lambda x: (-x['p_unwanted'], x['name']))

        clean_items = [{k: v for k, v in item.items() if k != '_vec'} for item in scored[:limit]]
        return {'stats': stats, 'view': view, 'items': clean_items, 'stacks': []}
