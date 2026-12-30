"""Hugging Face Hub discovery and cancellable, resumable downloads."""

import os
import re
import threading

from . import HF_HOME, HF_HUB_CACHE, LLM_DIR

os.makedirs(HF_HOME, exist_ok=True)
os.makedirs(HF_HUB_CACHE, exist_ok=True)
os.makedirs(LLM_DIR, exist_ok=True)


def local_repo_path(repo_id):
    return os.path.join(LLM_DIR, 'repos', repo_id.replace('/', '--'))


def search_models(query, token=None, limit=30):
    from huggingface_hub import HfApi
    api = HfApi(token=token)
    return [{'id': item.id, 'pipeline_tag': item.pipeline_tag, 'downloads': item.downloads,
             'library_name': item.library_name} for item in api.list_models(
                 search=query, limit=limit, task='text-generation')]


def repo_files(repo_id, token=None):
    from huggingface_hub import HfApi
    api = HfApi(token=token)
    return api.list_repo_files(repo_id, repo_type='model')


class DownloadCancelled(RuntimeError):
    pass


def download_repo(repo_id, token=None, cancel_event=None, progress=None, allow_patterns=None):
    """Download a repo into models/llm; Hub's cache keeps partial blobs for resume."""
    from huggingface_hub import snapshot_download
    from tqdm.auto import tqdm

    cancel_event = cancel_event or threading.Event()

    class ProgressTqdm(tqdm):
        def update(self, n=1):
            if cancel_event.is_set():
                raise DownloadCancelled('Download cancelled; partial files are resumable.')
            result = super().update(n)
            if progress:
                progress(self.n, self.total)
            return result

    path = snapshot_download(repo_id=repo_id, repo_type='model', token=token,
                             local_dir=local_repo_path(repo_id), max_workers=1,
                             tqdm_class=ProgressTqdm, allow_patterns=allow_patterns)
    if cancel_event.is_set():
        raise DownloadCancelled('Download cancelled; partial files are resumable.')
    return path


def safe_model_name(repo_id):
    return re.sub(r'[^A-Za-z0-9._-]+', '-', repo_id).strip('-')

